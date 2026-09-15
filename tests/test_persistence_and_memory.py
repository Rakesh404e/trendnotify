"""Tests for Phase 6: Persistent Memory, Durable State, and Recovery."""

from __future__ import annotations

import unittest
from datetime import datetime
from typing import Any

from orchestrator.agents.research import create_research_agent
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.memory.scoped import MemoryCategory, MemoryItem, MemoryScope
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteDatabase,
    SQLiteExecutionHistoryRepository,
    SQLitePlanRepository,
    SQLiteScopedMemoryRepository,
    SQLiteTaskRepository,
)
from orchestrator.planning.models import Objective, Plan, TaskDependency
from orchestrator.security.capabilities import Capability
from orchestrator.tools.llm_router import create_llm_router_tool


class PersistenceAndMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SQLiteDatabase(":memory:")
        self.task_repo = SQLiteTaskRepository(self.db)
        self.plan_repo = SQLitePlanRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.memory_repo = SQLiteScopedMemoryRepository(self.db)
        self.audit_logger = SQLiteAuditLogger(self.db)

        self.policy = PolicyEngine([
            CapabilityRule(
                Capability.LLM_ROUTE,
                frozenset({"orchestrator", "research"}),
                constraints={"endpoint": frozenset({"omniroute-local"})},
            ),
        ])

        self.coordinator = Orchestrator(
            policy=self.policy,
            audit=self.audit_logger,
            task_repo=self.task_repo,
            plan_repo=self.plan_repo,
            history_repo=self.history_repo,
            scoped_memory=self.memory_repo,
        )

    def test_schema_versioning(self) -> None:
        self.assertEqual(self.db.get_version(), 1)

    def test_task_persistence_and_reload(self) -> None:
        task = Task.create(
            "Persistent Research Task",
            requested_capabilities=frozenset({Capability.LLM_ROUTE}),
            payload={"topic": "Layer 2 scaling", "token": "sk-secret123"},
            max_retries=2,
            role=AgentRole.RESEARCH,
        )
        self.task_repo.save_task(task)

        loaded = self.task_repo.get_task(task.task_id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.title, "Persistent Research Task")
        self.assertEqual(loaded.role, AgentRole.RESEARCH)
        self.assertEqual(loaded.max_retries, 2)
        self.assertNotIn("sk-secret123", str(loaded.payload))
        self.assertEqual(loaded.payload.get("token"), "<redacted>")

    def test_task_recovery_after_restart(self) -> None:
        # Create 1 completed task and 1 running task
        t_succeeded = Task.create("Done task").transition(TaskStatus.SUCCEEDED)
        t_running = Task.create("In-flight task", max_retries=2).transition(TaskStatus.RUNNING, retry_count=0)
        t_queued = Task.create("Waiting task").transition(TaskStatus.QUEUED)

        self.task_repo.save_task(t_succeeded)
        self.task_repo.save_task(t_running)
        self.task_repo.save_task(t_queued)

        # Simulate fresh process restart with new Orchestrator instance pointing to same DB
        new_coordinator = Orchestrator(
            policy=self.policy,
            audit=self.audit_logger,
            task_repo=self.task_repo,
        )

        recovered = new_coordinator.recover_state()
        self.assertEqual(len(recovered), 2)
        recovered_ids = [t.task_id for t in recovered]
        self.assertIn(t_running.task_id, recovered_ids)
        self.assertIn(t_queued.task_id, recovered_ids)
        self.assertNotIn(t_succeeded.task_id, recovered_ids)

        # Completed tasks must remain unchanged
        unchanged = self.task_repo.get_task(t_succeeded.task_id)
        self.assertEqual(unchanged.status, TaskStatus.SUCCEEDED)

        # The interrupted running task should have retried or queued
        interrupted = self.task_repo.get_task(t_running.task_id)
        self.assertEqual(interrupted.status, TaskStatus.RETRYING)
        self.assertEqual(interrupted.retry_count, 1)

    def test_plan_persistence(self) -> None:
        t1 = Task.create("Task A", plan_id="p-100")
        t2 = Task.create("Task B", plan_id="p-100", dependencies=frozenset({t1.task_id}))
        self.task_repo.save_task(t1)
        self.task_repo.save_task(t2)

        plan = Plan(
            plan_id="p-100",
            objective=Objective.create("Objective 1", "Detailed description"),
            tasks=(t1, t2),
            dependencies=(TaskDependency(t2.task_id, t1.task_id),),
        )
        self.plan_repo.save_plan(plan, summary="Plan completed", synthesis="Strategic findings")

        loaded_plan = self.plan_repo.get_plan("p-100")
        self.assertIsNotNone(loaded_plan)
        self.assertEqual(loaded_plan.objective.title, "Objective 1")
        self.assertEqual(len(loaded_plan.tasks), 2)
        self.assertEqual(len(loaded_plan.dependencies), 1)
        self.assertEqual(loaded_plan.dependencies[0].depends_on_task_id, t1.task_id)

    def test_execution_history_durability(self) -> None:
        self.history_repo.record_execution(
            agent_id="researcher-1",
            task_id="task-99",
            status="succeeded",
            retry_count=1,
            result_summary="Analysis complete",
            metadata={"source": "omniroute"},
        )

        history = self.history_repo.get_task_history("task-99")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["agent_id"], "researcher-1")
        self.assertEqual(history[0]["status"], "succeeded")
        self.assertEqual(history[0]["retry_count"], 1)

    def test_short_and_long_term_memory(self) -> None:
        short_mem = MemoryItem.create(
            category=MemoryCategory.SHORT_TERM,
            scope=MemoryScope.TASK,
            scope_id="task-01",
            key="current_context",
            content="Working on extracting Ethereum gas metrics",
        )
        long_mem = MemoryItem.create(
            category=MemoryCategory.LONG_TERM,
            scope=MemoryScope.PROJECT,
            key="architecture_decision_01",
            content="Use SQLite WAL mode for durable storage with zero external dependencies",
        )

        self.memory_repo.save_memory(short_mem)
        self.memory_repo.save_memory(long_mem)

        # Retrieve by category
        short_items = self.memory_repo.search_memory("", category=MemoryCategory.SHORT_TERM)
        long_items = self.memory_repo.search_memory("", category=MemoryCategory.LONG_TERM)

        self.assertEqual(len(short_items), 1)
        self.assertEqual(short_items[0].key, "current_context")
        self.assertEqual(len(long_items), 1)
        self.assertEqual(long_items[0].key, "architecture_decision_01")

    def test_memory_scope_isolation_and_authorization(self) -> None:
        agent_a = AgentDescriptor("agent-a", AgentRole.RESEARCH)
        agent_b = AgentDescriptor("agent-b", AgentRole.RESEARCH)
        orchestrator_agent = AgentDescriptor("cto", AgentRole.ORCHESTRATOR)

        self.coordinator.register_agent(agent_a)
        self.coordinator.register_agent(agent_b)
        self.coordinator.register_agent(orchestrator_agent)

        # Agent A writes private memory
        self.coordinator.store_memory(
            actor_id="agent-a",
            category=MemoryCategory.LONG_TERM,
            scope=MemoryScope.AGENT,
            scope_id="agent-a",
            key="private_notes",
            content="Confidential alpha strategy for agent A",
        )

        # Agent A can search its own memory
        a_results = self.coordinator.search_memory("agent-a", "alpha", scope=MemoryScope.AGENT, scope_id="agent-a")
        self.assertEqual(len(a_results), 1)

        # Agent B attempting to search Agent A's private scope is denied
        with self.assertRaises(PermissionError):
            self.coordinator.search_memory("agent-b", "alpha", scope=MemoryScope.AGENT, scope_id="agent-a")

        # Orchestrator can access Agent A's private memory
        orch_results = self.coordinator.search_memory("cto", "alpha", scope=MemoryScope.AGENT, scope_id="agent-a")
        self.assertEqual(len(orch_results), 1)

    def test_memory_secret_redaction(self) -> None:
        agent = AgentDescriptor("researcher-1", AgentRole.RESEARCH)
        self.coordinator.register_agent(agent)

        item = self.coordinator.store_memory(
            actor_id="researcher-1",
            category=MemoryCategory.LONG_TERM,
            scope=MemoryScope.PROJECT,
            key="api_config",
            content="Connected to gateway with token=sk-super-secret-key-9999",
            metadata={"secret_auth": "Bearer secretpassword123"},
        )

        loaded = self.memory_repo.get_memory(item.memory_id)
        self.assertIsNotNone(loaded)
        self.assertNotIn("sk-super-secret-key-9999", loaded.content)
        self.assertIn("token=<redacted>", loaded.content)
        self.assertNotIn("secretpassword123", str(loaded.metadata))

    def test_audit_log_persistence(self) -> None:
        self.audit_logger.record(
            actor_id="researcher-1",
            action="tool.execute",
            result="succeeded",
            capability="llm.route",
            task_id="t-123",
            metadata={"model": "openrouter/auto"},
        )

        events = self.audit_logger.list_events(task_id="t-123")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].actor_id, "researcher-1")
        self.assertEqual(events[0].action, "tool.execute")
        self.assertEqual(events[0].capability, "llm.route")

    def test_full_lifecycle_restart_integration(self) -> None:
        # 1. Register tools and research agent
        mock_response = {
            "choices": [{"message": {"content": "Solana volume up 40% week-over-week"}}],
            "model": "openrouter/auto",
        }
        tool = create_llm_router_tool(http_poster=lambda u, p: mock_response)
        self.coordinator.register_tool(tool)

        desc, handler = create_research_agent(self.coordinator, "researcher-1")
        self.coordinator.register_agent(desc, handler)

        # 2. Submit task and execute
        task = self.coordinator.submit(
            Task.create(
                "Durable Trend Analysis",
                requested_capabilities=frozenset({Capability.LLM_ROUTE}),
                payload={"topic": "Solana volume"},
                role=AgentRole.RESEARCH,
            )
        )
        completed = self.coordinator.dispatch_next()
        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, TaskStatus.SUCCEEDED)

        # Store a research finding in long-term memory
        self.coordinator.store_memory(
            actor_id="researcher-1",
            category=MemoryCategory.LONG_TERM,
            scope=MemoryScope.PROJECT,
            key="solana_trend",
            content="Solana volume up 40% week-over-week",
        )

        # 3. Simulate process crash and restart: new coordinator instance with same DB
        rebooted_coordinator = Orchestrator(
            policy=self.policy,
            audit=self.audit_logger,
            task_repo=self.task_repo,
            plan_repo=self.plan_repo,
            history_repo=self.history_repo,
            scoped_memory=self.memory_repo,
        )
        rebooted_coordinator.register_agent(desc, handler)

        # State recovery: completed task should not be re-executed
        recovered = rebooted_coordinator.recover_state()
        self.assertEqual(len(recovered), 0)

        # Retrieve previously completed task
        loaded_task = rebooted_coordinator.get_task(task.task_id)
        self.assertIsNotNone(loaded_task)
        self.assertEqual(loaded_task.status, TaskStatus.SUCCEEDED)

        # Search long-term memory
        memories = rebooted_coordinator.search_memory(
            actor_id="researcher-1",
            query="Solana",
            scope=MemoryScope.PROJECT,
        )
        self.assertEqual(len(memories), 1)
        self.assertIn("Solana volume up 40%", memories[0].content)


if __name__ == "__main__":
    unittest.main()
