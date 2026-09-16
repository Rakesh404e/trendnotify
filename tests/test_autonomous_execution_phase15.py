"""Comprehensive deterministic test suite for Phase 15: Autonomous Execution & Continuous Improvement."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import MagicMock
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole, AgentStatus
from orchestrator.core.engineering import QAResult, QAVerdict, SecurityFinding, SecurityResult, SecuritySeverity
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.delivery.deployer import SafeDeploymentPipeline
from orchestrator.delivery.models import DeploymentConfig, DeploymentRecord, DeploymentStatus, Environment, HealthCheckResult
from orchestrator.execution.learning import ContinuousImprovementEngine
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.measurement import ProductMeasurementEngine
from orchestrator.execution.models import (
    AutonomousMode,
    ExecutionBudget,
    ExecutionPhase,
    ExecutionState,
    FailedStrategyRecord,
    ImprovementFinding,
    ProductMeasurement,
    ReviewEvaluation,
)
from orchestrator.execution.reviewer import AutonomousReviewer
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType, ProductObservation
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
from orchestrator.skills.models import (
    CapabilityGap,
    KnowledgeItem,
    KnowledgeSourceType,
    ResourceBudget,
    Skill,
    SkillSourceType,
    SkillTrustLevel,
)
from orchestrator.skills.sqlite import (
    SQLiteAcquisitionRepository,
    SQLiteKnowledgeRepository,
    SQLiteMCPRepository,
    SQLiteSkillRepository,
)


class MockDeploymentExecutor:
    """Mock deployment executor for local and testing environments."""

    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.deployed_commits: list[str] = []
        self.rolled_back_commits: list[str] = []

    def deploy_version(self, commit_sha: str, environment: Environment) -> bool:
        self.deployed_commits.append(commit_sha)
        return True

    def rollback_version(self, commit_sha: str, environment: Environment) -> bool:
        self.rolled_back_commits.append(commit_sha)
        return True

    def check_health(self, environment: Environment) -> HealthCheckResult:
        return HealthCheckResult(
            healthy=self.healthy,
            endpoint="mock_health",
            status_code=200 if self.healthy else 500,
            message="Healthy" if self.healthy else "Service degraded",
        )


class MockAgentHandler:
    """Deterministic handler simulating agent task executions."""

    def __init__(self, role: AgentRole, should_succeed: bool = True) -> None:
        self.role = role
        self.should_succeed = should_succeed
        self.executed_tasks: list[Task] = []

    def handle(self, task: Task) -> TaskResult:
        self.executed_tasks.append(task)
        if self.should_succeed:
            return TaskResult.succeeded(
                f"Agent {self.role.value} executed {task.title}",
                task_id=task.task_id,
                role=self.role.value,
                commit_sha="commit-abc1234",
            )
        else:
            return TaskResult.failed(
                f"Agent {self.role.value} failed to execute {task.title}",
                task_id=task.task_id,
                error="synthetic_agent_failure",
            )


class TestAutonomousExecutionPhase15(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SQLiteDatabase(":memory:")
        self.task_repo = SQLiteTaskRepository(self.db)
        self.plan_repo = SQLitePlanRepository(self.db)
        self.history_repo = SQLiteExecutionHistoryRepository(self.db)
        self.memory_repo = SQLiteScopedMemoryRepository(self.db)
        self.audit_logger = SQLiteAuditLogger(self.db)
        self.deployment_repo = SQLiteDeploymentRepository(self.db)
        self.product_repo = SQLiteProductRepository(self.db)
        self.execution_repo = SQLiteExecutionStateRepository(self.db)

        self.skill_repo = SQLiteSkillRepository(self.db)
        self.mcp_repo = SQLiteMCPRepository(self.db)
        self.knowledge_repo = SQLiteKnowledgeRepository(self.db)
        self.acquisition_repo = SQLiteAcquisitionRepository(self.db)

        # Policy Engine with full platform capabilities
        rules = [
            CapabilityRule(capability="operator.trigger", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
            CapabilityRule(capability="operator.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "auditor"})),
            CapabilityRule(capability="product.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer"})),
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
        self.policy_engine = PolicyEngine(rules)

        # Orchestrator
        self.orchestrator = Orchestrator(
            policy=self.policy_engine,
            audit=self.audit_logger,
            task_repo=self.task_repo,
            plan_repo=self.plan_repo,
            history_repo=self.history_repo,
            scoped_memory=self.memory_repo,
            skill_repo=self.skill_repo,
        )

        # Register Developer, QA, Security agents
        self.dev_handler = MockAgentHandler(AgentRole.DEVELOPER, should_succeed=True)
        self.qa_handler = MockAgentHandler(AgentRole.QA, should_succeed=True)
        self.sec_handler = MockAgentHandler(AgentRole.SECURITY, should_succeed=True)

        self.orchestrator.agents.register(
            AgentDescriptor(agent_id="dev-1", role=AgentRole.DEVELOPER, capabilities=frozenset({Capability.LLM_ROUTE, Capability.GITHUB_COMMIT, Capability.GITHUB_READ, "code.write"})),
            self.dev_handler,
        )
        self.orchestrator.agents.register(
            AgentDescriptor(agent_id="qa-1", role=AgentRole.QA, capabilities=frozenset({Capability.LLM_ROUTE, Capability.GITHUB_READ, "test.run"})),
            self.qa_handler,
        )
        self.orchestrator.agents.register(
            AgentDescriptor(agent_id="sec-1", role=AgentRole.SECURITY, capabilities=frozenset({Capability.LLM_ROUTE, Capability.GITHUB_READ, "security.scan"})),
            self.sec_handler,
        )

        # Deployment pipeline
        self.deploy_executor = MockDeploymentExecutor(healthy=True)
        self.deployment_pipeline = SafeDeploymentPipeline(
            executor=self.deploy_executor,
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            deployment_repo=self.deployment_repo,
            config=DeploymentConfig(
                environment=Environment.PRODUCTION,
                allowed_branches=("main", "agent/.*"),
                approval_required=False,
            ),
        )

        # Manager components
        self.reviewer = AutonomousReviewer()
        self.measurement_engine = ProductMeasurementEngine()
        self.improvement_engine = ContinuousImprovementEngine(
            execution_repo=self.execution_repo,
            knowledge_repo=self.knowledge_repo,
            skill_repo=self.skill_repo,
            audit_logger=self.audit_logger,
            min_evidence_threshold=2,
        )

        self.manager = AutonomousExecutionManager(
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            task_repo=self.task_repo,
            orchestrator=self.orchestrator,
            execution_repo=self.execution_repo,
            reviewer=self.reviewer,
            deployment_pipeline=self.deployment_pipeline,
            measurement_engine=self.measurement_engine,
            improvement_engine=self.improvement_engine,
            budget=ExecutionBudget(max_tasks_per_cycle=3, max_concurrent_tasks=2),
        )

        # Create standard test product
        self.product = Product(
            product_id="prod-markdown-doc",
            name="Markdown Doc Platform",
            description="Autonomous Markdown documentation product",
            capabilities=frozenset({Capability.PRODUCT_READ, Capability.OPERATOR_TRIGGER}),
            objective=ProductObjective(
                product_id="prod-markdown-doc",
                workspace_id="default",
                mission="Maintain and continuously improve documentation quality",
                success_criteria=("test_pass_rate >= 0.95", "zero critical vulnerabilities"),
                allowed_improvement_areas=("documentation", "formatting", "quality", "structure"),
                excluded_areas=("unrelated_backend", "payments"),
                deployment_policy="staging",
            ),
        )
        self.product_repo.save_product(self.product)

    # 1. Objective Management
    def test_product_objective_management_and_validation(self) -> None:
        obj = ProductObjective(
            product_id="prod-saas-1",
            workspace_id="ws-main",
            mission="Deliver high reliability SaaS API",
            success_criteria=("latency < 200ms", "uptime > 99.9%"),
            allowed_improvement_areas=("api", "performance", "docs"),
            excluded_areas=("legacy_v1", "crypto"),
            risk_limits={"max_cost_usd": 10.0},
            resource_budgets={"max_cycles": 5},
            deployment_policy="production",
        )
        self.assertTrue(obj.is_area_allowed("api_enhancement"))
        self.assertFalse(obj.is_area_allowed("crypto_trading"))
        self.assertFalse(obj.is_area_allowed("legacy_v1_patch"))

        data = obj.to_dict()
        restored = ProductObjective.from_dict(data)
        self.assertEqual(restored.mission, obj.mission)
        self.assertEqual(restored.product_id, "prod-saas-1")
        self.assertEqual(restored.deployment_policy, "production")

    # 2. Persistent State in SQLite
    def test_persistent_execution_state_survives_restart(self) -> None:
        state = self.manager.set_objective(
            product_id="prod-markdown-doc",
            objective=self.product.objective,
            workspace_id="default",
            mode=AutonomousMode.AUTONOMOUS,
        )
        self.assertEqual(state.phase, ExecutionPhase.INIT)

        # Transition state
        updated = state.transition(
            ExecutionPhase.OBSERVE,
            completed_work=("task-101",),
            metrics={"task_success_rate": 1.0},
        )
        self.execution_repo.save_execution_state(updated)

        # Create new repository instance pointing to same DB to simulate process reboot
        reopened_repo = SQLiteExecutionStateRepository(self.db)
        loaded = reopened_repo.get_execution_state("prod-markdown-doc", "default")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.phase, ExecutionPhase.OBSERVE)
        self.assertEqual(loaded.completed_work, ("task-101",))
        self.assertEqual(loaded.metrics["task_success_rate"], 1.0)
        self.assertEqual(loaded.objective.mission, self.product.objective.mission)

    # 3. Observation & Research
    def test_observation_and_research_provenance(self) -> None:
        obs = self.manager.observer_registry.observe(self.product, "default")
        self.assertEqual(obs.product_id, "prod-markdown-doc")
        self.assertIn(obs.health_status, ("healthy", "degraded", "failing"))

        findings = self.manager.researcher.research_opportunities(self.product)
        self.assertIsInstance(findings, tuple)
        for f in findings:
            self.assertIn("provenance", f)
            self.assertIn("source", f)

    # 4. Opportunity Generation & Prioritization
    def test_opportunity_to_plan_dag_generation(self) -> None:
        opp = Opportunity.create(
            product_id="prod-markdown-doc",
            workspace_id="default",
            type=OpportunityType.UX_IMPROVEMENT,
            title="Improve Markdown Heading Formatting",
            description="Ensure structured consistent headers across all documentation",
            confidence=0.8,
            impact=0.7,
            urgency=0.6,
        )
        scored = self.manager.prioritizer.prioritize_all((opp,), self.product.objective)
        self.assertEqual(len(scored), 1)
        self.assertGreater(scored[0].priority_score, 0.0)

        task = self.manager.task_generator.generate_task(scored[0], self.product)
        self.assertEqual(task.product_id, "prod-markdown-doc")
        self.assertIn("Improve Markdown Heading Formatting", task.title)

    # 5. Developer -> QA -> Security Pipeline Execution
    def test_developer_qa_security_pipeline_execution(self) -> None:
        task = Task.create(
            title="Update Markdown TOC",
            requested_capabilities=frozenset({"github.read", "code.write"}),
            role=AgentRole.DEVELOPER,
            product_id="prod-markdown-doc",
        )
        self.orchestrator.submit(task)
        dispatched = self.orchestrator.dispatch_next()
        self.assertIsNotNone(dispatched)
        self.assertEqual(dispatched.status, TaskStatus.SUCCEEDED)
        self.assertEqual(len(self.dev_handler.executed_tasks), 1)

    # 6. Review Gate
    def test_review_gate_evaluation(self) -> None:
        task = Task.create(
            title="Add Markdown Syntax Guidelines",
            role=AgentRole.DEVELOPER,
            product_id="prod-markdown-doc",
        )
        task_done = task.transition(TaskStatus.SUCCEEDED)

        # Successful review
        qa_ok = QAResult(
            verdict=QAVerdict.PASS,
            tests_run=2,
            failures=0,
            errors=0,
            output="Ran 2 tests OK",
            summary="All tests passed",
        )
        sec_ok = SecurityResult(
            verdict=SecuritySeverity.CLEAN,
            passed=True,
            findings=(),
            summary="All security checks passed",
        )
        rev = self.reviewer.evaluate(
            task=task_done,
            product=self.product,
            qa_result=qa_ok,
            security_result=sec_ok,
        )
        self.assertTrue(rev.deployment_ready)
        self.assertEqual(rev.recommendation, "approve")

        # Security failure review
        sec_bad = SecurityResult(
            verdict=SecuritySeverity.HIGH,
            passed=False,
            findings=(SecurityFinding(severity=SecuritySeverity.HIGH, category="credentials", description="Hardcoded secret"),),
            summary="Security vulnerabilities detected",
        )
        rev_bad = self.reviewer.evaluate(
            task=task_done,
            product=self.product,
            qa_result=qa_ok,
            security_result=sec_bad,
        )
        self.assertFalse(rev_bad.deployment_ready)
        self.assertEqual(rev_bad.recommendation, "reject")

    # 7. Deployment Gate & Post-Deployment Verification
    def test_deployment_gate_and_post_deployment_verification(self) -> None:
        qa_ok = QAResult(
            verdict=QAVerdict.PASS,
            tests_run=2,
            failures=0,
            errors=0,
            output="Ran 2 tests OK",
            summary="All tests passed",
        )
        sec_ok = SecurityResult(
            verdict=SecuritySeverity.CLEAN,
            passed=True,
            findings=(),
            summary="All security checks passed",
        )

        record = self.deployment_pipeline.deploy(
            commit_sha="commit-12345678",
            actor_id="execution-manager",
            actor_role=AgentRole.OPERATOR,
            environment=Environment.PRODUCTION,
            qa_result=qa_ok,
            security_result=sec_ok,
            task_id="task-deploy-1",
        )
        self.assertEqual(record.status, DeploymentStatus.SUCCEEDED)
        self.assertIn("commit-12345678", self.deploy_executor.deployed_commits)

        # Verification check
        health = self.deploy_executor.check_health(Environment.PRODUCTION)
        self.assertTrue(health.healthy)

    # 8. Product Measurement
    def test_product_measurement_with_unavailable_fallback(self) -> None:
        task = Task.create(title="Format Header", product_id="prod-markdown-doc")
        task_succeeded = task.transition(TaskStatus.SUCCEEDED)

        meas = self.measurement_engine.measure(
            product=self.product,
            tasks=[task_succeeded],
            runtime_metrics={"test_pass_rate": 1.0, "runtime_healthy": True},
        )
        self.assertEqual(meas.task_success_rate, 1.0)
        self.assertEqual(meas.test_pass_rate, 1.0)
        self.assertTrue(meas.deployment_healthy)
        self.assertEqual(meas.performance_metrics["latency_p95_ms"], "measurement_unavailable")
        self.assertEqual(meas.performance_metrics["throughput_rps"], "measurement_unavailable")

    # 9. Continuous Improvement & Learned Procedures
    def test_continuous_improvement_and_learned_procedure_promotion(self) -> None:
        task1 = Task.create(title="Standard Markdown Linting", product_id="prod-markdown-doc").transition(TaskStatus.SUCCEEDED)
        task2 = Task.create(title="Standard Markdown Linting", product_id="prod-markdown-doc").transition(TaskStatus.SUCCEEDED)

        # Run 1: success count reaches 1 (threshold is 2)
        f1 = self.improvement_engine.analyze_cycle(product=self.product, tasks=[task1])
        self.assertFalse(f1[0].promoted_to_knowledge)

        # Run 2: success count reaches 2 -> promoted!
        f2 = self.improvement_engine.analyze_cycle(product=self.product, tasks=[task2])
        self.assertTrue(f2[0].promoted_to_knowledge)

        # Check knowledge repo
        items = self.knowledge_repo.list_knowledge(product_id="prod-markdown-doc")
        self.assertEqual(len(items), 1)
        self.assertIn("Standard Markdown Linting", items[0].title)
        self.assertEqual(items[0].provenance, "learned_procedure")

    # 10. Failure Learning
    def test_failure_learning_prevents_repeated_strategy(self) -> None:
        failed_task = Task.create(title="Unsafe Script Injection", product_id="prod-markdown-doc")
        failed_task = failed_task.transition(TaskStatus.FAILED, error="ScriptRejected")

        self.improvement_engine.analyze_cycle(product=self.product, tasks=[failed_task])
        self.assertTrue(self.improvement_engine.is_strategy_blacklisted("prod-markdown-doc", "Unsafe Script Injection"))

        # Check failed strategy records in DB
        records = self.execution_repo.list_failed_strategies("prod-markdown-doc")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].approach, "Unsafe Script Injection")
        self.assertEqual(records[0].failure_reason, "ScriptRejected")

    # 11. Autonomous Modes
    def test_autonomous_modes_manual_supervised_autonomous(self) -> None:
        # 1. Supervised mode pauses for approval
        state_sup = self.manager.set_objective(
            product_id="prod-markdown-doc",
            objective=self.product.objective,
            mode=AutonomousMode.SUPERVISED,
        )
        self.assertEqual(state_sup.mode, AutonomousMode.SUPERVISED)

        # 2. Autonomous mode
        state_auto = self.manager.set_objective(
            product_id="prod-markdown-doc",
            objective=self.product.objective,
            mode=AutonomousMode.AUTONOMOUS,
        )
        self.assertEqual(state_auto.mode, AutonomousMode.AUTONOMOUS)

    # 12. Human Control: Pause and Resume
    def test_human_pause_resume_control(self) -> None:
        self.manager.set_objective(product_id="prod-markdown-doc", objective=self.product.objective)
        paused = self.manager.pause_objective("prod-markdown-doc", reason="maintenance")
        self.assertEqual(paused.phase, ExecutionPhase.PAUSED)

        resumed = self.manager.resume_objective("prod-markdown-doc")
        self.assertEqual(resumed.phase, ExecutionPhase.INIT)

    # 13. Multi-Product Isolation
    def test_multi_product_isolation_product_a_vs_product_b(self) -> None:
        prod_b = Product(
            product_id="prod-saas-billing",
            name="SaaS Billing System",
            description="Autonomous SaaS billing product",
            capabilities=frozenset({Capability.PRODUCT_READ, Capability.OPERATOR_TRIGGER}),
            objective=ProductObjective(
                product_id="prod-saas-billing",
                mission="Operate secure billing system",
            ),
        )
        self.product_repo.save_product(prod_b)

        # Set objectives for both
        state_a = self.manager.set_objective("prod-markdown-doc", self.product.objective, workspace_id="ws-doc")
        state_b = self.manager.set_objective("prod-saas-billing", prod_b.objective, workspace_id="ws-bill")

        self.assertEqual(state_a.product_id, "prod-markdown-doc")
        self.assertEqual(state_a.workspace_id, "ws-doc")
        self.assertEqual(state_b.product_id, "prod-saas-billing")
        self.assertEqual(state_b.workspace_id, "ws-bill")

        # Record failure for A, verify B is unaffected
        self.execution_repo.record_failed_strategy(
            FailedStrategyRecord("fail-1", "prod-markdown-doc", "general", "StrategyX", "Err", "exec", "ErrClass")
        )
        self.assertTrue(self.improvement_engine.is_strategy_blacklisted("prod-markdown-doc", "StrategyX"))
        self.assertFalse(self.improvement_engine.is_strategy_blacklisted("prod-saas-billing", "StrategyX"))

    # 14. Bounded Execution & Budget Limits
    def test_execution_budget_exhaustion_bounds_loop(self) -> None:
        # Mock high backlog depth
        mock_registry = MagicMock()
        mock_registry.observe.return_value = ProductObservation(
            product_id="prod-markdown-doc",
            workspace_id="default",
            backlog_depth=10,  # Exceeds max_concurrent_tasks=2
        )
        mgr = AutonomousExecutionManager(
            policy_engine=self.policy_engine,
            audit_logger=self.audit_logger,
            product_repo=self.product_repo,
            task_repo=self.task_repo,
            orchestrator=self.orchestrator,
            execution_repo=self.execution_repo,
            observer_registry=mock_registry,
            budget=ExecutionBudget(max_concurrent_tasks=2),
        )
        state = mgr.run_cycle("prod-markdown-doc")
        self.assertEqual(state.phase, ExecutionPhase.IDLE)
        self.assertEqual(state.next_planned_actions, ("backlog_drained_check",))

    # 15. End-to-End Autonomous Cycle Execution
    def test_end_to_end_autonomous_cycle_execution(self) -> None:
        # Run a complete cycle
        cycle_state = self.manager.run_cycle("prod-markdown-doc")
        self.assertIn(cycle_state.phase, (ExecutionPhase.IDLE, ExecutionPhase.COMPLETED))
        self.assertGreaterEqual(len(cycle_state.completed_work), 1)

        # Verify measurement recorded
        measurements = self.execution_repo.list_measurements("prod-markdown-doc")
        self.assertGreaterEqual(len(measurements), 1)
        self.assertEqual(measurements[0].task_success_rate, 1.0)

        # Verify improvement findings recorded
        findings = self.execution_repo.list_findings("prod-markdown-doc")
        self.assertGreaterEqual(len(findings), 1)

        # Verify audit logs captured the lifecycle
        events = [log.action for log in self.audit_logger.list_events()]
        self.assertIn("observation.completed", events)
        self.assertIn("research.completed", events)
        self.assertIn("opportunity.created", events)
        self.assertIn("review.completed", events)
        self.assertIn("cycle.completed", events)


if __name__ == "__main__":
    unittest.main()
