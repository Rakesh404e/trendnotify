"""Unit tests for the orchestrator foundation."""

from __future__ import annotations

from pathlib import Path
import unittest

from orchestrator.agents.registry import AgentRegistry
from orchestrator.config import load_configuration
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import ApprovalRequired, Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.events.event_bus import Event, InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore, MemoryRecord
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.tools.tool_registry import ToolDefinition


class SuccessfulWorker:
    def handle(self, task: Task) -> TaskResult:
        return TaskResult.succeeded("completed", task_id=task.task_id)


class FoundationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rule = CapabilityRule(
            "github.read", frozenset({AgentRole.ORCHESTRATOR.value})
        )
        self.descriptor = AgentDescriptor(
            "cto", AgentRole.ORCHESTRATOR, frozenset({"github.read"})
        )

    def test_registry_selects_capability_compatible_handler(self) -> None:
        registry = AgentRegistry()
        registry.register(self.descriptor, SuccessfulWorker())
        selected = registry.select(frozenset({"github.read"}))
        self.assertEqual(selected.descriptor.agent_id, "cto")
        with self.assertRaises(ValueError):
            registry.register(self.descriptor)

    def test_task_queue_is_fifo(self) -> None:
        queue = InMemoryTaskQueue()
        first, second = Task.create("first"), Task.create("second")
        queue.enqueue(first)
        queue.enqueue(second)
        self.assertEqual(queue.dequeue(), first)
        self.assertEqual(queue.dequeue(), second)
        self.assertIsNone(queue.dequeue())

    def test_policy_is_default_deny_and_role_scoped(self) -> None:
        policy = PolicyEngine([self.rule])
        self.assertTrue(policy.evaluate(self.descriptor, "github.read").permitted)
        self.assertFalse(policy.evaluate(self.descriptor, "aws.read").permitted)
        developer = AgentDescriptor(
            "dev", AgentRole.DEVELOPER, frozenset({"github.read"})
        )
        self.assertFalse(policy.evaluate(developer, "github.read").permitted)

    def test_event_bus_and_memory_store(self) -> None:
        events = InMemoryEventBus()
        received = []
        events.subscribe("task.queued", received.append)
        event = Event("task.queued", {"task_id": "one"})
        events.publish(event)
        self.assertEqual(received, [event])
        memory = InMemoryMemoryStore()
        record = MemoryRecord("test", "one", {"value": 1})
        memory.put(record)
        self.assertEqual(memory.get("test", "one"), record)

    def test_orchestrator_dispatches_and_records_result(self) -> None:
        coordinator = Orchestrator(policy=PolicyEngine([self.rule]))
        coordinator.register_agent(self.descriptor, SuccessfulWorker())
        task = coordinator.submit(
            Task.create("read", requested_capabilities=frozenset({"github.read"}))
        )
        completed = coordinator.dispatch_next()
        self.assertEqual(completed.status, TaskStatus.SUCCEEDED)
        self.assertEqual(completed.assigned_agent_id, "cto")
        record = coordinator.memory.get("task-results", task.task_id)
        self.assertEqual(record.value["summary"], "completed")

    def test_high_risk_tool_needs_explicit_approval(self) -> None:
        rule = CapabilityRule(
            "aws.deploy", frozenset({"orchestrator"}), approval_required=True
        )
        coordinator = Orchestrator(policy=PolicyEngine([rule]))
        agent = AgentDescriptor(
            "cto", AgentRole.ORCHESTRATOR, frozenset({"aws.deploy"})
        )
        coordinator.register_agent(agent)
        coordinator.register_tool(
            ToolDefinition(
                "deploy", "aws.deploy", "test-only",
                handler=lambda arguments: {"accepted": bool(arguments)},
            )
        )
        with self.assertRaises(ApprovalRequired):
            coordinator.execute_tool("cto", "deploy", {"environment": "test"})
        approval_id = coordinator.request_approval("cto", "aws.deploy")
        coordinator.approvals.approve(approval_id, "human-approver")
        self.assertEqual(
            coordinator.execute_tool(
                "cto",
                "deploy",
                {"environment": "test"},
                approval_id=approval_id,
            ),
            {"accepted": True},
        )

    def test_configuration_loads_without_external_parser(self) -> None:
        root = Path(__file__).resolve().parents[1]
        configuration = load_configuration(root / "config")
        self.assertTrue(configuration.policy_rules)
        deploy = next(
            rule for rule in configuration.policy_rules
            if rule.capability == "aws.deploy"
        )
        self.assertTrue(deploy.approval_required)


if __name__ == "__main__":
    unittest.main()
