"""Tests for Agent Runtime Foundation (Phase 4)."""

from __future__ import annotations

import unittest
from typing import Any

from orchestrator.agents.registry import AgentRegistry
from orchestrator.agents.research import ResearchAgent, create_research_agent
from orchestrator.core.agent import AgentDescriptor, AgentRole, AgentStatus
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import RetryPolicy, Task, TaskResult, TaskStatus
from orchestrator.events.event_bus import InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry


class AgentRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = [
            CapabilityRule(
                Capability.LLM_ROUTE,
                frozenset({"orchestrator", "research"}),
                constraints={"endpoint": frozenset({"omniroute-local"})},
            ),
        ]
        self.policy = PolicyEngine(self.rules)
        self.audit = InMemoryAuditLogger()
        self.events = InMemoryEventBus()
        self.memory = InMemoryMemoryStore()
        self.queue = InMemoryTaskQueue()
        self.coordinator = Orchestrator(
            policy=self.policy,
            audit=self.audit,
            events=self.events,
            memory=self.memory,
            queue=self.queue,
        )

    def test_task_creation_and_defaults(self) -> None:
        task = Task.create(
            "Analyze AI tokens",
            requested_capabilities=frozenset({Capability.LLM_ROUTE}),
            payload={"topic": "AI tokens", "api_key": "sk-supersecret"},
            max_retries=3,
        )
        self.assertEqual(task.status, TaskStatus.PENDING)
        self.assertEqual(task.max_retries, 3)
        self.assertEqual(task.retry_count, 0)
        self.assertTrue(task.can_retry())
        # Secret in payload must be redacted
        self.assertNotIn("sk-supersecret", str(task.payload))
        self.assertEqual(task.payload.get("api_key"), "<redacted>")

    def test_task_queue_fifo_order(self) -> None:
        t1 = self.coordinator.submit(Task.create("First"))
        t2 = self.coordinator.submit(Task.create("Second"))
        t3 = self.coordinator.submit(Task.create("Third"))

        self.assertEqual(self.coordinator.queue.size(), 3)
        self.assertEqual(self.coordinator.get_task_status(t1.task_id), TaskStatus.QUEUED)
        self.assertEqual(self.coordinator.get_task_status(t2.task_id), TaskStatus.QUEUED)

        dequeued1 = self.coordinator.queue.dequeue()
        dequeued2 = self.coordinator.queue.dequeue()
        dequeued3 = self.coordinator.queue.dequeue()

        self.assertEqual(dequeued1.task_id, t1.task_id)
        self.assertEqual(dequeued2.task_id, t2.task_id)
        self.assertEqual(dequeued3.task_id, t3.task_id)
        self.assertTrue(self.coordinator.queue.is_empty())

    def test_agent_lifecycle_and_selection(self) -> None:
        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        selected = self.coordinator.agents.select(frozenset({Capability.LLM_ROUTE}))
        self.assertIsNotNone(selected)
        self.assertEqual(selected.descriptor.agent_id, "researcher-1")

        # Pause the agent -> select must return None
        self.coordinator.set_agent_status("researcher-1", AgentStatus.PAUSED)
        self.assertIsNone(self.coordinator.agents.select(frozenset({Capability.LLM_ROUTE})))

        # Resume the agent -> select must return the agent again
        self.coordinator.set_agent_status("researcher-1", AgentStatus.ACTIVE)
        resumed = self.coordinator.agents.select(frozenset({Capability.LLM_ROUTE}))
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed.descriptor.agent_id, "researcher-1")

    def test_research_agent_successful_execution(self) -> None:
        mock_response = {
            "id": "gen-mock-01",
            "model": "openrouter/auto",
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Solana ecosystem shows high developer velocity and growing volume.",
                    }
                }
            ],
            "usage": {"prompt_tokens": 15, "completion_tokens": 12, "total_tokens": 27},
        }

        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            return mock_response

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        task = self.coordinator.submit(
            Task.create(
                "Research Solana momentum",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": "Solana momentum", "model": "openrouter/auto"},
            )
        )

        completed = self.coordinator.dispatch_next()
        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, TaskStatus.SUCCEEDED)
        self.assertEqual(completed.assigned_agent_id, "researcher-1")

        # Task status and result in coordinator
        self.assertEqual(self.coordinator.get_task_status(task.task_id), TaskStatus.SUCCEEDED)
        result = self.coordinator.get_task_result(task.task_id)
        self.assertIsNotNone(result)
        self.assertIn("completed successfully", result["summary"])
        self.assertIn("Solana ecosystem shows high developer velocity", result["output"]["findings"])

        # Check audit trail
        task_audit = [e for e in self.audit.events if e.task_id == task.task_id]
        actions = [e.action for e in task_audit]
        self.assertIn("tool.execution_attempt", actions)
        self.assertIn("authorization", actions)
        self.assertIn("tool.execution_result", actions)

    def test_research_agent_empty_topic_fails(self) -> None:
        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        task = self.coordinator.submit(
            Task.create(
                "Empty research task",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": ""},
            )
        )

        completed = self.coordinator.dispatch_next()
        self.assertEqual(completed.status, TaskStatus.FAILED)
        self.assertIn("missing_topic", completed.error)

    def test_failure_handling_and_retry_exhaustion(self) -> None:
        def failing_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            raise ConnectionResetError("Connection reset by peer")

        tool = create_llm_router_tool(http_poster=failing_poster)
        self.coordinator.register_tool(tool)

        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        task = self.coordinator.submit(
            Task.create(
                "Flaky query",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": "Crypto market pulse"},
                max_retries=2,
            )
        )

        # Dispatch 1: should fail and retry (retry_count=1)
        step1 = self.coordinator.dispatch_next()
        self.assertEqual(step1.status, TaskStatus.RETRYING)
        self.assertEqual(step1.retry_count, 1)
        self.assertEqual(self.coordinator.queue.size(), 1)

        # Dispatch 2: should fail and retry (retry_count=2)
        step2 = self.coordinator.dispatch_next()
        self.assertEqual(step2.status, TaskStatus.RETRYING)
        self.assertEqual(step2.retry_count, 2)
        self.assertEqual(self.coordinator.queue.size(), 1)

        # Dispatch 3: retries exhausted -> terminal FAILED
        step3 = self.coordinator.dispatch_next()
        self.assertEqual(step3.status, TaskStatus.FAILED)
        self.assertEqual(self.coordinator.queue.size(), 0)
        self.assertEqual(self.coordinator.get_task_status(task.task_id), TaskStatus.FAILED)

    def test_research_agent_unauthorized_capability_denied(self) -> None:
        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "ok"}}]}

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        # Agent with role QA lacks policy permission for llm.route in this setup
        unauthorized_descriptor = AgentDescriptor(
            "qa-agent",
            AgentRole.QA,
            frozenset({Capability.LLM_ROUTE}),
        )
        handler = ResearchAgent(
            agent_id="qa-agent",
            coordinator=self.coordinator,
        )
        self.coordinator.register_agent(unauthorized_descriptor, handler)

        task = self.coordinator.submit(
            Task.create(
                "Unauthorized analysis",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": "Test topic"},
            )
        )

        completed = self.coordinator.dispatch_next()
        self.assertEqual(completed.status, TaskStatus.FAILED)
        self.assertIn("PermissionError", completed.error)

    def test_provider_agnostic_and_no_key_exposure(self) -> None:
        mock_response = {
            "model": "provider-x/model-y",
            "choices": [{"message": {"content": "Analysis without provider lock-in"}}],
            "usage": {"total_tokens": 10},
        }
        tool = create_llm_router_tool(http_poster=lambda u, p: mock_response)
        self.coordinator.register_tool(tool)

        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        task = self.coordinator.submit(
            Task.create(
                "Agnostic check",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": "Compare protocols", "secret": "sk-or-v1-secret999"},
            )
        )
        completed = self.coordinator.dispatch_next()
        self.assertEqual(completed.status, TaskStatus.SUCCEEDED)

        # Ensure no secret in memory, audit, or task result
        result = self.coordinator.get_task_result(task.task_id)
        result_str = str(result)
        self.assertNotIn("sk-or-v1-secret999", result_str)
        for event in self.audit.events:
            self.assertNotIn("sk-or-v1-secret999", str(event))

    def test_dispatch_all_multiple_tasks(self) -> None:
        mock_response = {
            "model": "openrouter/auto",
            "choices": [{"message": {"content": "Quick analysis"}}],
        }
        tool = create_llm_router_tool(http_poster=lambda u, p: mock_response)
        self.coordinator.register_tool(tool)

        descriptor, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(descriptor, handler)

        for i in range(3):
            self.coordinator.submit(
                Task.create(
                    f"Batch Task {i}",
                    requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                    payload={"topic": f"Topic {i}"},
                )
            )

        self.assertEqual(self.coordinator.queue.size(), 3)
        processed = self.coordinator.dispatch_all()
        self.assertEqual(len(processed), 3)
        self.assertEqual(self.coordinator.queue.size(), 0)
        for t in processed:
            self.assertEqual(t.status, TaskStatus.SUCCEEDED)


if __name__ == "__main__":
    unittest.main()
