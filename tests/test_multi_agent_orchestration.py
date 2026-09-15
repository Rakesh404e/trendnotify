"""Deterministic tests for Multi-Agent Orchestration & Planning (Phase 5)."""

from __future__ import annotations

import json
import unittest
from typing import Any

from orchestrator.agents.registry import AgentRegistry
from orchestrator.agents.research import ResearchAgent, create_research_agent
from orchestrator.agents.specialists import SpecialistStubAgent, register_foundation_specialists
from orchestrator.core.agent import AgentDescriptor, AgentRole, AgentStatus
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.events.event_bus import InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore
from orchestrator.planning.models import Objective, Plan, PlanResult, PlanStatus, TaskDependency
from orchestrator.planning.planner import PlanExecutor, Planner
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry


class MultiAgentOrchestrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = [
            CapabilityRule(
                Capability.LLM_ROUTE,
                frozenset({"orchestrator", "research"}),
                constraints={"endpoint": frozenset({"omniroute-local"})},
            ),
            CapabilityRule("github.read", frozenset({"developer", "qa"})),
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

        # Register planner descriptor
        self.planner_descriptor = AgentDescriptor(
            agent_id="orchestrator-planner",
            role=AgentRole.ORCHESTRATOR,
            capabilities=frozenset({Capability.LLM_ROUTE}),
        )
        self.coordinator.register_agent(self.planner_descriptor)

        # Register specialist agents
        register_foundation_specialists(self.coordinator.agents, self.coordinator)

    def test_high_level_objective_to_plan(self) -> None:
        mock_plan_json = {
            "tasks": [
                {
                    "id": "t1",
                    "title": "Analyze Solana DeFi Ecosystem",
                    "role": "research",
                    "capabilities": ["llm.route"],
                    "dependencies": [],
                    "payload": {"topic": "Solana DeFi"},
                },
                {
                    "id": "t2",
                    "title": "Synthesize Growth Strategies",
                    "role": "research",
                    "capabilities": ["llm.route"],
                    "dependencies": ["t1"],
                    "payload": {"topic": "Growth strategies"},
                },
            ]
        }

        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "choices": [{"message": {"content": json.dumps(mock_plan_json)}}]
            }

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        planner = Planner(self.coordinator)
        objective = Objective.create(
            "Market Opportunity Study",
            "Research the market for TrendNotify and identify opportunities.",
        )

        plan = planner.create_plan(objective)
        self.assertEqual(len(plan.tasks), 2)
        self.assertEqual(plan.status, PlanStatus.READY)
        self.assertEqual(plan.tasks[0].title, "Analyze Solana DeFi Ecosystem")
        self.assertEqual(plan.tasks[1].title, "Synthesize Growth Strategies")
        self.assertIn(plan.tasks[0].task_id, plan.tasks[1].dependencies)

    def test_plan_dependency_ordering_sequential(self) -> None:
        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            topic = payload["messages"][1]["content"]
            return {"choices": [{"message": {"content": f"Analysis output for {topic}"}}]}

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        # Register real Research Agent
        r_desc, r_handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(r_desc, r_handler)

        t1 = Task.create("Step 1", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "P1"}, role=AgentRole.RESEARCH)
        t2 = Task.create("Step 2", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "P2"}, dependencies=frozenset({t1.task_id}), role=AgentRole.RESEARCH)

        plan = Plan(
            plan_id="plan-seq",
            objective=Objective.create("Sequential Objective", "Execute steps in order"),
            tasks=(t1, t2),
            dependencies=(TaskDependency(t2.task_id, t1.task_id),),
        )

        executor = PlanExecutor(self.coordinator)
        result = executor.execute(plan)

        self.assertTrue(result.success)
        self.assertEqual(len(result.task_results), 2)
        self.assertTrue(result.task_results[t1.task_id].success)
        self.assertTrue(result.task_results[t2.task_id].success)

        # Verify ordering in history
        history_task_ids = [h["task_id"] for h in result.execution_history if h.get("status") == TaskStatus.SUCCEEDED]
        self.assertEqual(history_task_ids, [t1.task_id, t2.task_id])

    def test_plan_dependency_parallel_execution(self) -> None:
        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "Parallel result"}}]}

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        r_desc, r_handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(r_desc, r_handler)

        root = Task.create("Root Task", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "Root"}, role=AgentRole.RESEARCH)
        branch_a = Task.create("Branch A", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "A"}, dependencies=frozenset({root.task_id}), role=AgentRole.RESEARCH)
        branch_b = Task.create("Branch B", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "B"}, dependencies=frozenset({root.task_id}), role=AgentRole.RESEARCH)

        plan = Plan(
            plan_id="plan-parallel",
            objective=Objective.create("Parallel Branches", "Root then parallel branches"),
            tasks=(root, branch_a, branch_b),
        )

        executor = PlanExecutor(self.coordinator)
        result = executor.execute(plan)

        self.assertTrue(result.success)
        self.assertEqual(len(result.task_results), 3)
        self.assertTrue(result.task_results[branch_a.task_id].success)
        self.assertTrue(result.task_results[branch_b.task_id].success)

    def test_agent_selection_by_role_and_capability(self) -> None:
        # Developer and QA both have capability github.read
        selected_dev = self.coordinator.agents.select(frozenset({"github.read"}), role=AgentRole.DEVELOPER)
        self.assertIsNotNone(selected_dev)
        self.assertEqual(selected_dev.descriptor.role, AgentRole.DEVELOPER)

        selected_qa = self.coordinator.agents.select(frozenset({"github.read"}), role=AgentRole.QA)
        self.assertIsNotNone(selected_qa)
        self.assertEqual(selected_qa.descriptor.role, AgentRole.QA)

        # Role without capability should return None
        selected_none = self.coordinator.agents.select(frozenset({"github.read"}), role=AgentRole.RESEARCH)
        self.assertIsNone(selected_none)

    def test_specialist_agent_not_implemented_behavior(self) -> None:
        task = self.coordinator.submit(
            Task.create(
                "Build feature branch",
                requested_capabilities=frozenset({"github.read"}),
                role=AgentRole.DEVELOPER,
            )
        )
        completed = self.coordinator.dispatch_next()
        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, TaskStatus.FAILED)
        self.assertEqual(completed.error, "not_implemented")
        res = self.coordinator.get_task_result(task.task_id)
        self.assertIn("not implemented in Phase 5", res["summary"])

    def test_plan_failure_propagation(self) -> None:
        # Task 1 will fail because it targets developer stub
        t1 = Task.create("Dev Work", requested_capabilities=frozenset({"github.read"}), role=AgentRole.DEVELOPER)
        t2 = Task.create("Dependent QA", requested_capabilities=frozenset({"github.read"}), dependencies=frozenset({t1.task_id}), role=AgentRole.QA)

        plan = Plan(
            plan_id="plan-fail",
            objective=Objective.create("Fail Propagation", "T1 fails so T2 should not run"),
            tasks=(t1, t2),
        )

        executor = PlanExecutor(self.coordinator)
        result = executor.execute(plan)

        self.assertFalse(result.success)
        self.assertEqual(self.coordinator.get_task_status(t1.task_id), TaskStatus.FAILED)
        self.assertIn("dependency_failed", result.task_results[t2.task_id].output.get("error", ""))

    def test_plan_cancellation(self) -> None:
        t1 = Task.create("Task 1", plan_id="plan-c")
        t2 = Task.create("Task 2", plan_id="plan-c")

        self.coordinator.submit(t1)
        self.coordinator.submit(t2)

        cancelled = self.coordinator.cancel_plan("plan-c", reason="User requested abort")
        self.assertEqual(len(cancelled), 2)
        self.assertEqual(self.coordinator.get_task_status(t1.task_id), TaskStatus.CANCELLED)
        self.assertEqual(self.coordinator.get_task_status(t2.task_id), TaskStatus.CANCELLED)

    def test_result_aggregation_and_synthesis(self) -> None:
        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            topic = payload["messages"][1]["content"]
            return {"choices": [{"message": {"content": f"Key finding for {topic}"}}]}

        tool = create_llm_router_tool(http_poster=mock_poster)
        self.coordinator.register_tool(tool)

        r_desc, r_handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(r_desc, r_handler)

        t1 = Task.create("Tokenomics", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "Tokenomics"}, role=AgentRole.RESEARCH)
        t2 = Task.create("Governance", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "Governance"}, role=AgentRole.RESEARCH)

        plan = Plan(
            plan_id="plan-synth",
            objective=Objective.create("Crypto Analysis", "Research tokenomics and governance"),
            tasks=(t1, t2),
        )

        executor = PlanExecutor(self.coordinator)
        result = executor.execute(plan)

        self.assertTrue(result.success)
        self.assertIsNotNone(result.synthesis)
        self.assertIn("Key finding for Tokenomics", result.synthesis)
        self.assertIn("Key finding for Governance", result.synthesis)

    def test_audit_trail_for_plan_and_specialists(self) -> None:
        mock_response = {
            "choices": [{"message": {"content": "Audited finding"}}]
        }
        tool = create_llm_router_tool(http_poster=lambda u, p: mock_response)
        self.coordinator.register_tool(tool)

        r_desc, r_handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(r_desc, r_handler)

        task = Task.create("Audited Task", requested_capabilities=frozenset({Capability.LLM_ROUTE}), payload={"topic": "Security Audit"}, role=AgentRole.RESEARCH)
        plan = Plan(
            plan_id="plan-audit",
            objective=Objective.create("Audit Goal", "Trace all events"),
            tasks=(task,),
        )

        executor = PlanExecutor(self.coordinator)
        result = executor.execute(plan)

        self.assertTrue(result.success)
        # Check audit trail has entries for this task
        task_events = [e for e in self.audit.events if e.task_id == task.task_id]
        self.assertTrue(len(task_events) > 0)
        self.assertTrue(any(e.action == "tool.execution_result" and e.result == "succeeded" for e in task_events))

    def test_unauthorized_specialist_capability_blocked(self) -> None:
        # Developer attempting to call llm_router (not permitted in policy)
        tool = create_llm_router_tool(http_poster=lambda u, p: {"choices": []})
        self.coordinator.register_tool(tool)

        task = self.coordinator.submit(
            Task.create(
                "Unauthorized Task",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                role=AgentRole.DEVELOPER,
            )
        )
        completed = self.coordinator.dispatch_next()
        # Developer lacks llm.route, so dispatch_next finds no compatible agent
        self.assertEqual(completed.status, TaskStatus.QUEUED)


if __name__ == "__main__":
    unittest.main()
