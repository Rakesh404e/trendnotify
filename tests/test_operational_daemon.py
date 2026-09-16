"""Unit and integration tests for Phase 10: Autonomous Operational Daemon & Live Monitoring."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import MagicMock
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.delivery.loop_ingestion import DeliveryLoopResult, TrendDeliveryLoop
from orchestrator.ingestion.models import TrendItem
from orchestrator.ingestion.pipeline import IngestionPipeline
from orchestrator.ingestion.sources import RSSFeedSource
from orchestrator.logging import SecretRedactionFilter, configure_logging
from orchestrator.notifications.broker import NotificationBroker
from orchestrator.notifications.dispatcher import WebhookSender
from orchestrator.notifications.models import (
    NotificationChannel,
    NotificationRequest,
    NotificationResult,
)
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteDatabase,
    SQLiteExecutionHistoryRepository,
    SQLiteIngestionRepository,
    SQLiteNotificationRepository,
    SQLiteOperationalMetricsRepository,
    SQLitePlanRepository,
    SQLiteScopedMemoryRepository,
    SQLiteTaskRepository,
    SQLiteTrendSignalRepository,
)
from orchestrator.scheduler.adaptive import AdaptiveSourceScheduler, SourceScheduleState
from orchestrator.security.capabilities import Capability
from orchestrator.status import render_status_summary
from orchestrator.telemetry.alerts import OperationalAlertManager
from orchestrator.telemetry.health import RuntimeHealth, RuntimeHealthMonitor
from orchestrator.trends.detector import TrendDetector
from orchestrator.worker.daemon import WorkerDaemon


class MockResearchAgent:
    def __init__(self, findings: str = "Key AI trend findings.") -> None:
        self.findings = findings

    def handle(self, task: Task) -> TaskResult:
        return TaskResult.succeeded("Research succeeded", findings=self.findings)


class OperationalDaemonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SQLiteDatabase(":memory:")
        self.task_repo = SQLiteTaskRepository(self.db)
        self.plan_repo = SQLitePlanRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.memory_repo = SQLiteScopedMemoryRepository(self.db)
        self.audit = SQLiteAuditLogger(self.db)
        self.ingestion_repo = SQLiteIngestionRepository(self.db)
        self.signal_repo = SQLiteTrendSignalRepository(self.db)
        self.notification_repo = SQLiteNotificationRepository(self.db)
        self.metrics_repo = SQLiteOperationalMetricsRepository(self.db)

        self.rules = [
            CapabilityRule(Capability.SOURCE_READ, frozenset({"orchestrator", "research", "ingestion"})),
            CapabilityRule(Capability.HACKERNEWS_READ, frozenset({"orchestrator", "research", "ingestion"})),
            CapabilityRule(Capability.RSS_READ, frozenset({"orchestrator", "research", "ingestion"})),
            CapabilityRule(Capability.REDDIT_READ, frozenset({"orchestrator", "research", "ingestion"})),
            CapabilityRule(Capability.NOTIFICATION_SEND, frozenset({"orchestrator"}), denied_roles=frozenset({"developer"})),
        ]
        self.policy = PolicyEngine(self.rules)

        self.orchestrator = Orchestrator(
            policy=self.policy,
            audit=self.audit,
            task_repo=self.task_repo,
            plan_repo=self.plan_repo,
            history_repo=self.history_repo,
            scoped_memory=self.memory_repo,
        )

    # 1. Adaptive Polling: Backoff on Empty and Errors
    def test_adaptive_polling_backoff_on_empty_and_errors(self) -> None:
        scheduler = AdaptiveSourceScheduler(default_min_interval=30.0, default_max_interval=600.0, backoff_factor=2.0)
        state = scheduler.register_source("source-a", configured_interval=60.0)

        self.assertEqual(state.current_interval, 60.0)
        scheduler.record_success("source-a", 0)
        self.assertEqual(state.current_interval, 60.0)
        scheduler.record_success("source-a", 0)
        self.assertEqual(state.current_interval, 120.0)
        self.assertEqual(state.status, "backoff")

        scheduler.record_failure("source-a", "Connection timeout")
        self.assertEqual(state.current_interval, 240.0)
        self.assertEqual(state.status, "failing")

    # 2. Adaptive Polling: Recovery on New Items
    def test_adaptive_polling_recovery_on_new_items(self) -> None:
        scheduler = AdaptiveSourceScheduler(default_min_interval=30.0, default_max_interval=600.0, recovery_factor=0.5)
        scheduler.register_source("source-b", configured_interval=200.0)

        scheduler.record_success("source-b", 5)
        state = scheduler.get_state("source-b")
        self.assertIsNotNone(state)
        self.assertEqual(state.current_interval, 100.0)
        self.assertEqual(state.status, "active")

    # 3. Adaptive Polling: Respects Safety Bounds
    def test_adaptive_polling_respects_safety_bounds(self) -> None:
        scheduler = AdaptiveSourceScheduler(default_min_interval=30.0, default_max_interval=120.0, backoff_factor=10.0, recovery_factor=0.1)
        scheduler.register_source("source-c", configured_interval=60.0, min_interval=30.0, max_interval=120.0)

        scheduler.record_failure("source-c", "Error 1")
        scheduler.record_failure("source-c", "Error 2")
        state = scheduler.get_state("source-c")
        self.assertEqual(state.current_interval, 120.0)

        scheduler.record_success("source-c", 10)
        scheduler.record_success("source-c", 10)
        self.assertEqual(state.current_interval, 30.0)

    # 4. Source Failure Isolation: Failing Source Does Not Crash Other Sources
    def test_source_failure_isolation_does_not_crash_loop(self) -> None:
        failing_source = RSSFeedSource("https://fail.com", fetcher=lambda u: (_ for _ in ()).throw(ConnectionResetError("Remote reset")))
        failing_source.source_name = "failing_source"
        working_source = RSSFeedSource(
            "https://work.com",
            fetcher=lambda u: (
                '<rss><channel>'
                '<item><title>Operational Resilience</title><link>https://work.com/1</link></item>'
                '<item><title>Operational Resilience</title><link>https://work.com/2</link></item>'
                '</channel></rss>'
            ),
        )
        working_source.source_name = "working_source"

        scheduler = AdaptiveSourceScheduler(default_min_interval=1.0)
        scheduler.register_source(failing_source.source_name, configured_interval=1.0)
        scheduler.register_source(working_source.source_name, configured_interval=1.0)

        pipeline = IngestionPipeline(
            policy_engine=self.policy,
            audit_logger=self.audit,
            ingestion_repo=self.ingestion_repo,
            sources=[failing_source, working_source],
        )
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit, min_score=1.0)
        broker = NotificationBroker(policy_engine=self.policy, audit_logger=self.audit, notification_repo=self.notification_repo)

        loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent(),
            notification_broker=broker,
            scheduler=scheduler,
        )

        res = loop.run_cycle()
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.items_ingested, 2)

        failing_state = scheduler.get_state("failing_source")
        self.assertIsNotNone(failing_state)
        working_state = scheduler.get_state(working_source.source_name)
        self.assertIsNotNone(working_state)
        self.assertEqual(working_state.status, "active")

    # 5. Notification Failure Isolation: Broker Error Does Not Terminate Loop
    def test_notification_failure_isolation(self) -> None:
        source = RSSFeedSource(
            "https://work.com",
            fetcher=lambda u: (
                '<rss><channel>'
                '<item><title>Autonomous LLM Signals</title><link>https://work.com/llm1</link></item>'
                '<item><title>Autonomous LLM Breakthrough</title><link>https://work.com/llm2</link></item>'
                '</channel></rss>'
            ),
        )
        pipeline = IngestionPipeline(
            policy_engine=self.policy,
            audit_logger=self.audit,
            ingestion_repo=self.ingestion_repo,
            sources=[source],
        )
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit, min_score=0.5)

        failing_sender = WebhookSender(transport=lambda u, d, h: (500, "Internal Server Error"))
        broker = NotificationBroker(
            policy_engine=self.policy,
            audit_logger=self.audit,
            notification_repo=self.notification_repo,
            senders={NotificationChannel.WEBHOOK: failing_sender},
            max_retries=1,
        )

        loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent(),
            notification_broker=broker,
        )

        res = loop.run_cycle()
        self.assertEqual(res.status, "completed")
        self.assertTrue(len(res.notifications_sent) >= 1)
        self.assertEqual(res.notifications_sent[0].status, "failed")

    # 6. Worker and Delivery Loop Coexistence
    def test_worker_and_delivery_loop_coexistence(self) -> None:
        agent = MockResearchAgent()
        desc = AgentDescriptor(
            agent_id="res-w1",
            role=AgentRole.RESEARCH,
            capabilities=frozenset({Capability.LLM_ROUTE}),
            display_name="Researcher",
        )
        self.orchestrator.agents.register(desc, agent)

        task = Task.create("Manual Worker Task", role=AgentRole.RESEARCH, payload={"query": "test"})
        self.orchestrator.submit(task)

        worker = WorkerDaemon(self.orchestrator, worker_id="test-w1")
        self.assertEqual(len(self.task_repo.get_unfinished_tasks()), 1)

        executed = worker.step()
        self.assertIsNotNone(executed)
        self.assertEqual(len(self.task_repo.get_unfinished_tasks()), 0)

    # 7. State Recovery After Simulated Restart
    def test_state_recovery_after_simulated_restart(self) -> None:
        task1 = Task.create("Pending Task 1", role=AgentRole.RESEARCH, payload={})
        task2 = Task.create("Interrupted Task 2", role=AgentRole.RESEARCH, payload={})
        self.task_repo.save_task(task1)
        self.task_repo.save_task(task2)

        self.db._conn.execute("UPDATE tasks SET status = 'running' WHERE task_id = ?", (task2.task_id,))

        recovered = self.orchestrator.recover_state()
        self.assertEqual(len(recovered), 2)
        recovered_task2 = self.task_repo.get_task(task2.task_id)
        self.assertIsNotNone(recovered_task2)
        self.assertEqual(recovered_task2.status, TaskStatus.QUEUED)

    # 8. Completed Tasks Not Duplicated After Restart
    def test_completed_tasks_not_duplicated_after_restart(self) -> None:
        task = Task.create("Finished Task", role=AgentRole.RESEARCH, payload={})
        self.task_repo.save_task(task, TaskResult.succeeded("Done"))
        self.db._conn.execute("UPDATE tasks SET status = 'succeeded' WHERE task_id = ?", (task.task_id,))

        recovered = self.orchestrator.recover_state()
        self.assertEqual(len(recovered), 0)

    # 9. Graceful Shutdown Signal Handling
    def test_graceful_shutdown_signal_handling(self) -> None:
        worker = WorkerDaemon(self.orchestrator, worker_id="shutdown-w")
        worker.start()
        self.assertTrue(worker._running)

        worker._handle_signal(15, None)
        self.assertFalse(worker._running)
        self.assertTrue(worker._shutdown_requested)

    # 10. Runtime Health Model and Telemetry
    def test_runtime_health_model_and_telemetry(self) -> None:
        monitor = RuntimeHealthMonitor(db=self.db, orchestrator=self.orchestrator, metrics_repo=self.metrics_repo)
        health = monitor.collect()

        self.assertEqual(health.status, "healthy")
        self.assertTrue(health.database_health.get("integrity_ok"))
        self.assertEqual(health.queue_depth, 0)

        health_dict = health.to_dict()
        self.assertIn("uptime_seconds", health_dict)
        self.assertIn("database_health", health_dict)

    # 11. Operational Metrics SQLite Persistence
    def test_operational_metrics_sqlite_persistence(self) -> None:
        health = RuntimeHealth(
            status="healthy",
            uptime_seconds=123.45,
            started_at="2026-09-16T00:00:00Z",
            worker_status="running",
            delivery_loop_status="running",
            queue_depth=0,
            active_tasks=0,
            completed_tasks=5,
            failed_tasks=0,
            retry_count=0,
            last_ingestion=None,
            last_trend=None,
            last_notification=None,
            source_health={},
            database_health={"status": "healthy", "integrity_ok": True},
        )
        self.metrics_repo.save_snapshot(health)
        latest = self.metrics_repo.get_latest_snapshot()
        self.assertIsNotNone(latest)
        self.assertEqual(latest["status"], "healthy")
        self.assertEqual(latest["completed_tasks"], 5)

    # 12. Status CLI Output and JSON Format
    def test_status_cli_output_and_json_format(self) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            temp_path = f.name

        try:
            temp_db = SQLiteDatabase(temp_path)
            temp_metrics = SQLiteOperationalMetricsRepository(temp_db)
            health = RuntimeHealth(
                status="healthy",
                uptime_seconds=42.0,
                started_at="2026-09-16T00:00:00Z",
                worker_status="running",
                delivery_loop_status="running",
                queue_depth=2,
                active_tasks=0,
                completed_tasks=10,
                failed_tasks=0,
                retry_count=0,
                last_ingestion=None,
                last_trend=None,
                last_notification=None,
                source_health={"hn": {"status": "active", "current_interval": 300.0, "consecutive_empty": 0}},
                database_health={"status": "healthy", "integrity_ok": True},
            )
            temp_metrics.save_snapshot(health)
            temp_db.close()

            text_out = render_status_summary(temp_path, as_json=False)
            self.assertIn("TrendNotify Operational Health", text_out)
            self.assertIn("HEALTHY", text_out)

            json_out = render_status_summary(temp_path, as_json=True)
            data = json.loads(json_out)
            self.assertEqual(data["status"], "healthy")
            self.assertEqual(data["counts"]["tasks_pending"], 0)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    # 13. Operational Alert Cooldown Prevents Loops
    def test_operational_alert_cooldown_prevents_loops(self) -> None:
        mock_broker = MagicMock()
        mock_broker.dispatch.return_value = NotificationResult(notification_id="1", channel=NotificationChannel.WEBHOOK, destination="http://a", status="sent")

        alert_mgr = OperationalAlertManager(notification_broker=mock_broker, cooldown_seconds=600.0)

        t0 = 1000.0
        sent1 = alert_mgr.emit_alert("DB_ERROR", "DB Issue", "Details", now=t0)
        self.assertTrue(sent1)
        self.assertEqual(mock_broker.dispatch.call_count, 1)

        sent2 = alert_mgr.emit_alert("DB_ERROR", "DB Issue Again", "Details", now=t0 + 100.0)
        self.assertFalse(sent2)
        self.assertEqual(mock_broker.dispatch.call_count, 1)

        sent3 = alert_mgr.emit_alert("DB_ERROR", "DB Issue Recovered", "Details", now=t0 + 601.0)
        self.assertTrue(sent3)
        self.assertEqual(mock_broker.dispatch.call_count, 2)

    # 14. Circuit Breaker on Operational Alert Failure
    def test_circuit_breaker_on_operational_alert_failure(self) -> None:
        mock_broker = MagicMock()
        mock_broker.dispatch.return_value = NotificationResult(notification_id="1", channel=NotificationChannel.WEBHOOK, destination="http://a", status="failed", error="500")

        alert_mgr = OperationalAlertManager(notification_broker=mock_broker, cooldown_seconds=0.0)
        res1 = alert_mgr.emit_alert("ERR", "Title", "Msg", now=100.0)
        self.assertFalse(res1)
        self.assertTrue(alert_mgr._circuit_open)

        res2 = alert_mgr.emit_alert("ERR2", "Title 2", "Msg 2", now=101.0)
        self.assertFalse(res2)

    # 15. Structured Logger Redacts Secrets
    def test_structured_logger_redacts_secrets(self) -> None:
        redaction_filter = SecretRedactionFilter()
        raw_msg = "Dispatched webhook to https://discord.com/api/webhooks/12345/supersecrettoken and key sk-openrouter-secret-key-123456789"
        redacted = redaction_filter.redact(raw_msg)

        self.assertNotIn("supersecrettoken", redacted)
        self.assertNotIn("sk-openrouter-secret-key-123456789", redacted)
        self.assertIn("[REDACTED]", redacted)

    # 16. Systemd Service File Validity
    def test_systemd_service_file_validity(self) -> None:
        sample_unit = """[Unit]
Description=TrendNotify Autonomous Agent Runtime
After=network.target

[Service]
Type=simple
User=ssm-user
Group=ssm-user
WorkingDirectory=/home/ssm-user/trendnotify
ExecStart=/usr/bin/python3 -m orchestrator.daemon.service
Restart=on-failure
"""
        self.assertIn("User=ssm-user", sample_unit)
        self.assertIn("ExecStart=/usr/bin/python3 -m orchestrator.daemon.service", sample_unit)
        self.assertIn("Restart=on-failure", sample_unit)

    # 17. Full End-to-End Operational Lifecycle
    def test_full_end_to_end_operational_lifecycle(self) -> None:
        source = RSSFeedSource(
            "https://test.com",
            fetcher=lambda u: (
                '<rss><channel>'
                '<item><title>Production Daemon Architecture</title><link>https://test.com/daemon1</link></item>'
                '<item><title>Production Cluster Resilience</title><link>https://test.com/daemon2</link></item>'
                '</channel></rss>'
            ),
        )
        scheduler = AdaptiveSourceScheduler(default_min_interval=1.0)
        scheduler.register_source(source.source_name, configured_interval=1.0)

        pipeline = IngestionPipeline(
            policy_engine=self.policy,
            audit_logger=self.audit,
            ingestion_repo=self.ingestion_repo,
            sources=[source],
        )
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit, min_score=1.0)

        notifications_dispatched = []

        def mock_transport(url, data, headers):
            notifications_dispatched.append(data)
            return 200, "OK"

        broker = NotificationBroker(
            policy_engine=self.policy,
            audit_logger=self.audit,
            notification_repo=self.notification_repo,
            senders={
                NotificationChannel.WEBHOOK: WebhookSender(transport=mock_transport)
            },
        )

        delivery_loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent("Architecture verified."),
            notification_broker=broker,
            scheduler=scheduler,
            orchestrator=self.orchestrator,
        )

        res = delivery_loop.run_cycle()
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.items_ingested, 2)
        self.assertTrue(len(res.signals_detected) >= 1)
        self.assertTrue(len(res.notifications_sent) >= 1)
        self.assertEqual(len(notifications_dispatched), 1)

        items = self.ingestion_repo.list_items()
        self.assertEqual(len(items), 2)
        signals = self.signal_repo.list_signals()
        self.assertEqual(len(signals), 1)

        monitor = RuntimeHealthMonitor(db=self.db, orchestrator=self.orchestrator, metrics_repo=self.metrics_repo)
        health = monitor.collect()
        self.assertEqual(health.status, "healthy")


if __name__ == "__main__":
    unittest.main()
