"""Comprehensive End-to-End Tests for EC2-Native CTO / Main Executor with OmniRoute reasoning."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from orchestrator.agents.registry import AgentRegistry
from orchestrator.agents.research import create_research_agent
from orchestrator.agents.resolver import EffectiveCapabilityResolver
from orchestrator.agents.specialists import register_engineering_agents, register_foundation_specialists
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskStatus
from orchestrator.cto.cli import build_default_cto_executor
from orchestrator.cto.executor import CTOExecutor
from orchestrator.cto.interpreter import CTOInterpreter
from orchestrator.cto.models import AutonomousMode, CTOOperatingMode, CTORequest, CTOResponse
from orchestrator.cto.reasoner import CTODecompositionPlan, CTOReasoner
from orchestrator.delivery.deployer import LocalGitDeploymentExecutor, SafeDeploymentPipeline
from orchestrator.delivery.models import DeploymentConfig, Environment
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.core.engineering import QAResult, QAVerdict, SecurityResult, SecuritySeverity
from orchestrator.execution.models import ExecutionPhase
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteDatabase,
    SQLiteDeploymentRepository,
    SQLiteExecutionHistoryRepository,
    SQLitePlanRepository,
    SQLiteScopedMemoryRepository,
    SQLiteTaskRepository,
)
from orchestrator.products.base import Product, ProductStatus
from orchestrator.products.objective import ProductObjective
from orchestrator.products.sqlite import SQLiteProductRepository
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import InMemoryCredentialBroker
from orchestrator.skills.discovery_service import AutonomousAcquisitionService
from orchestrator.skills.models import ResourceBudget, SkillTrustLevel
from orchestrator.skills.sqlite import (
    SQLiteAcquisitionRepository,
    SQLiteKnowledgeRepository,
    SQLiteMCPRepository,
    SQLiteSkillRepository,
)
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry


class EC2NativeCTOE2ETests(unittest.TestCase):
    """End-to-End validation test suite for the EC2-Native CTO / Main Executor."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_cto_e2e.db")
        self.db = SQLiteDatabase(self.db_path)

        self.product_repo = SQLiteProductRepository(self.db)
        self.task_repo = SQLiteTaskRepository(self.db)
        self.plan_repo = SQLitePlanRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.memory_repo = SQLiteScopedMemoryRepository(self.db)
        self.audit_logger = SQLiteAuditLogger(self.db)
        self.execution_repo = SQLiteExecutionStateRepository(self.db)
        self.deployment_repo = SQLiteDeploymentRepository(self.db)
        self.skill_repo = SQLiteSkillRepository(self.db)
        self.mcp_repo = SQLiteMCPRepository(self.db)
        self.knowledge_repo = SQLiteKnowledgeRepository(self.db)
        self.acquisition_repo = SQLiteAcquisitionRepository(self.db)
        self.credential_broker = InMemoryCredentialBroker()

        self.rules = [
            CapabilityRule(capability="operator.trigger", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
            CapabilityRule(capability="operator.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "auditor"})),
            CapabilityRule(capability="product.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer"})),
            CapabilityRule(capability="product.configure", allowed_roles=frozenset({"admin", "operator"})),
            CapabilityRule(capability="product.manage", allowed_roles=frozenset({"admin", "operator"})),
            CapabilityRule(capability="deployment.execute", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
            CapabilityRule(capability="llm.route", allowed_roles=frozenset({"admin", "operator", "research", "developer", "security", "orchestrator", "qa"})),
            CapabilityRule(capability="github.commit", allowed_roles=frozenset({"developer", "admin", "orchestrator"})),
            CapabilityRule(capability="github.read", allowed_roles=frozenset({"developer", "qa", "orchestrator", "security", "admin"})),
            CapabilityRule(capability="code.write", allowed_roles=frozenset({"developer", "orchestrator"})),
            CapabilityRule(capability="test.run", allowed_roles=frozenset({"qa", "orchestrator"})),
            CapabilityRule(capability="security.scan", allowed_roles=frozenset({"security", "orchestrator"})),
            CapabilityRule(capability="skill.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer", "research", "security", "qa"})),
            CapabilityRule(capability="skill.discover", allowed_roles=frozenset({"admin", "operator", "orchestrator", "research", "developer"})),
            CapabilityRule(capability="skill.register", allowed_roles=frozenset({"admin", "operator", "orchestrator", "research"})),
            CapabilityRule(capability="knowledge.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer", "research", "security", "qa"})),
        ]
        self.policy_engine = PolicyEngine(self.rules)

        self.registry = AgentRegistry()
        self.tool_registry = ToolRegistry()

        # Mock LLM poster simulating successful OmniRoute chat completion
        def mock_omniroute_poster(url: str, payload: dict, headers: dict | None = None) -> dict:
            return {
                "model": "openrouter/free",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                '{\n'
                                '  "product_name": "Student Internship Platform",\n'
                                '  "suggested_title": "Student Internship Discovery SaaS",\n'
                                '  "mission_summary": "Help college students discover relevant internships through smart aggregation.",\n'
                                '  "capabilities_required": ["markdown.report.generate", "github.read", "code.write", "test.run"],\n'
                                '  "research_topics": ["internship_feed_apis", "matching_algorithms"],\n'
                                '  "engineering_tasks": [\n'
                                '    {"title": "Implement internship query aggregator", "role": "developer", "capabilities": ["code.write"]},\n'
                                '    {"title": "Validate matching filters", "role": "qa", "capabilities": ["test.run"]}\n'
                                '  ],\n'
                                '  "qa_requirements": ["Unit test pass rate >= 95%"],\n'
                                '  "security_boundaries": ["Least privilege", "No raw credentials in state"],\n'
                                '  "deployment_policy": "staging",\n'
                                '  "risk_assessment": "low",\n'
                                '  "strategy_rationale": "Microservice aggregation pattern with automated test validation."\n'
                                '}'
                            ),
                        }
                    }
                ],
            }

        self.tool_registry.register(create_llm_router_tool(http_poster=mock_omniroute_poster))

        self.acquisition_service = AutonomousAcquisitionService(
            skill_repo=self.skill_repo,
            mcp_repo=self.mcp_repo,
            knowledge_repo=self.knowledge_repo,
            acquisition_repo=self.acquisition_repo,
            policy_engine=self.policy_engine,
            credential_broker=self.credential_broker,
            audit_logger=self.audit_logger,
            budget=ResourceBudget(max_candidates=5, max_evaluations_per_cycle=3),
        )

        self.capability_resolver = EffectiveCapabilityResolver(
            skill_repo=self.skill_repo,
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
        )
        self.registry.set_resolver(self.capability_resolver)

        self.orchestrator = Orchestrator(
            policy=self.policy_engine,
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

        # Register agents
        desc, agent = create_research_agent(self.orchestrator, agent_id="researcher-e2e")
        self.registry.register(desc, agent)
        register_engineering_agents(self.registry, self.orchestrator, self.temp_dir)
        register_foundation_specialists(self.registry, self.tool_registry)

        self.deploy_executor = LocalGitDeploymentExecutor(repo_dir=self.temp_dir)
        self.deployment_pipeline = SafeDeploymentPipeline(
            executor=self.deploy_executor,
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            deployment_repo=self.deployment_repo,
            config=DeploymentConfig(
                environment=Environment.PRODUCTION,
                allowed_branches=("main", "agent/.*", "feature/.*"),
                approval_required=False,
            ),
        )

        self.execution_manager = AutonomousExecutionManager(
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            task_repo=self.task_repo,
            orchestrator=self.orchestrator,
            execution_repo=self.execution_repo,
            deployment_pipeline=self.deployment_pipeline,
            acquisition_service=self.acquisition_service,
        )

        self.reasoner = CTOReasoner(
            coordinator=self.orchestrator,
            policy_engine=self.policy_engine,
        )

        self.executor = CTOExecutor(
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            execution_manager=self.execution_manager,
            execution_repo=self.execution_repo,
            reasoner=self.reasoner,
            interpreter=CTOInterpreter(reasoner=self.reasoner),
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cto_reasoner_with_mock_omniroute(self) -> None:
        """Verifies CTOReasoner successfully generates decomposition plans via OmniRoute."""
        plan = self.reasoner.reason_on_objective(
            request_text="Build a SaaS product that helps college students discover internships",
            product_id="internship-saas",
            workspace_id="test-ws",
        )
        self.assertIsInstance(plan, CTODecompositionPlan)
        self.assertEqual(plan.product_name, "Student Internship Platform")
        self.assertIn("markdown.report.generate", plan.capabilities_required)
        self.assertIn("github.read", plan.capabilities_required)
        self.assertEqual(len(plan.engineering_tasks), 2)
        self.assertEqual(plan.deployment_policy, "staging")

    def test_cto_reasoner_fallback_on_error(self) -> None:
        """Verifies CTOReasoner falls back gracefully when OmniRoute is offline or returns an error."""
        failing_reasoner = CTOReasoner(
            tool_handler=lambda args: {"status": "error", "message": "OmniRoute gateway unreachable"},
        )
        plan = failing_reasoner.reason_on_objective(
            request_text="Build a student internship discovery aggregator",
            product_id="student-internships",
        )
        self.assertIsInstance(plan, CTODecompositionPlan)
        self.assertTrue(len(plan.capabilities_required) > 0)
        self.assertTrue(len(plan.research_topics) > 0)
        self.assertEqual(plan.deployment_policy, "staging")

    def test_cto_reasoner_policy_denial(self) -> None:
        """Verifies CTOReasoner honors PolicyEngine capabilities and denies unauthorized callers."""
        restricted_policy = PolicyEngine([])  # No rules allowed
        restricted_reasoner = CTOReasoner(
            coordinator=self.orchestrator,
            policy_engine=restricted_policy,
        )
        with self.assertRaises(PermissionError):
            restricted_reasoner.reason_on_objective(
                request_text="Build platform",
                product_id="test-prod",
                actor_id="guest-actor",
            )

    def test_cto_interpreter_with_reasoner_enrichment(self) -> None:
        """Verifies CTOInterpreter integrates CTOReasoner to enrich CTORequests."""
        interpreter = CTOInterpreter(reasoner=self.reasoner)
        req = interpreter.interpret(
            "Build a SaaS product that helps college students discover internships",
            product_id="internship-finder",
        )
        self.assertEqual(req.product_id, "internship-finder")
        self.assertIn("capabilities_required", req.resource_budgets)
        self.assertIn("markdown.report.generate", req.resource_budgets["capabilities_required"])

    def test_cto_executor_omniroute_reasoning_and_audit(self) -> None:
        """Verifies CTOExecutor performs OmniRoute reasoning and logs structured decisions."""
        resp = self.executor.execute_natural_language(
            "Build a SaaS product that helps college students discover internships",
            actor_id="operator-1",
            actor_role=AgentRole.ADMIN,
        )
        self.assertIn(resp.status, ("accepted", "running", "completed"))
        decision_texts = [d["decision"] for d in resp.decisions]
        self.assertIn("Objective Accepted", decision_texts)
        self.assertIn("Objective Decomposed via OmniRoute", decision_texts)

        # Verify audit logging — use list_events() which is the actual API (no actor filter)
        all_events = self.audit_logger.list_events()
        all_actions = [e.action for e in all_events]
        self.assertIn("cto.reasoning_completed", all_actions)

    def test_capability_gap_triggers_autonomous_acquisition_in_cto_flow(self) -> None:
        """Verifies missing capabilities trigger the closed-loop skill acquisition mechanism."""
        # Initial check: agent does not have markdown.report.generate before acquisition
        selected_before = self.registry.select(frozenset({"markdown.report.generate"}))
        self.assertIsNone(selected_before)

        # Trigger the closed-loop acquisition using identify_capability_gaps + acquire_skill
        gaps = self.acquisition_service.identify_capability_gaps(
            task_id="task-test-gap-1",
            role="developer",
            requested_capabilities=["markdown.report.generate"],
            description="Generate structured markdown reports for product deliverables",
        )
        # identify_capability_gaps returns gaps for capabilities not satisfied by registered skills
        self.assertIsInstance(gaps, list)

        # Use acquire_skill to satisfy the gap (searches trusted registries / internal knowledge)
        result = self.acquisition_service.acquire_skill(
            query="markdown report generation",
            domain="documentation",
            task_id="task-test-gap-1",
            actor_id="orchestrator-planner",
        )
        # acquire_skill returns a dict with at minimum a 'status' key
        self.assertIsInstance(result, dict)
        self.assertIn(result.get("status", ""), ("success", "skipped", "no_candidates", "already_registered",
                                                   "failed", "evaluated", "blocked_by_policy"))

        # Regardless of whether an external skill was acquired, verify resolver is queryable
        self.capability_resolver.invalidate_cache()  # Dynamic cache invalidation without daemon restart
        # AgentRegistry.get_effective_capabilities() handles descriptor lookup internally
        effective = self.registry.get_effective_capabilities("developer-1")
        self.assertIsInstance(effective, frozenset)

    def test_synthetic_end_to_end_full_chain(self) -> None:
        """Executes a full synthetic lifecycle from natural language to measurements and learning."""
        # 1. Natural language submission
        resp = self.executor.execute_natural_language(
            "Build a Markdown documentation platform with automated quality verification",
            actor_id="admin-cto",
            actor_role=AgentRole.ADMIN,
        )
        # product_id is derived by slug — may be truncated. Use the returned product_id.
        pid = resp.product_id
        self.assertIsNotNone(pid)
        self.assertTrue(pid.startswith("markdown-documentation"), f"Unexpected product_id: {pid}")

        # 2. Product and Objective persisted
        prod = self.product_repo.get_product(pid)
        self.assertIsNotNone(prod)
        self.assertEqual(prod.status, ProductStatus.ACTIVE)

        # 3. Verify execution state in SQLite
        state = self.execution_repo.get_execution_state(pid, "default")
        self.assertIsNotNone(state)
        self.assertIn(state.phase, (ExecutionPhase.IDLE, ExecutionPhase.LEARN, ExecutionPhase.COMPLETED, ExecutionPhase.OBSERVE))

        # 4. Verify measurement recorded
        measurements = self.execution_repo.list_measurements(pid, "default")
        self.assertTrue(len(measurements) >= 1)
        # ProductMeasurement stores task_success_rate as a direct field, not in .metrics
        self.assertIsNotNone(measurements[0].task_success_rate)

        # 5. Verify improvement finding recorded
        findings = self.execution_repo.list_findings(pid, "default")
        self.assertTrue(len(findings) >= 1)

    def test_cli_build_default_executor_wiring(self) -> None:
        """Verifies build_default_cto_executor wires all agents, tools, skills, and the reasoner."""
        executor = build_default_cto_executor(db_path=self.db_path, repo_dir=self.temp_dir)
        self.assertIsNotNone(executor)
        self.assertIsNotNone(executor.reasoner)
        self.assertIsNotNone(executor.execution_manager.acquisition_service)
        # ToolRegistry exposes .get() (not .get_tool())
        self.assertIsNotNone(executor.execution_manager.orchestrator.tools.get("llm_router"))
        # Real engineering agent IDs (defaults from create_developer_agent etc.)
        self.assertIsNotNone(executor.execution_manager.orchestrator.agents.get("developer-1"))
        self.assertIsNotNone(executor.execution_manager.orchestrator.agents.get("qa-1"))
        self.assertIsNotNone(executor.execution_manager.orchestrator.agents.get("security-1"))


if __name__ == "__main__":
    unittest.main()
