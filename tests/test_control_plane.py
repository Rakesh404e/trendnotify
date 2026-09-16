"""Comprehensive tests for Phase 11: Control Plane & Topic Intelligence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from uuid import uuid4

from orchestrator.control.service import ControlPlane
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult
from orchestrator.delivery.loop_ingestion import TrendDeliveryLoop
from orchestrator.ingestion.models import TrendItem
from orchestrator.ingestion.pipeline import IngestionPipeline
from orchestrator.ingestion.sources import RSSFeedSource
from orchestrator.notifications.broker import NotificationBroker
from orchestrator.notifications.dispatcher import WebhookSender
from orchestrator.notifications.models import NotificationChannel
from orchestrator.notifications.rules import NotificationRule, NotificationRuleEngine
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteConfigVersionRepository,
    SQLiteControlStateRepository,
    SQLiteDatabase,
    SQLiteExecutionHistoryRepository,
    SQLiteIngestionRepository,
    SQLiteNotificationRepository,
    SQLiteOperationalMetricsRepository,
    SQLitePlanRepository,
    SQLiteScopedMemoryRepository,
    SQLiteSourceControlRepository,
    SQLiteTaskRepository,
    SQLiteTopicFilterRepository,
    SQLiteTrendSignalRepository,
)
from orchestrator.scheduler.adaptive import AdaptiveSourceScheduler
from orchestrator.security.capabilities import Capability
from orchestrator.trends.detector import TrendDetector, TrendLifecycleState, TrendSignal
from orchestrator.trends.filter import DeterministicTopicFilter, TopicFilterCriteria


class MockResearchAgent:
    def __init__(self, findings: str = "Market intelligence report.") -> None:
        self.findings = findings

    def handle(self, task: Task) -> TaskResult:
        return TaskResult.succeeded("Research completed", findings=self.findings)


class ControlPlaneTests(unittest.TestCase):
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

        self.control_repo = SQLiteControlStateRepository(self.db)
        self.source_repo = SQLiteSourceControlRepository(self.db)
        self.filter_repo = SQLiteTopicFilterRepository(self.db)
        self.version_repo = SQLiteConfigVersionRepository(self.db)

        self.rules = [
            CapabilityRule(Capability.RUNTIME_READ, frozenset({"admin", "operator", "auditor", "orchestrator"})),
            CapabilityRule(Capability.RUNTIME_PAUSE, frozenset({"admin", "operator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.RUNTIME_RESUME, frozenset({"admin", "operator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.SOURCE_CONFIGURE, frozenset({"admin"}), denied_roles=frozenset({"operator", "auditor"})),
            CapabilityRule(Capability.SOURCE_PAUSE, frozenset({"admin", "operator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.SOURCE_RESUME, frozenset({"admin", "operator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.INGESTION_TRIGGER, frozenset({"admin", "operator", "orchestrator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.TREND_READ, frozenset({"admin", "operator", "auditor", "orchestrator", "research"})),
            CapabilityRule(Capability.NOTIFICATION_READ, frozenset({"admin", "operator", "auditor", "orchestrator"})),
            CapabilityRule(Capability.TASK_READ, frozenset({"admin", "operator", "auditor", "orchestrator", "research", "developer", "qa", "security"})),
            CapabilityRule(Capability.TOPIC_FILTER_CONFIGURE, frozenset({"admin"}), denied_roles=frozenset({"operator", "auditor"})),
            CapabilityRule(Capability.NOTIFICATION_RULE_CONFIGURE, frozenset({"admin"}), denied_roles=frozenset({"operator", "auditor"})),
            CapabilityRule(Capability.RESEARCH_TRIGGER, frozenset({"admin", "operator", "orchestrator"}), denied_roles=frozenset({"auditor"})),
            CapabilityRule(Capability.SOURCE_READ, frozenset({"orchestrator", "admin", "operator"})),
            CapabilityRule(Capability.RSS_READ, frozenset({"orchestrator", "admin", "operator"})),
            CapabilityRule(Capability.NOTIFICATION_SEND, frozenset({"orchestrator"})),
        ]
        self.policy = PolicyEngine(self.rules)
        self.scheduler = AdaptiveSourceScheduler(default_min_interval=1.0)

        self.cp = ControlPlane(
            policy_engine=self.policy,
            audit_logger=self.audit,
            control_repo=self.control_repo,
            source_repo=self.source_repo,
            filter_repo=self.filter_repo,
            version_repo=self.version_repo,
            signal_repo=self.signal_repo,
            task_repo=self.task_repo,
            notification_repo=self.notification_repo,
            scheduler=self.scheduler,
        )

    # 1. Authorization: Admin is allowed
    def test_control_authorization_admin_allowed(self) -> None:
        res = self.cp.pause_runtime(actor_id="admin-1", actor_role=AgentRole.ADMIN, reason="Maintenance")
        self.assertEqual(res["status"], "succeeded")
        self.assertEqual(self.control_repo.get_runtime_state(), "paused")

    # 2. Authorization: Operator is restricted from admin-only actions
    def test_control_authorization_operator_restricted(self) -> None:
        # Operator can pause runtime
        res = self.cp.pause_runtime(actor_id="op-1", actor_role=AgentRole.OPERATOR)
        self.assertEqual(res["status"], "succeeded")

        # Operator cannot configure topic filter
        crit = TopicFilterCriteria(allowed_keywords=("ai",))
        with self.assertRaises(PermissionError):
            self.cp.configure_topic_filter(crit, actor_id="op-1", actor_role=AgentRole.OPERATOR)

    # 3. Authorization: Auditor is strictly read-only
    def test_control_authorization_auditor_read_only(self) -> None:
        # Auditor can view status
        res = self.cp.view_config(actor_id="audit-1", actor_role=AgentRole.AUDITOR)
        self.assertEqual(res["status"], "succeeded")

        # Auditor cannot pause runtime
        with self.assertRaises(PermissionError):
            self.cp.pause_runtime(actor_id="audit-1", actor_role=AgentRole.AUDITOR)

    # 4. Runtime Pause Stops Delivery Loop
    def test_runtime_pause_stops_delivery_loop(self) -> None:
        self.cp.pause_runtime(actor_id="admin-1", actor_role=AgentRole.ADMIN)

        source = RSSFeedSource("https://a.com", fetcher=lambda u: '<rss><channel><item><title>Test Item</title></item></channel></rss>')
        pipeline = IngestionPipeline(policy_engine=self.policy, audit_logger=self.audit, ingestion_repo=self.ingestion_repo, sources=[source])
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit)
        broker = NotificationBroker(policy_engine=self.policy, audit_logger=self.audit, notification_repo=self.notification_repo)

        loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent(),
            notification_broker=broker,
            control_repo=self.control_repo,
        )

        res = loop.run_cycle()
        self.assertEqual(res.status, "paused")
        self.assertEqual(res.items_ingested, 0)

    # 5. Runtime Resume Restarts Delivery Loop
    def test_runtime_resume_restarts_delivery_loop(self) -> None:
        self.cp.pause_runtime(actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.cp.resume_runtime(actor_id="admin-1", actor_role=AgentRole.ADMIN)

        source = RSSFeedSource(
            "https://a.com",
            fetcher=lambda u: (
                '<rss><channel>'
                '<item><title>Resumed Trend Alpha</title><link>https://a.com/1</link></item>'
                '<item><title>Resumed Trend Beta</title><link>https://a.com/2</link></item>'
                '</channel></rss>'
            ),
        )
        pipeline = IngestionPipeline(policy_engine=self.policy, audit_logger=self.audit, ingestion_repo=self.ingestion_repo, sources=[source])
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit, min_score=1.0)
        broker = NotificationBroker(policy_engine=self.policy, audit_logger=self.audit, notification_repo=self.notification_repo)

        loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent(),
            notification_broker=broker,
            control_repo=self.control_repo,
        )

        res = loop.run_cycle()
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.items_ingested, 2)

    # 6. Source Pause and Resume
    def test_source_pause_and_resume(self) -> None:
        self.cp.pause_source("reddit", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertTrue(self.source_repo.is_source_paused("reddit"))

        self.cp.resume_source("reddit", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertFalse(self.source_repo.is_source_paused("reddit"))

    # 7. Source Configuration and Backoff Reset
    def test_source_configuration_and_backoff_reset(self) -> None:
        self.scheduler.register_source("rss", configured_interval=600.0)
        self.cp.configure_source("rss", 120.0, actor_id="admin-1", actor_role=AgentRole.ADMIN)
        ctrl = self.source_repo.get_source_control("rss")
        self.assertEqual(ctrl["configured_interval"], 120.0)

        # Force failure state in scheduler
        self.scheduler.record_failure("rss", "Timeout error")
        self.assertEqual(self.scheduler.get_state("rss").status, "failing")

        self.cp.reset_source_backoff("rss", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertEqual(self.scheduler.get_state("rss").status, "active")
        self.assertIsNone(self.scheduler.get_state("rss").last_error)

    # 8. Topic Filter: Keyword Blocklist
    def test_topic_filter_keyword_blocklist(self) -> None:
        filter_engine = DeterministicTopicFilter()
        crit = TopicFilterCriteria(blocked_keywords=("crypto", "spam"), min_score=1.0)

        sig = TrendSignal(
            signal_id="sig-1",
            topic="crypto",
            score=5.0,
            sources=("hn",),
            item_ids=(),
            detected_at=datetime.now(timezone.utc),
        )
        dec = filter_engine.evaluate(sig, criteria=crit)
        self.assertFalse(dec.accepted)
        self.assertIn("blocked_by_keyword", dec.reason)

    # 9. Topic Filter: Keyword Allowlist
    def test_topic_filter_keyword_allowlist(self) -> None:
        filter_engine = DeterministicTopicFilter()
        crit = TopicFilterCriteria(allowed_keywords=("ai", "robotics"), min_score=1.0)

        sig1 = TrendSignal(signal_id="s1", topic="fashion", score=5.0, sources=("hn",), item_ids=(), detected_at=datetime.now(timezone.utc))
        dec1 = filter_engine.evaluate(sig1, criteria=crit)
        self.assertFalse(dec1.accepted)
        self.assertEqual(dec1.reason, "not_in_allowlist")

        sig2 = TrendSignal(signal_id="s2", topic="robotics", score=5.0, sources=("hn",), item_ids=(), detected_at=datetime.now(timezone.utc))
        dec2 = filter_engine.evaluate(sig2, criteria=crit)
        self.assertTrue(dec2.accepted)

    # 10. Topic Filter: Score and Diversity Thresholds
    def test_topic_filter_score_and_diversity_thresholds(self) -> None:
        filter_engine = DeterministicTopicFilter()
        crit = TopicFilterCriteria(min_score=3.0, min_source_diversity=2)

        # Single source -> rejected
        sig1 = TrendSignal(signal_id="s1", topic="kubernetes", score=4.0, sources=("hn",), item_ids=(), detected_at=datetime.now(timezone.utc))
        dec1 = filter_engine.evaluate(sig1, criteria=crit)
        self.assertFalse(dec1.accepted)
        self.assertIn("insufficient_source_diversity", dec1.reason)

        # Score below min -> rejected
        sig2 = TrendSignal(signal_id="s2", topic="kubernetes", score=2.5, sources=("hn", "reddit"), item_ids=(), detected_at=datetime.now(timezone.utc))
        dec2 = filter_engine.evaluate(sig2, criteria=crit)
        self.assertFalse(dec2.accepted)
        self.assertIn("below_min_score", dec2.reason)

        # Both satisfied -> accepted
        sig3 = TrendSignal(signal_id="s3", topic="kubernetes", score=4.5, sources=("hn", "reddit"), item_ids=(), detected_at=datetime.now(timezone.utc))
        dec3 = filter_engine.evaluate(sig3, criteria=crit)
        self.assertTrue(dec3.accepted)

    # 11. Trend Lifecycle State Transitions
    def test_trend_lifecycle_state_transitions(self) -> None:
        sig = TrendSignal(signal_id="sig-lc", topic="cloud", score=3.0, sources=("rss",), item_ids=(), detected_at=datetime.now(timezone.utc))
        self.signal_repo.save_signal(sig)
        loaded = self.signal_repo.get_signal("sig-lc")
        self.assertEqual(loaded.lifecycle_state, TrendLifecycleState.DETECTED)

        self.signal_repo.update_lifecycle_state("sig-lc", TrendLifecycleState.RESEARCHING)
        self.assertEqual(self.signal_repo.get_signal("sig-lc").lifecycle_state, TrendLifecycleState.RESEARCHING)

        self.signal_repo.update_lifecycle_state("sig-lc", TrendLifecycleState.CONFIRMED)
        self.assertEqual(self.signal_repo.get_signal("sig-lc").lifecycle_state, TrendLifecycleState.CONFIRMED)

        self.signal_repo.update_lifecycle_state("sig-lc", TrendLifecycleState.NOTIFIED)
        self.assertEqual(self.signal_repo.get_signal("sig-lc").lifecycle_state, TrendLifecycleState.NOTIFIED)

    # 12. Notification Noise Prevention & Cooldown
    def test_notification_noise_prevention_and_cooldown(self) -> None:
        rule_engine = NotificationRuleEngine(self.notification_repo)
        rule = NotificationRule(min_score=2.0, cooldown_seconds=600.0)

        sig = TrendSignal(signal_id="sig-notif", topic="observability", score=3.5, sources=("hn",), item_ids=(), detected_at=datetime.now(timezone.utc))
        should_send, _ = rule_engine.should_notify(sig, rule, now=1000.0)
        self.assertTrue(should_send)

        # Record a notification dispatched at now=1000.0
        from orchestrator.notifications.models import NotificationResult
        res = NotificationResult(
            notification_id="n1",
            channel=NotificationChannel.WEBHOOK,
            destination="http://a",
            status="sent",
            timestamp=datetime.fromtimestamp(1000.0, tz=timezone.utc),
        )
        self.notification_repo.save_notification(res, metadata={"topic": "observability", "title": "Market Signal: Observability"})

        # Check again at now=1100.0 (< 600s cooldown)
        should_send_2, reason = rule_engine.should_notify(sig, rule, now=1100.0)
        self.assertFalse(should_send_2)
        self.assertIn("cooldown_active", reason)

    # 13. Configuration Versioning and Audit
    def test_configuration_versioning_and_audit(self) -> None:
        self.cp.pause_runtime(actor_id="admin-1", actor_role=AgentRole.ADMIN, reason="Audit Test")
        versions = self.version_repo.list_versions(limit=10)
        self.assertTrue(len(versions) >= 1)
        self.assertEqual(versions[0]["config_type"], "runtime_state")
        self.assertEqual(versions[0]["reason"], "Audit Test")

    # 14. Command Validation Rejects Malformed Input
    def test_command_validation_rejects_malformed_input(self) -> None:
        # Invalid source name
        with self.assertRaises(ValueError):
            self.cp.configure_source("bad source!", 100.0, actor_id="admin-1", actor_role=AgentRole.ADMIN)

        # Negative / unsafe interval
        with self.assertRaises(ValueError):
            self.cp.configure_source("reddit", 5.0, actor_id="admin-1", actor_role=AgentRole.ADMIN)

    # 15. Arbitrary Code Rejection (Security)
    def test_arbitrary_shell_and_python_code_rejection(self) -> None:
        with self.assertRaises(ValueError):
            self.cp.pause_source("; rm -rf / ;", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        with self.assertRaises(ValueError):
            self.cp.pause_source("__import__('os').system('id')", actor_id="admin-1", actor_role=AgentRole.ADMIN)

    # 16. Restart Persistence of Controls & Topic Filters
    def test_restart_persistence_of_controls_and_filters(self) -> None:
        self.cp.pause_source("rss", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.cp.configure_topic_filter(TopicFilterCriteria(allowed_keywords=("python", "agents"), min_score=2.2), actor_id="admin-1", actor_role=AgentRole.ADMIN)

        # Simulate fresh reload from same DB
        fresh_source_repo = SQLiteSourceControlRepository(self.db)
        fresh_filter_repo = SQLiteTopicFilterRepository(self.db)

        self.assertTrue(fresh_source_repo.is_source_paused("rss"))
        f = fresh_filter_repo.get_filter()
        self.assertEqual(f.allowed_keywords, ("python", "agents"))
        self.assertEqual(f.min_score, 2.2)

    # 17. Trigger Research
    def test_trigger_research_creates_persisted_task(self) -> None:
        res = self.cp.trigger_research("Autonomous LLM Agents", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertEqual(res["status"], "succeeded")
        task_id = res["task_id"]
        t = self.task_repo.get_task(task_id)
        self.assertIsNotNone(t)
        self.assertEqual(t.role, AgentRole.RESEARCH)

    # 18. End-to-End Control to Notification Pipeline
    def test_end_to_end_control_to_notification_pipeline(self) -> None:
        # Configure topic filter via control plane
        crit = TopicFilterCriteria(allowed_keywords=("resilience",), min_score=1.0, notification_threshold=1.5)
        self.cp.configure_topic_filter(crit, actor_id="admin-1", actor_role=AgentRole.ADMIN)

        source = RSSFeedSource(
            "https://test.com",
            fetcher=lambda u: (
                '<rss><channel>'
                '<item><title>Alpha Resilience Architecture</title><link>https://test.com/1</link></item>'
                '<item><title>Beta Resilience Operations</title><link>https://test.com/2</link></item>'
                '</channel></rss>'
            ),
        )
        source.source_name = "test_rss"

        pipeline = IngestionPipeline(policy_engine=self.policy, audit_logger=self.audit, ingestion_repo=self.ingestion_repo, sources=[source])
        detector = TrendDetector(signal_repo=self.signal_repo, audit_logger=self.audit, min_score=1.0)

        dispatched = []
        broker = NotificationBroker(
            policy_engine=self.policy,
            audit_logger=self.audit,
            notification_repo=self.notification_repo,
            senders={NotificationChannel.WEBHOOK: WebhookSender(transport=lambda u, d, h: (dispatched.append(d), (200, "OK"))[1])},
        )

        delivery_loop = TrendDeliveryLoop(
            ingestion_pipeline=pipeline,
            trend_detector=detector,
            research_agent=MockResearchAgent("Resilience findings"),
            notification_broker=broker,
            control_repo=self.control_repo,
            source_repo=self.source_repo,
            filter_repo=self.filter_repo,
        )

        res = delivery_loop.run_cycle()
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.items_ingested, 2)
        self.assertEqual(len(res.signals_detected), 1)
        self.assertEqual(len(dispatched), 1)

        sig = self.signal_repo.get_signal(res.signals_detected[0].signal_id)
        self.assertEqual(sig.lifecycle_state, TrendLifecycleState.NOTIFIED)


if __name__ == "__main__":
    unittest.main()
