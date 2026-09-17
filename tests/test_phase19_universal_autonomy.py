"""Unit tests for Phase 19: Universal Autonomous Product Synthesis & 24/7 Daemon Operation."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from orchestrator.agents.developer import DeveloperAgent
from orchestrator.browser.driver import BrowserExecutionResult
from orchestrator.browser.qa_engine import (
    BrowserQAEngine,
    BrowserQAReport,
    BrowserTestResult,
    VisualObservation,
)
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import QAResult, QAVerdict, SecurityResult, SecuritySeverity
from orchestrator.core.policy import CapabilityRule, PolicyDecision, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.daemon.loop_products import AutonomousProductLoop
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.models import (
    AutonomousMode,
    ExecutionPhase,
    ExecutionState,
    ProductMeasurement,
    ReviewEvaluation,
)
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.products.base import Product, ProductObjective, ProductStatus
from orchestrator.products.synthesizer import UniversalProductSynthesizer
from orchestrator.products.templates.web_astro import (
    render_index_astro,
    render_layout_astro,
    render_storage_ts,
    write_web_astro_template,
)
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability


class TestUniversalProductSynthesizer(unittest.TestCase):
    """Verifies that the CTO can synthesize any arbitrary product following the strict invariant."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmp_dir.name)
        self.synthesizer = UniversalProductSynthesizer(repo_dir=self.repo_dir)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_synthesize_arbitrary_product(self) -> None:
        """Verifies full synthesis for a brand new product (StatusPulse)."""
        task = Task(
            task_id="task-synth-001",
            title="Build real-time API uptime and status dashboard",
            product_id="statuspulse",
            payload={
                "mission": "Real-time system health and uptime monitoring portal.",
                "product_name": "StatusPulse",
            },
        )

        modified = self.synthesizer.synthesize(task)

        # 1. Check returned file paths
        self.assertIn("workspaces/statuspulse/.project_manifest.json", modified)
        self.assertIn("workspaces/statuspulse/docs/tech_research.md", modified)
        self.assertIn("workspaces/statuspulse/docs/architecture.md", modified)
        self.assertIn("workspaces/statuspulse/docs/requirements.md", modified)
        self.assertIn("workspaces/statuspulse/docs/deployment.md", modified)
        self.assertIn("workspaces/statuspulse/package.json", modified)
        self.assertIn("workspaces/statuspulse/tsconfig.json", modified)
        self.assertIn("workspaces/statuspulse/astro.config.mjs", modified)
        self.assertIn("workspaces/statuspulse/tailwind.config.mjs", modified)
        self.assertIn("workspaces/statuspulse/wrangler.toml", modified)
        self.assertIn("workspaces/statuspulse/src/layouts/Layout.astro", modified)
        self.assertIn("workspaces/statuspulse/src/pages/index.astro", modified)
        self.assertIn("workspaces/statuspulse/src/lib/types.ts", modified)
        self.assertIn("workspaces/statuspulse/src/lib/storage.ts", modified)
        self.assertIn("tests/test_statuspulse.py", modified)

        # 2. Check file content customization
        ws_dir = self.repo_dir / "workspaces" / "statuspulse"
        layout_content = (ws_dir / "src" / "layouts" / "Layout.astro").read_text(encoding="utf-8")
        self.assertIn("StatusPulse", layout_content)

        index_content = (ws_dir / "src" / "pages" / "index.astro").read_text(encoding="utf-8")
        self.assertIn("StatusPulse", index_content)
        self.assertIn("Real-time system health", index_content)

        storage_content = (ws_dir / "src" / "lib" / "storage.ts").read_text(encoding="utf-8")
        self.assertIn("trendnotify_statuspulse_items", storage_content)

        # 3. Check generated unit test suite
        test_file = self.repo_dir / "tests" / "test_statuspulse.py"
        self.assertTrue(test_file.is_file())
        test_code = test_file.read_text(encoding="utf-8")
        self.assertIn("class TestStatuspulseProduct", test_code)

    def test_synthesize_taskboard_backward_compatibility(self) -> None:
        """Verifies that synthesis for taskboard preserves the exact reference structure."""
        task = Task(
            task_id="task-synth-tb",
            title="Build modern task orchestration web application in Astro, Tailwind, and TypeScript.",
            product_id="taskboard",
            payload={"product_name": "TaskBoard"},
        )

        modified = self.synthesizer.synthesize(task)
        self.assertIn("workspaces/taskboard/src/layouts/Layout.astro", modified)
        self.assertIn("tests/test_taskboard.py", modified)

        ws_dir = self.repo_dir / "workspaces" / "taskboard"
        layout_content = (ws_dir / "src" / "layouts" / "Layout.astro").read_text(encoding="utf-8")
        self.assertIn("TaskBoard", layout_content)


class TestDeveloperAgentUniversalSynthesis(unittest.TestCase):
    """Verifies that DeveloperAgent executes universal product synthesis end-to-end."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmp_dir.name)
        self.coordinator = MagicMock()
        self.coordinator.execute_tool.side_effect = self._mock_tool_exec
        self.agent = DeveloperAgent(
            agent_id="dev-agent-1",
            coordinator=self.coordinator,
            repo_dir=self.repo_dir,
        )

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _mock_tool_exec(self, agent_id: str, tool_name: str, arguments: dict, **kwargs):
        if tool_name == "git_create_branch":
            return {"status": "created", "branch": arguments["branch_name"]}
        elif tool_name == "git_commit":
            return {"status": "committed", "commit_hash": "c0ffee19"}
        elif tool_name == "git_read":
            return {"diff": "diff --git a/workspaces/docpulse ..."}
        elif tool_name == "run_tests":
            return {"passed": True, "tests_run": 5, "failures": 0, "errors": 0}
        return {}

    def test_developer_agent_handles_new_product(self) -> None:
        task = Task(
            task_id="task-dev-001",
            title="Synthesize DocPulse documentation portal",
            product_id="docpulse",
            payload={
                "product_name": "DocPulse",
                "mission": "Interactive documentation and knowledge portal.",
            },
        )

        result = self.agent.handle(task)
        self.assertTrue(result.success)
        impl = result.output.get("implementation", {})
        self.assertIn("workspaces/docpulse/.project_manifest.json", impl.get("files_changed", ()))
        self.assertEqual(impl.get("commit_hash"), "c0ffee19")


class TestAutonomousProductLoop(unittest.TestCase):
    """Verifies background autonomous product lifecycle operation and budget boundaries."""

    def setUp(self) -> None:
        self.exec_mgr = MagicMock()
        self.product_repo = MagicMock()
        self.exec_repo = MagicMock()
        self.policy_engine = MagicMock()
        self.audit_logger = MagicMock()

        self.policy_engine.evaluate.return_value = PolicyDecision(permitted=True, reason="Allowed", approval_required=False)

        self.loop = AutonomousProductLoop(
            execution_manager=self.exec_mgr,
            product_repo=self.product_repo,
            execution_repo=self.exec_repo,
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            tick_interval=0.1,
            cooldown_seconds=10.0,
            max_cycles_per_product=2,
        )

    def test_skips_inactive_or_non_autonomous_products(self) -> None:
        p1 = Product(product_id="prod-sup", name="Supervised Prod", description="test", status=ProductStatus.ACTIVE)
        p2 = Product(product_id="prod-man", name="Manual Prod", description="test", status=ProductStatus.ACTIVE)
        self.product_repo.list_products.return_value = [p1, p2]

        state_sup = MagicMock(mode=AutonomousMode.SUPERVISED, phase=ExecutionPhase.INIT)
        state_man = MagicMock(mode=AutonomousMode.MANUAL, phase=ExecutionPhase.INIT)

        self.exec_repo.get_execution_state.side_effect = lambda pid, ws: state_sup if pid == "prod-sup" else state_man

        executed = self.loop.tick()
        self.assertEqual(executed, [])
        self.exec_mgr.run_cycle.assert_not_called()

    def test_executes_autonomous_product_and_respects_cooldown(self) -> None:
        prod = Product(product_id="prod-auto", name="Auto Prod", description="test", status=ProductStatus.ACTIVE)
        self.product_repo.list_products.return_value = [prod]

        state_auto = MagicMock(mode=AutonomousMode.AUTONOMOUS, phase=ExecutionPhase.IDLE)
        self.exec_repo.get_execution_state.return_value = state_auto

        # 1. First tick executes cycle
        executed_1 = self.loop.tick()
        self.assertEqual(executed_1, ["prod-auto"])
        self.assertEqual(self.exec_mgr.run_cycle.call_count, 1)

        # 2. Second immediate tick is skipped due to cooldown
        executed_2 = self.loop.tick()
        self.assertEqual(executed_2, [])
        self.assertEqual(self.exec_mgr.run_cycle.call_count, 1)

    def test_respects_max_cycles_budget(self) -> None:
        prod = Product(product_id="prod-budget", name="Budget Prod", description="test", status=ProductStatus.ACTIVE)
        self.product_repo.list_products.return_value = [prod]
        state_auto = MagicMock(mode=AutonomousMode.AUTONOMOUS, phase=ExecutionPhase.IDLE)
        self.exec_repo.get_execution_state.return_value = state_auto

        # Bypass cooldown for budget test
        self.loop.cooldown_seconds = 0.0

        executed_1 = self.loop.tick()
        executed_2 = self.loop.tick()
        executed_3 = self.loop.tick()  # Exceeds max_cycles_per_product=2

        self.assertEqual(executed_1, ["prod-budget"])
        self.assertEqual(executed_2, ["prod-budget"])
        self.assertEqual(executed_3, [])  # Blocked by budget
        self.assertEqual(self.exec_mgr.run_cycle.call_count, 2)


class TestClosedLoopBrowserQAIntegration(unittest.TestCase):
    """Verifies that BrowserQAEngine findings are woven into VERIFY, MEASURE, and LEARN phases."""

    def setUp(self) -> None:
        self.policy_engine = MagicMock()
        self.policy_engine.evaluate.return_value = PolicyDecision(permitted=True, reason="Allowed", approval_required=False)
        self.audit_logger = MagicMock()
        self.product_repo = MagicMock()
        self.task_repo = MagicMock()
        self.orchestrator = MagicMock()
        self.exec_repo = MagicMock()
        self.measurement_engine = MagicMock()
        self.improvement_engine = MagicMock()
        self.improvement_engine.is_strategy_blacklisted.return_value = False
        self.improvement_engine.analyze_cycle.return_value = []
        self.browser_qa_engine = MagicMock()
        self.generator = MagicMock()
        self.prioritizer = MagicMock()
        self.reviewer = MagicMock()

        opp = Opportunity(
            opportunity_id="opp-test",
            product_id="taskboard",
            workspace_id="default",
            type=OpportunityType.UX_IMPROVEMENT,
            title="Fix UI layout",
            description="Fix UI layout",
            priority_score=0.9,
            status=OpportunityStatus.QUALIFIED,
        )
        self.generator.generate_opportunities.return_value = [opp]
        self.prioritizer.prioritize_all.return_value = (opp,)

        mock_review = ReviewEvaluation(
            review_id="rev-test",
            product_id="taskboard",
            workspace_id="default",
            objective_aligned=True,
            scope_compliant=True,
            implementation_verified=True,
            qa_passed=True,
            security_passed=True,
            deployment_ready=True,
            findings=(),
            recommendation="proceed_to_deployment",
        )
        self.reviewer.evaluate.return_value = mock_review

        self.mgr = AutonomousExecutionManager(
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            task_repo=self.task_repo,
            orchestrator=self.orchestrator,
            execution_repo=self.exec_repo,
            generator=self.generator,
            prioritizer=self.prioritizer,
            reviewer=self.reviewer,
            measurement_engine=self.measurement_engine,
            improvement_engine=self.improvement_engine,
            browser_qa_engine=self.browser_qa_engine,
        )

    def test_browser_qa_triggered_during_cycle_verification(self) -> None:
        product = Product(
            product_id="taskboard",
            name="TaskBoard",
            description="test",
            status=ProductStatus.ACTIVE,
            objective=ProductObjective(mission="Test mission", product_id="taskboard"),
        )
        self.product_repo.get_product.return_value = product
        init_state = ExecutionState(
            state_id="st-test",
            product_id="taskboard",
            workspace_id="default",
            objective=product.objective,
            phase=ExecutionPhase.INIT,
            mode=AutonomousMode.AUTONOMOUS,
        )
        self.exec_repo.get_execution_state.return_value = init_state

        # Mock executed task succeeded
        task = Task(task_id="t-1", title="UI fix", product_id="taskboard")
        self.orchestrator.dispatch_next.return_value = task.transition(TaskStatus.SUCCEEDED)

        # Mock Cloudflare deployer with preview URL
        cf_mock = MagicMock()
        cf_record_mock = MagicMock()
        cf_record_mock.deployment_url = "https://preview.trendnotify-taskboard.pages.dev"
        cf_record_mock.status.value = "verified"
        cf_record_mock.verification = None
        cf_mock.deploy_preview.return_value = cf_record_mock
        self.mgr.cloudflare_deployer = cf_mock

        # Mock Browser QA Smoke Test Report
        visual_obs = VisualObservation(
            viewport_name="mobile",
            evidence_class="OBSERVED",
            description="Mobile layout clipped by 14px",
            has_horizontal_overflow=True,
        )
        qa_report = BrowserQAReport(
            product_id="taskboard",
            deployment_id="dep-test",
            target_url="https://preview.trendnotify-taskboard.pages.dev",
            status="issues_detected",
            pass_rate=0.8,
            test_count=5,
            passed_count=4,
            failed_count=1,
            results=(),
            visual_findings=(visual_obs,),
            console_errors=("ReferenceError: x is not defined",),
            network_errors=(),
            performance_metrics={},
        )
        self.browser_qa_engine.run_smoke_test.return_value = qa_report

        final_state = self.mgr.run_cycle("taskboard", "default")

        # 1. Verify BrowserQAEngine was called on the deployed URL
        self.browser_qa_engine.run_smoke_test.assert_called_once_with(
            "https://preview.trendnotify-taskboard.pages.dev",
            "taskboard",
        )

        # 2. Verify MeasurementEngine received browser metrics
        meas_call_kwargs = self.measurement_engine.measure.call_args.kwargs
        self.assertEqual(meas_call_kwargs["runtime_metrics"]["test_pass_rate"], 0.8)
        self.assertEqual(meas_call_kwargs["runtime_metrics"]["browser_console_errors"], 1)

        # 3. Verify visual overflow was recorded as an improvement finding
        saved_findings = [call.args[0] for call in self.exec_repo.save_finding.call_args_list]
        overflow_findings = [f for f in saved_findings if f.category == "ux_improvement" and "mobile" in f.title]
        self.assertGreaterEqual(len(overflow_findings), 1)
        self.assertEqual(overflow_findings[0].product_id, "taskboard")


if __name__ == "__main__":
    unittest.main()
