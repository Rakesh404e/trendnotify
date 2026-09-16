"""Comprehensive unit and integration tests for Operator Activity Observability."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import unittest

from orchestrator.config import CapabilityRule
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import Task, TaskStatus
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType, OperatorCycleResult
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteDatabase,
    SQLiteExecutionHistoryRepository,
    SQLiteTaskRepository,
)
from orchestrator.security.capabilities import Capability
from orchestrator.telemetry.observability import OperatorObservabilityService


class OperatorObservabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SQLiteDatabase(":memory:")
        self.task_repo = SQLiteTaskRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.audit_logger = SQLiteAuditLogger(self.db)

        # Policy Engine
        rules = [
            CapabilityRule(capability="runtime.read", allowed_roles=("admin", "operator", "auditor")),
            CapabilityRule(capability="task.read", allowed_roles=("admin", "operator", "auditor", "developer", "research")),
            CapabilityRule(capability="operator.read", allowed_roles=("admin", "operator", "auditor")),
        ]
        self.policy = PolicyEngine(rules)

        self.service = OperatorObservabilityService(self.db)

    # 1. Agent Status: Idle vs Busy
    def test_agent_status_idle_and_busy(self) -> None:
        # Initially all agents are IDLE
        status = self.service.get_agent_status()
        self.assertEqual(status["status"], "succeeded")
        self.assertEqual(status["agents"]["developer"]["status"], "IDLE")

        # Assign an active locked task to developer
        task = Task(
            task_id="t-active-1",
            title="Active bug fix",
            role=AgentRole.DEVELOPER,
            status=TaskStatus.RUNNING,
            locked_by="worker-1",
            locked_at=datetime.now(UTC),
            product_id="doc_generator",
            workspace_id="default",
            requested_capabilities=frozenset({Capability.GITHUB_COMMIT}),
        )
        self.task_repo.save_task(task)

        # Re-check status
        status2 = self.service.get_agent_status()
        dev_info = status2["agents"]["developer"]
        self.assertEqual(dev_info["status"], "BUSY")
        self.assertIsNotNone(dev_info["current_task"])
        self.assertEqual(dev_info["current_task"]["task_id"], "t-active-1")
        self.assertEqual(dev_info["current_task"]["locked_by"], "worker-1")

    # 2. Active Tasks and Queue Depth
    def test_active_tasks_and_queue_depth(self) -> None:
        t_running = Task(
            task_id="t-run",
            title="Running task",
            role=AgentRole.RESEARCH,
            status=TaskStatus.RUNNING,
            locked_by="worker-1",
            locked_at=datetime.now(UTC),
        )
        t_pending = Task(
            task_id="t-pend",
            title="Pending task",
            role=AgentRole.DEVELOPER,
            status=TaskStatus.PENDING,
        )
        self.task_repo.save_task(t_running)
        self.task_repo.save_task(t_pending)

        active = self.service.get_active_tasks()
        self.assertEqual(active["queue_depth"], 1)
        self.assertEqual(len(active["in_flight_tasks"]), 1)
        self.assertEqual(active["in_flight_tasks"][0]["task_id"], "t-run")
        self.assertEqual(len(active["pending_queue"]), 1)
        self.assertEqual(active["pending_queue"][0]["task_id"], "t-pend")

    # 3. Blocked Task with Dependencies
    def test_pending_task_dependency_blocked_reason(self) -> None:
        t_dep = Task(
            task_id="t-dep-1",
            title="Parent dependency",
            role=AgentRole.RESEARCH,
            status=TaskStatus.PENDING,
        )
        t_blocked = Task(
            task_id="t-blocked-1",
            title="Blocked child task",
            role=AgentRole.DEVELOPER,
            status=TaskStatus.PENDING,
            dependencies=frozenset({"t-dep-1"}),
        )
        self.task_repo.save_task(t_dep)
        self.task_repo.save_task(t_blocked)

        active = self.service.get_active_tasks()
        blocked_entry = next(t for t in active["pending_queue"] if t["task_id"] == "t-blocked-1")
        self.assertIsNotNone(blocked_entry["blocked_reason"])
        self.assertIn("t-dep-1", blocked_entry["blocked_reason"])

    # 4. Task Details with History and Audit Events
    def test_get_task_details(self) -> None:
        task = Task(
            task_id="t-detail-1",
            title="Detailed task",
            role=AgentRole.DEVELOPER,
            status=TaskStatus.SUCCEEDED,
            product_id="trend_intelligence",
            workspace_id="default",
            payload={"provenance": "autonomous_product_operator", "opportunity_id": "opp-99"},
        )
        self.task_repo.save_task(task)

        self.history_repo.record_execution(
            agent_id="developer-1",
            task_id="t-detail-1",
            status="succeeded",
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            result_summary="Fix verified",
        )

        self.audit_logger.record(
            actor_id="developer-1",
            action="code.modified",
            result="succeeded",
            capability=Capability.GITHUB_COMMIT,
            task_id="t-detail-1",
        )

        details = self.service.get_task_details("t-detail-1")
        self.assertIsNotNone(details)
        self.assertEqual(details["task_id"], "t-detail-1")
        self.assertEqual(details["provenance"], "autonomous_product_operator")
        self.assertEqual(details["opportunity_id"], "opp-99")
        self.assertEqual(len(details["execution_history"]), 1)
        self.assertEqual(details["execution_history"][0]["result_summary"], "Fix verified")
        self.assertEqual(len(details["audit_events"]), 1)
        self.assertEqual(details["audit_events"][0]["action"], "code.modified")

    # 5. Recent Audit Events and Redaction
    def test_get_recent_events_redacts_secrets(self) -> None:
        self.audit_logger.record(
            actor_id="admin-1",
            action="source.configured",
            result="succeeded",
            capability=Capability.SOURCE_CONFIGURE,
            metadata={"source": "rss", "token": "sensitive-token-12345"},
        )

        events = self.service.get_recent_events(limit=5)
        self.assertGreaterEqual(len(events), 1)
        evt = events[0]
        self.assertEqual(evt["action"], "source.configured")
        # Ensure secret is redacted
        self.assertEqual(evt["details"].get("token"), "<redacted>")

    # 6. Operator Summary and Cycles
    def test_get_operator_summary(self) -> None:
        # Create opportunities and cycles tables in db
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS opportunities (
                    opportunity_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    source TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    impact REAL NOT NULL,
                    urgency REAL NOT NULL,
                    effort_estimate TEXT NOT NULL,
                    risk REAL NOT NULL,
                    status TEXT NOT NULL,
                    priority_score REAL NOT NULL,
                    rejection_reason TEXT,
                    converted_task_id TEXT,
                    metadata TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS operator_cycles (
                    cycle_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    opportunities_detected INTEGER NOT NULL,
                    opportunities_qualified INTEGER NOT NULL,
                    tasks_generated TEXT NOT NULL,
                    summary TEXT,
                    error TEXT,
                    metadata TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )
            self.db._conn.execute(
                """
                INSERT INTO opportunities (
                    opportunity_id, product_id, workspace_id, type, title, description,
                    evidence, source, confidence, impact, urgency, effort_estimate,
                    risk, status, priority_score, rejection_reason, converted_task_id,
                    metadata, created_at, updated_at
                ) VALUES ('opp-1', 'doc_gen', 'default', 'bug', 'Fix crash', 'desc', '[]', 'obs', 0.9, 0.8, 0.9, 'low', 0.1, 'qualified', 0.72, NULL, NULL, '{}', datetime('now'), datetime('now'))
                """
            )
            self.db._conn.execute(
                """
                INSERT INTO operator_cycles (
                    cycle_id, product_id, workspace_id, status, opportunities_detected, opportunities_qualified, tasks_generated, summary, error, metadata, timestamp
                ) VALUES ('cyc-1', 'doc_gen', 'default', 'succeeded', 1, 1, '[\"t-1\"]', 'Completed successfully', NULL, '{}', datetime('now'))
                """
            )

        summary = self.service.get_operator_summary("doc_gen")
        self.assertEqual(summary["status"], "succeeded")
        self.assertEqual(summary["opportunity_counts"].get("qualified"), 1)
        self.assertEqual(len(summary["recent_opportunities"]), 1)
        self.assertEqual(len(summary["recent_cycles"]), 1)


if __name__ == "__main__":
    unittest.main()
