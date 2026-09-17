"""Comprehensive test suite for Phase 20: Universal Full-Stack Product Synthesis & Design Intelligence."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock

from orchestrator.core.task import Task, TaskStatus
from orchestrator.execution.api_qa import APIQAEngine, APIQAReport
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.models import AutonomousMode, ExecutionPhase, ExecutionState, ReviewEvaluation
from orchestrator.operator.opportunity import Opportunity, OpportunityStatus, OpportunityType
from orchestrator.products.base import Product, ProductObjective, ProductStatus
from orchestrator.products.domain_engine import (
    DesignSystemTokens,
    DomainEntityDeriver,
    DomainField,
    DomainModel,
)
from orchestrator.products.initializer import ProjectStructureManifest
from orchestrator.products.synthesizer import UniversalProductSynthesizer
from orchestrator.security.capabilities import Capability
from orchestrator.skills.discovery_service import SkillsShDiscoveryAdapter, VercelFindSkillsAdapter
from orchestrator.skills.security_validator import SkillSecurityValidator
from orchestrator.tools.figma_mcp import FigmaContextExtractor, create_figma_tool
from orchestrator.tools.playwright_mcp import PlaywrightMCPTool, create_playwright_mcp_tool


class TestDomainEntityDeriver(unittest.TestCase):
    """Verifies that domain entities, tables, fields, and constraints are dynamically derived."""

    def setUp(self) -> None:
        self.deriver = DomainEntityDeriver()

    def test_derive_expense_tracker(self) -> None:
        model = self.deriver.derive_model("expense-flow", "ExpenseFlow", "Expense tracking SaaS with budgets and categories")
        self.assertEqual(model.product_id, "expense-flow")
        entity_names = [e.name for e in model.entities]
        self.assertIn("Category", entity_names)
        self.assertIn("Expense", entity_names)

        expense = model.get_entity("Expense")
        self.assertIsNotNone(expense)
        field_names = [f.name for f in expense.fields]
        self.assertIn("amount", field_names)
        self.assertIn("currency", field_names)
        self.assertIn("category_id", field_names)

    def test_derive_inventory_system(self) -> None:
        model = self.deriver.derive_model("stock-master", "StockMaster", "Warehouse inventory and stock tracking platform")
        entity_names = [e.name for e in model.entities]
        self.assertIn("Warehouse", entity_names)
        self.assertIn("InventoryItem", entity_names)

        item = model.get_entity("InventoryItem")
        self.assertIsNotNone(item)
        field_names = [f.name for f in item.fields]
        self.assertIn("sku", field_names)
        self.assertIn("quantity", field_names)

    def test_derive_appointment_scheduler(self) -> None:
        model = self.deriver.derive_model("book-fast", "BookFast", "Client appointment booking and calendar scheduling")
        entity_names = [e.name for e in model.entities]
        self.assertIn("ServiceType", entity_names)
        self.assertIn("Appointment", entity_names)

    def test_derive_arbitrary_fallback_concept(self) -> None:
        model = self.deriver.derive_model("widget-portal", "WidgetPortal", "Generic collaborative widget management")
        entity_names = [e.name for e in model.entities]
        self.assertIn("WidgetPortal", entity_names)
        primary = model.entities[0]
        self.assertEqual(primary.table_name, "widgetportals")


class TestD1SchemaAndMigration(unittest.TestCase):
    """Verifies D1 migration generation, constraints, indexes, and execution in SQLite."""

    def setUp(self) -> None:
        self.deriver = DomainEntityDeriver()
        self.model = self.deriver.derive_model("budget-hub", "BudgetHub", "Expense and budget tracking")

    def test_migration_sql_syntax_and_execution(self) -> None:
        sql = self.model.generate_migration_sql()
        self.assertIn('CREATE TABLE IF NOT EXISTS "categories"', sql)
        self.assertIn('CREATE TABLE IF NOT EXISTS "expenses"', sql)
        self.assertIn('REFERENCES categories(id)', sql)
        self.assertIn('CREATE INDEX IF NOT EXISTS "idx_expenses_category_id"', sql)

        # In-memory SQLite execution test
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            conn.commit()
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cursor.fetchall()]
            self.assertIn("categories", tables)
            self.assertIn("expenses", tables)
        finally:
            conn.close()


class TestUniversalProductSynthesizerFullStack(unittest.TestCase):
    """Verifies that UniversalProductSynthesizer generates complete full-stack applications."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.temp_dir.name)
        self.synthesizer = UniversalProductSynthesizer(self.repo_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_synthesize_fullstack_expense_app(self) -> None:
        task = Task(
            task_id="task-synth-01",
            title="Build an expense tracking application called ExpenseWave",
            product_id="expensewave",
            payload={
                "product_name": "ExpenseWave",
                "mission": "Modern full-stack expense and budget management SaaS.",
            },
        )

        files = self.synthesizer.synthesize(task)
        ws_dir = self.repo_dir / "workspaces" / "expensewave"

        # 1. Manifest
        manifest_p = ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_p.is_file())
        with manifest_p.open("r", encoding="utf-8") as f:
            manifest_data = json.load(f)
        self.assertEqual(manifest_data["product_id"], "expensewave")
        self.assertIn("expenses", manifest_data["database_schema"])
        self.assertIn("/api/expenses", manifest_data["api_routes"])
        self.assertIn("db/migrations/0001_initial.sql", manifest_data["migrations"])

        # 2. D1 Migrations
        mig_p = ws_dir / "db" / "migrations" / "0001_initial.sql"
        self.assertTrue(mig_p.is_file())
        self.assertIn('CREATE TABLE IF NOT EXISTS "expenses"', mig_p.read_text(encoding="utf-8"))

        # 3. Pages Functions REST API
        func_p = ws_dir / "functions" / "api" / "expenses.ts"
        self.assertTrue(func_p.is_file())
        self.assertIn("onRequestGet", func_p.read_text(encoding="utf-8"))
        self.assertIn("onRequestPost", func_p.read_text(encoding="utf-8"))

        func_detail_p = ws_dir / "functions" / "api" / "expenses" / "[id].ts"
        self.assertTrue(func_detail_p.is_file())
        self.assertIn("onRequestPut", func_detail_p.read_text(encoding="utf-8"))
        self.assertIn("onRequestDelete", func_detail_p.read_text(encoding="utf-8"))

        # 4. Serverless DB & Client SDK
        self.assertTrue((ws_dir / "src" / "server" / "db.ts").is_file())
        self.assertTrue((ws_dir / "src" / "lib" / "api.ts").is_file())
        self.assertTrue((ws_dir / "src" / "lib" / "types.ts").is_file())

        # 5. Astro Pages & Layout
        self.assertTrue((ws_dir / "src" / "pages" / "index.astro").is_file())
        self.assertTrue((ws_dir / "src" / "layouts" / "Layout.astro").is_file())

        # 6. Cloudflare Wrangler Config with D1 binding
        wrangler_p = ws_dir / "wrangler.toml"
        self.assertTrue(wrangler_p.is_file())
        wrangler_content = wrangler_p.read_text(encoding="utf-8")
        self.assertIn('[[d1_databases]]', wrangler_content)
        self.assertIn('binding = "DB"', wrangler_content)

        # 7. Automated Test Suite File
        test_file_p = self.repo_dir / "tests" / "test_expensewave.py"
        self.assertTrue(test_file_p.is_file())


class TestVercelFindSkillsAndDesignSkills(unittest.TestCase):
    """Verifies Vercel find-skills discovery, design skills catalog, and security validator."""

    def setUp(self) -> None:
        self.adapter = VercelFindSkillsAdapter()
        self.validator = SkillSecurityValidator()

    def test_find_skills_discovery(self) -> None:
        results = self.adapter.find_skills("find-skills")
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].name, "find-skills")
        eval_res = self.validator.evaluate_skill(results[0])
        self.assertTrue(eval_res.is_safe)

    def test_design_skills_discovery_and_safety(self) -> None:
        for skill_name in ("impeccable", "taste", "emil"):
            results = self.adapter.search(skill_name, domain="design")
            self.assertGreaterEqual(len(results), 1, f"Failed to find design skill: {skill_name}")
            eval_res = self.validator.evaluate_skill(results[0])
            self.assertTrue(eval_res.is_safe, f"Skill {skill_name} failed security evaluation")

    def test_cloudflare_d1_fullstack_skill(self) -> None:
        results = self.adapter.search("d1", domain="backend")
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("d1", results[0].name)
        eval_res = self.validator.evaluate_skill(results[0])
        self.assertTrue(eval_res.is_safe)


class TestFigmaMCPOptionalContext(unittest.TestCase):
    """Verifies optional Figma design context extraction and autonomous fallback."""

    def test_fallback_when_credentials_unavailable(self) -> None:
        extractor = FigmaContextExtractor(credential_broker=None)
        ctx = extractor.get_design_context("taskboard", "default")
        self.assertEqual(ctx.source, "autonomous_synthesizer")
        self.assertIn("primary", ctx.color_palette)
        self.assertIn("font_family", ctx.typography)
        self.assertIn("HeaderNav", ctx.components)

    def test_authorized_extraction_when_credentials_exist(self) -> None:
        mock_broker = MagicMock()
        mock_broker.resolve.return_value = {"provider": "figma", "token": "fig_secret_token"}
        mock_audit = MagicMock()

        extractor = FigmaContextExtractor(credential_broker=mock_broker, audit_logger=mock_audit)
        ctx = extractor.get_design_context("taskboard", "default", file_key="file_abc_123")
        self.assertEqual(ctx.source, "figma_api")
        mock_audit.record.assert_called_once()


class TestPlaywrightMCPAgentTool(unittest.TestCase):
    """Verifies Playwright MCP tool agent workflows and SSRF protection enforcement."""

    def setUp(self) -> None:
        self.driver_mock = MagicMock()
        mock_res = MagicMock(
            status="verified",
            final_url="https://preview.trendnotify-app.pages.dev",
            page_title="App Dashboard",
            buttons_count=12,
            inputs_count=4,
            modals_count=1,
            links_count=6,
            console_errors=(),
            network_errors=(),
            screenshot_path="/tmp/screen.png",
        )
        self.driver_mock.execute_session.return_value = mock_res
        self.authorizer = MagicMock()
        self.tool = PlaywrightMCPTool(driver=self.driver_mock, authorizer=self.authorizer)

    def test_blocks_unauthorized_ssrf_targets(self) -> None:
        self.authorizer.is_authorized.return_value = MagicMock(permitted=False, reason="SSRF loopback rejected")
        res = self.tool.execute_action({"url": "http://127.0.0.1:20128/api", "action": "navigate"})
        self.assertFalse(res["success"])
        self.assertEqual(res["error"], "unauthorized_target")
        self.driver_mock.execute_session.assert_not_called()

    def test_executes_authorized_browser_action(self) -> None:
        self.authorizer.is_authorized.return_value = MagicMock(permitted=True, reason="Authorized")
        res = self.tool.execute_action({
            "url": "https://preview.trendnotify-app.pages.dev",
            "action": "click",
            "selector": "#submit-btn",
            "product_id": "app",
        })
        self.assertTrue(res["success"])
        self.assertEqual(res["title"], "App Dashboard")
        self.assertEqual(res["dom_summary"]["buttons"], 12)
        self.driver_mock.execute_session.assert_called_once()


class TestAPIQAEngine(unittest.TestCase):
    """Verifies the automated API QA layer testing D1 migrations, CRUD, and status codes."""

    def setUp(self) -> None:
        self.qa_engine = APIQAEngine()
        deriver = DomainEntityDeriver()
        self.model = deriver.derive_model("habits", "Habits", "Daily habit tracking application")

    def test_api_qa_execution_success(self) -> None:
        report = self.qa_engine.test_domain_model_api("habits", self.model)
        self.assertTrue(report.migration_passed)
        self.assertGreaterEqual(report.endpoints_tested, 6)
        self.assertEqual(report.failed_count, 0)
        self.assertEqual(report.pass_rate, 1.0)
        self.assertEqual(len(report.errors), 0)

    def test_api_qa_detects_broken_migration(self) -> None:
        broken_sql = "CREATE TABLE broken (id TEXT INVALID_KEYWORD,,,);"
        report = self.qa_engine.test_domain_model_api("habits", self.model, migration_sql=broken_sql)
        self.assertFalse(report.migration_passed)
        self.assertGreater(len(report.errors), 0)


class TestFullStackClosedLoopIntegration(unittest.TestCase):
    """Verifies that API QA findings are woven into VERIFY, MEASURE, and LEARN in AutonomousExecutionManager."""

    def setUp(self) -> None:
        self.policy_engine = MagicMock()
        self.policy_engine.evaluate.return_value = MagicMock(permitted=True, reason="Allowed", approval_required=False)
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
        self.api_qa_engine = MagicMock()
        self.generator = MagicMock()
        self.prioritizer = MagicMock()
        self.reviewer = MagicMock()

        opp = Opportunity(
            opportunity_id="opp-test",
            product_id="fullstack-app",
            workspace_id="default",
            type=OpportunityType.BUG,
            title="Fix API route",
            description="Fix API route",
            priority_score=0.9,
            status=OpportunityStatus.QUALIFIED,
        )
        self.generator.generate_opportunities.return_value = [opp]
        self.prioritizer.prioritize_all.return_value = (opp,)
        self.reviewer.evaluate.return_value = MagicMock(
            qa_passed=True,
            security_passed=True,
            deployment_ready=True,
            recommendation="proceed_to_deployment",
        )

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
            api_qa_engine=self.api_qa_engine,
        )

    def test_api_qa_wired_into_execution_cycle(self) -> None:
        product = Product(
            product_id="fullstack-app",
            name="FullStackApp",
            description="test fullstack application",
            status=ProductStatus.ACTIVE,
            objective=ProductObjective(mission="Test fullstack mission", product_id="fullstack-app"),
        )
        self.product_repo.get_product.return_value = product
        init_state = ExecutionState(
            state_id="st-test",
            product_id="fullstack-app",
            workspace_id="default",
            objective=product.objective,
            phase=ExecutionPhase.INIT,
            mode=AutonomousMode.AUTONOMOUS,
        )
        self.exec_repo.get_execution_state.return_value = init_state

        # Mock task succeeded
        task = Task(task_id="t-1", title="Implement API", product_id="fullstack-app")
        self.orchestrator.dispatch_next.return_value = task.transition(TaskStatus.SUCCEEDED)

        # Mock Cloudflare preview deployer
        cf_mock = MagicMock()
        cf_record_mock = MagicMock(
            deployment_url="https://preview.trendnotify-app.pages.dev",
            status=MagicMock(value="verified"),
            verification=None,
        )
        cf_mock.deploy_preview.return_value = cf_record_mock
        self.mgr.cloudflare_deployer = cf_mock

        # Mock API QA Report with a defect to test finding creation
        api_rep = APIQAReport(
            product_id="fullstack-app",
            endpoints_tested=6,
            passed_count=5,
            failed_count=1,
            pass_rate=0.833,
            results=(),
            migration_passed=True,
            errors=("POST /api/items failed: missing column price",),
        )
        self.api_qa_engine.test_domain_model_api.return_value = api_rep

        self.mgr.run_cycle("fullstack-app", "default")

        # 1. Verify API QA was executed
        self.api_qa_engine.test_domain_model_api.assert_called_once()

        # 2. Verify MeasurementEngine received API metrics
        meas_kwargs = self.measurement_engine.measure.call_args.kwargs
        self.assertEqual(meas_kwargs["runtime_metrics"]["api_pass_rate"], 0.833)
        self.assertEqual(meas_kwargs["runtime_metrics"]["api_failed_endpoints"], 1)

        # 3. Verify API defect finding was saved to execution repo in LEARN
        saved_findings = [call.args[0] for call in self.exec_repo.save_finding.call_args_list]
        bug_findings = [f for f in saved_findings if f.category == "bug"]
        self.assertGreaterEqual(len(bug_findings), 1)
        self.assertIn("missing column price", bug_findings[0].description)


if __name__ == "__main__":
    unittest.main()
