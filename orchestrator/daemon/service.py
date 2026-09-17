"""Production TrendNotify runtime service daemon with graceful lifecycle management."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import signal
import threading
import time
from typing import Any

from orchestrator.agents.registry import AgentRegistry
from orchestrator.agents.research import create_research_agent
from orchestrator.agents.specialists import register_engineering_agents, register_foundation_specialists
from orchestrator.config import load_configuration
from orchestrator.control.service import ControlPlane
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import PolicyEngine
from orchestrator.delivery.loop_ingestion import TrendDeliveryLoop
from orchestrator.ingestion.pipeline import IngestionPipeline
from orchestrator.ingestion.sources import HackerNewsSource, RedditSource, RSSFeedSource
from orchestrator.logging import configure_logging
from orchestrator.notifications.broker import NotificationBroker
from orchestrator.notifications.rules import NotificationRuleEngine
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteConfigVersionRepository,
    SQLiteControlStateRepository,
    SQLiteDatabase,
    SQLiteDeploymentRepository,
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
from orchestrator.telemetry.alerts import OperationalAlertManager
from orchestrator.telemetry.health import RuntimeHealthMonitor
from orchestrator.tools.git_tools import register_git_tools
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry
from orchestrator.trends.detector import TrendDetector
from orchestrator.trends.filter import DeterministicTopicFilter
from orchestrator.worker.daemon import WorkerDaemon
from orchestrator.agents.resolver import EffectiveCapabilityResolver
from orchestrator.security.credentials import InMemoryCredentialBroker, CredentialBroker
from orchestrator.skills.discovery_service import AutonomousAcquisitionService
from orchestrator.skills.models import ResourceBudget
from orchestrator.skills.sqlite import (
    SQLiteAcquisitionRepository,
    SQLiteKnowledgeRepository,
    SQLiteMCPRepository,
    SQLiteSkillRepository,
)

logger = logging.getLogger("orchestrator.daemon.service")


class TrendNotifyRuntime:
    """Composition root and supervisor daemon for TrendNotify."""

    def __init__(
        self,
        config_dir: str | Path = "/home/ssm-user/trendnotify/config",
        db_path: str = "/home/ssm-user/trendnotify/data/trendnotify.db",
        log_file: str | None = "/home/ssm-user/trendnotify/logs/runtime.log",
    ) -> None:
        self.config_dir = Path(config_dir)
        self.db_path = db_path
        self.log_file = log_file
        self.stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

        configure_logging(level=logging.INFO, log_file=self.log_file)
        logger.info("Initializing TrendNotifyRuntime (db=%s, config=%s)", self.db_path, self.config_dir)

        self.db = SQLiteDatabase(self.db_path)
        self.task_repo = SQLiteTaskRepository(self.db)
        self.plan_repo = SQLitePlanRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.memory_repo = SQLiteScopedMemoryRepository(self.db)
        self.audit_logger = SQLiteAuditLogger(self.db)
        self.deployment_repo = SQLiteDeploymentRepository(self.db)
        self.ingestion_repo = SQLiteIngestionRepository(self.db)
        self.signal_repo = SQLiteTrendSignalRepository(self.db)
        self.notification_repo = SQLiteNotificationRepository(self.db)
        self.metrics_repo = SQLiteOperationalMetricsRepository(self.db)

        # Phase 11: Control Plane Repositories
        self.control_repo = SQLiteControlStateRepository(self.db)
        self.source_repo = SQLiteSourceControlRepository(self.db)
        self.filter_repo = SQLiteTopicFilterRepository(self.db)
        self.version_repo = SQLiteConfigVersionRepository(self.db)

        self.config = load_configuration(self.config_dir)
        self.policy = PolicyEngine(list(self.config.policy_rules))
        self.registry = AgentRegistry()
        self.tool_registry = ToolRegistry()

        # Phase 14: Skill and Autonomous Acquisition
        self.skill_repo = SQLiteSkillRepository(self.db)
        self.mcp_repo = SQLiteMCPRepository(self.db)
        self.knowledge_repo = SQLiteKnowledgeRepository(self.db)
        self.acquisition_repo = SQLiteAcquisitionRepository(self.db)
        self.credential_broker = InMemoryCredentialBroker()

        self.acquisition_service = AutonomousAcquisitionService(
            skill_repo=self.skill_repo,
            mcp_repo=self.mcp_repo,
            knowledge_repo=self.knowledge_repo,
            acquisition_repo=self.acquisition_repo,
            policy_engine=self.policy,
            credential_broker=self.credential_broker,
            audit_logger=self.audit_logger,
            budget=ResourceBudget(max_candidates=5, max_evaluations_per_cycle=3),
        )

        self.capability_resolver = EffectiveCapabilityResolver(
            skill_repo=self.skill_repo,
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
        )
        self.registry.set_resolver(self.capability_resolver)

        self.orchestrator = Orchestrator(
            policy=self.policy,
            agents=self.registry,
            tools=self.tool_registry,
            audit=self.audit_logger,
            credentials=self.credential_broker,
            task_repo=self.task_repo,
            plan_repo=self.plan_repo,
            history_repo=self.history_repo,
            scoped_memory=self.memory_repo,
            acquisition_service=self.acquisition_service,
            skill_repo=self.skill_repo,
        )

                # Phase 15: Execution and Continuous Improvement
        from orchestrator.products.sqlite import SQLiteProductRepository
        from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
        from orchestrator.execution.manager import AutonomousExecutionManager
        from orchestrator.delivery.deployer import SafeDeploymentPipeline, LocalGitDeploymentExecutor
        from orchestrator.delivery.models import DeploymentConfig, Environment
        from orchestrator.deployment.cloudflare import CloudflarePreviewDeployer

        self.product_repo = SQLiteProductRepository(self.db)
        self.execution_repo = SQLiteExecutionStateRepository(self.db)

        self.deploy_executor = LocalGitDeploymentExecutor(repo_dir="/home/ssm-user/trendnotify")
        self.deployment_pipeline = SafeDeploymentPipeline(
            executor=self.deploy_executor,
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            deployment_repo=self.deployment_repo,
            config=DeploymentConfig(
                environment=Environment.PRODUCTION,
                allowed_branches=("main", "feature/.*", "agent/.*"),
                approval_required=False,
            ),
        )

        from orchestrator.browser.driver import PlaywrightBrowserDriver
        from orchestrator.browser.qa_engine import BrowserQAEngine
        from orchestrator.browser.target_allowlist import BrowserTargetAuthorizer
        from orchestrator.daemon.loop_products import AutonomousProductLoop
        from orchestrator.execution.api_qa import APIQAEngine
        from orchestrator.tools.figma_mcp import FigmaContextExtractor, create_figma_tool
        from orchestrator.tools.playwright_mcp import create_playwright_mcp_tool

        self.browser_driver = PlaywrightBrowserDriver()
        self.browser_authorizer = BrowserTargetAuthorizer()
        self.browser_qa_engine = BrowserQAEngine(driver=self.browser_driver)
        self.api_qa_engine = APIQAEngine()

        self.cloudflare_deployer = CloudflarePreviewDeployer(
            credential_broker=self.credential_broker,
            browser_qa_engine=self.browser_qa_engine,
        )

        self.execution_manager = AutonomousExecutionManager(
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            task_repo=self.task_repo,
            orchestrator=self.orchestrator,
            execution_repo=self.execution_repo,
            deployment_pipeline=self.deployment_pipeline,
            cloudflare_deployer=self.cloudflare_deployer,
            acquisition_service=self.acquisition_service,
            browser_qa_engine=self.browser_qa_engine,
            api_qa_engine=self.api_qa_engine,
        )

        self.product_loop = AutonomousProductLoop(
            execution_manager=self.execution_manager,
            product_repo=self.product_repo,
            execution_repo=self.execution_repo,
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            tick_interval=15.0,
            cooldown_seconds=30.0,
            max_cycles_per_product=10,
        )

        self.figma_extractor = FigmaContextExtractor(
            credential_broker=self.credential_broker,
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
        )
        self.tool_registry.register(create_figma_tool(self.figma_extractor))
        self.tool_registry.register(create_playwright_mcp_tool(self.browser_driver, self.browser_authorizer))

        self.tool_registry.register(create_llm_router_tool())
        register_git_tools(self.tool_registry, "/home/ssm-user/trendnotify")
        research_desc, self.research_agent = create_research_agent(
            self.orchestrator,
            agent_id="researcher-daemon",
        )
        self.registry.register(research_desc, self.research_agent)
        register_foundation_specialists(self.registry, self.tool_registry)
        register_engineering_agents(self.registry, self.orchestrator, "/home/ssm-user/trendnotify")

        self.worker = WorkerDaemon(
            self.orchestrator,
            worker_id="daemon-worker-1",
            poll_interval=1.0,
        )

        hn_source = HackerNewsSource()
        rss_source = RSSFeedSource("https://news.ycombinator.com/rss")
        reddit_source = RedditSource("technology")
        self.ingestion_pipeline = IngestionPipeline(
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            ingestion_repo=self.ingestion_repo,
            sources=[hn_source, rss_source, reddit_source],
        )

        self.scheduler = AdaptiveSourceScheduler()
        # Initialize scheduler with persisted intervals if present
        hn_ctrl = self.source_repo.get_source_control("hackernews")
        rss_ctrl = self.source_repo.get_source_control("rss")
        reddit_ctrl = self.source_repo.get_source_control("reddit")
        self.scheduler.register_source(hn_source.source_name, configured_interval=hn_ctrl["configured_interval"] if hn_ctrl else 300.0)
        self.scheduler.register_source(rss_source.source_name, configured_interval=rss_ctrl["configured_interval"] if rss_ctrl else 600.0)
        self.scheduler.register_source(reddit_source.source_name, configured_interval=reddit_ctrl["configured_interval"] if reddit_ctrl else 600.0)

        self.trend_detector = TrendDetector(
            signal_repo=self.signal_repo,
            audit_logger=self.audit_logger,
            min_score=1.5,
        )
        self.notification_broker = NotificationBroker(
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            notification_repo=self.notification_repo,
        )

        # Phase 11: Topic filter and notification rule engine
        self.topic_filter = DeterministicTopicFilter()
        self.rule_engine = NotificationRuleEngine(self.notification_repo)

        self.delivery_loop = TrendDeliveryLoop(
            ingestion_pipeline=self.ingestion_pipeline,
            trend_detector=self.trend_detector,
            research_agent=self.research_agent,
            notification_broker=self.notification_broker,
            scheduler=self.scheduler,
            orchestrator=self.orchestrator,
            control_repo=self.control_repo,
            source_repo=self.source_repo,
            filter_repo=self.filter_repo,
            topic_filter=self.topic_filter,
            rule_engine=self.rule_engine,
        )

        self.health_monitor = RuntimeHealthMonitor(
            db=self.db,
            orchestrator=self.orchestrator,
            worker=self.worker,
            delivery_loop=self.delivery_loop,
            metrics_repo=self.metrics_repo,
        )
        self.alert_manager = OperationalAlertManager(
            notification_broker=self.notification_broker,
        )

        self.control_plane = ControlPlane(
            execution_manager=self.execution_manager,
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            control_repo=self.control_repo,
            source_repo=self.source_repo,
            filter_repo=self.filter_repo,
            version_repo=self.version_repo,
            signal_repo=self.signal_repo,
            task_repo=self.task_repo,
            notification_repo=self.notification_repo,
            scheduler=self.scheduler,
            delivery_loop=self.delivery_loop,
            orchestrator=self.orchestrator,
        )

        from orchestrator.cto.executor import CTOExecutor
        from orchestrator.cto.interpreter import CTOInterpreter
        from orchestrator.cto.reasoner import CTOReasoner

        self.cto_reasoner = CTOReasoner(
            coordinator=self.orchestrator,
            policy_engine=self.policy,
        )
        self.cto_executor = CTOExecutor(
            policy_engine=self.policy,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            execution_manager=self.execution_manager,
            execution_repo=self.execution_repo,
            reasoner=self.cto_reasoner,
            interpreter=CTOInterpreter(reasoner=self.cto_reasoner),
        )

    def _worker_thread_main(self) -> None:
        logger.info("WorkerDaemon thread started.")
        self.worker.run_continuous(stop_event=self.stop_event, idle_sleep=1.0)
        logger.info("WorkerDaemon thread stopped.")

    def _delivery_thread_main(self) -> None:
        logger.info("TrendDeliveryLoop thread started.")
        self.delivery_loop.run_continuous(stop_event=self.stop_event, tick_interval=2.0)
        logger.info("TrendDeliveryLoop thread stopped.")

    def _telemetry_thread_main(self) -> None:
        logger.info("Telemetry thread started.")
        while not self.stop_event.is_set():
            try:
                self.health_monitor.collect()
            except Exception as err:
                logger.warning("Telemetry collection error: %s", err)
            self.stop_event.wait(30.0)
        logger.info("Telemetry thread stopped.")

    def _product_thread_main(self) -> None:
        logger.info("AutonomousProductLoop thread started.")
        self.product_loop.run_continuous(stop_event=self.stop_event, tick_interval=15.0)
        logger.info("AutonomousProductLoop thread stopped.")

    def start(self) -> None:
        logger.info("Starting TrendNotifyRuntime service components...")
        self.setup_signal_handlers()

        if hasattr(self.orchestrator, "recover_state"):
            recovered = self.orchestrator.recover_state()
            logger.info("Recovered %d tasks from persistent SQLite state on boot.", len(recovered))

        w_thread = threading.Thread(target=self._worker_thread_main, name="WorkerThread", daemon=True)
        d_thread = threading.Thread(target=self._delivery_thread_main, name="DeliveryThread", daemon=True)
        t_thread = threading.Thread(target=self._telemetry_thread_main, name="TelemetryThread", daemon=True)
        p_thread = threading.Thread(target=self._product_thread_main, name="ProductLoopThread", daemon=True)

        self._threads = [w_thread, d_thread, t_thread, p_thread]
        for th in self._threads:
            th.start()

        logger.info("TrendNotifyRuntime is active and healthy.")

    def stop(self) -> None:
        logger.info("Initiating graceful shutdown of TrendNotifyRuntime...")
        self.stop_event.set()
        self.worker.stop()
        for th in self._threads:
            th.join(timeout=5.0)

        self.db.close()
        logger.info("TrendNotifyRuntime shutdown complete.")

    def setup_signal_handlers(self) -> None:
        def _handler(signum: int, frame: Any) -> None:
            logger.info("Received termination signal %s, draining service...", signum)
            self.stop()

        try:
            signal.signal(signal.SIGTERM, _handler)
            signal.signal(signal.SIGINT, _handler)
        except Exception:
            pass

    def run_forever(self) -> None:
        self.start()
        try:
            while not self.stop_event.is_set():
                time.sleep(1.0)
        except (KeyboardInterrupt, SystemExit):
            self.stop()


def main() -> None:
    runtime = TrendNotifyRuntime()
    runtime.run_forever()


if __name__ == "__main__":
    main()
