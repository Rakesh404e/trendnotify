"""Deterministic tests for Phase 8: CI configuration, controlled PRs, deployment authorization, and rollback."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import (
    ImplementationResult,
    QAResult,
    QAVerdict,
    SecurityFinding,
    SecurityResult,
    SecuritySeverity,
)
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import ApprovalRequest, ApprovalStatus, CapabilityRule, InMemoryApprovalStore, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.delivery import (
    ControlledDeliveryPipeline,
    DeploymentConfig,
    DeploymentRecord,
    DeploymentStatus,
    Environment,
    GitCreatePRTool,
    HealthCheckResult,
    LocalGitDeploymentExecutor,
    MockPRProvider,
    SafeDeploymentPipeline,
)
from orchestrator.events.event_bus import InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore
from orchestrator.persistence.sqlite import (
    SQLiteDatabase,
    SQLiteDeploymentRepository,
    SQLiteTaskRepository,
)
from orchestrator.planning.review import EngineeringReviewWorkflow
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.tools.git_tools import GitCommitTool, GitCreateBranchTool, GitReadTool, RunTestsTool, register_git_tools


class DeliveryAndDeploymentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="test_delivery_")
        self.repo_dir = Path(self.temp_dir) / "repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)

        subprocess.run(["git", "init", "-b", "main"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Delivery Tester"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "tester@trendnotify.internal"], cwd=self.repo_dir, check=True)

        readme = self.repo_dir / "README.md"
        readme.write_text("# Test Delivery Repo\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=self.repo_dir, check=True, capture_output=True)

        res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo_dir, capture_output=True, text=True, check=True)
        self.initial_commit_sha = res.stdout.strip()

        self.db = SQLiteDatabase(":memory:")
        self.deployment_repo = SQLiteDeploymentRepository(self.db)
        self.task_repo = SQLiteTaskRepository(self.db)

        self.rules = [
            CapabilityRule(Capability.GITHUB_READ, frozenset({"orchestrator", "developer", "qa", "security"})),
            CapabilityRule(Capability.GITHUB_CREATE_BRANCH, frozenset({"orchestrator", "developer"})),
            CapabilityRule(Capability.GITHUB_COMMIT, frozenset({"orchestrator", "developer"})),
            CapabilityRule(Capability.GITHUB_CREATE_PR, frozenset({"orchestrator", "developer"})),
            CapabilityRule(Capability.GITHUB_MERGE_PR, frozenset({"orchestrator"}), approval_required=True, denied_roles=frozenset({"developer"})),
            CapabilityRule(
                Capability.DEPLOYMENT_EXECUTE,
                frozenset({"orchestrator", "devops"}),
                approval_required=True,
                denied_roles=frozenset({"developer", "qa", "security", "research", "social"}),
                constraints={"environment": frozenset({"development", "staging", "production"})},
            ),
            CapabilityRule(
                Capability.DEPLOYMENT_ROLLBACK,
                frozenset({"orchestrator", "devops"}),
                approval_required=False,
                denied_roles=frozenset({"developer", "social", "research"}),
            ),
            CapabilityRule(Capability.LLM_ROUTE, frozenset({"orchestrator", "developer", "qa", "security"})),
        ]
        self.policy = PolicyEngine(self.rules)
        self.audit = InMemoryAuditLogger()
        self.approval_store = InMemoryApprovalStore()
        self.events = InMemoryEventBus()
        self.memory = InMemoryMemoryStore()
        self.queue = InMemoryTaskQueue()

        self.orch = Orchestrator(
            policy=self.policy,
            audit=self.audit,
            events=self.events,
            memory=self.memory,
            queue=self.queue,
            task_repo=self.task_repo,
        )
        register_git_tools(self.orch.tools, self.repo_dir)

        self.pr_provider = MockPRProvider()
        self.pr_tool = GitCreatePRTool(self.pr_provider)
        self.executor = LocalGitDeploymentExecutor(self.repo_dir)

        self.safe_pipeline = SafeDeploymentPipeline(
            executor=self.executor,
            policy_engine=self.policy,
            audit_logger=self.audit,
            deployment_repo=self.deployment_repo,
            approval_store=self.approval_store,
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.db.close()

    # 1. CI configuration validation
    def test_ci_workflow_yaml_valid(self) -> None:
        ci_path = Path("/home/ssm-user/trendnotify/.github/workflows/ci.yml")
        if not ci_path.exists():
            ci_path = self.repo_dir.parent / ".github" / "workflows" / "ci.yml"
        if not ci_path.exists():
            ci_path = Path(".github/workflows/ci.yml")

        self.assertTrue(ci_path.exists())
        content = ci_path.read_text(encoding="utf-8")

        self.assertIn("name: CI Quality and Test Suite", content)
        self.assertIn("pull_request:", content)
        self.assertIn("branches: [ main ]", content)
        self.assertIn("unittest discover", content)
        self.assertIn("py_compile", content)

    # 2. Deployment Policy: Developer role is rejected
    def test_deployment_policy_denies_developer_agent(self) -> None:
        agent = AgentDescriptor(
            agent_id="dev-1",
            role=AgentRole.DEVELOPER,
            capabilities=frozenset({Capability.DEPLOYMENT_EXECUTE}),
        )
        dec = self.policy.evaluate(
            agent=agent,
            capability=Capability.DEPLOYMENT_EXECUTE,
            scope={"environment": "production"},
        )
        self.assertFalse(dec.permitted)
        self.assertIn("denied", dec.reason.lower())

        with self.assertRaises(PermissionError):
            self.safe_pipeline.deploy(
                commit_sha=self.initial_commit_sha,
                actor_id="dev-1",
                actor_role=AgentRole.DEVELOPER,
                environment=Environment.PRODUCTION,
            )

    # 3. Deployment Policy: Production requires approval
    def test_deployment_policy_requires_approval_for_production(self) -> None:
        agent = AgentDescriptor(
            agent_id="orch-1",
            role=AgentRole.ORCHESTRATOR,
            capabilities=frozenset({Capability.DEPLOYMENT_EXECUTE}),
        )
        dec = self.policy.evaluate(
            agent=agent,
            capability=Capability.DEPLOYMENT_EXECUTE,
            scope={"environment": "production"},
        )
        self.assertTrue(dec.permitted)
        self.assertTrue(dec.approval_required)

        with self.assertRaises(PermissionError) as ctx:
            self.safe_pipeline.deploy(
                commit_sha=self.initial_commit_sha,
                actor_id="orch-1",
                actor_role="orchestrator",
                environment=Environment.PRODUCTION,
                approval_id=None,
            )
        self.assertIn("requires explicit approval", str(ctx.exception))

    # 4. Deployment Policy: Approved orchestrator can deploy
    def test_deployment_policy_permits_approved_orchestrator(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE, reason="Deploy v1")
        self.approval_store.approve(req.approval_id, "security-lead", reason="Verified")

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=5, failures=0, errors=0, output="OK", summary="All passed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        rec = self.safe_pipeline.deploy(
            commit_sha=self.initial_commit_sha,
            actor_id="orch-1",
            actor_role="orchestrator",
            environment=Environment.PRODUCTION,
            approval_id=req.approval_id,
            qa_result=qa,
            security_result=sec,
        )
        self.assertEqual(rec.status, DeploymentStatus.SUCCEEDED)

    # 5. Pre-check: Fails if QA failed
    def test_deployment_prechecks_fail_if_tests_unpassed(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        qa = QAResult(verdict=QAVerdict.FAIL, tests_run=5, failures=1, errors=0, output="FAIL", summary="1 failed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        with self.assertRaises(ValueError) as ctx:
            self.safe_pipeline.deploy(
                commit_sha=self.initial_commit_sha,
                actor_id="orch-1",
                actor_role="orchestrator",
                environment=Environment.PRODUCTION,
                approval_id=req.approval_id,
                qa_result=qa,
                security_result=sec,
            )
        self.assertIn("QA tests did not pass", str(ctx.exception))

    # 6. Pre-check: Fails if Security failed
    def test_deployment_prechecks_fail_if_security_unpassed(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=5, failures=0, errors=0, output="OK", summary="All passed")
        sec = SecurityResult(
            verdict=SecuritySeverity.CRITICAL,
            passed=False,
            findings=(SecurityFinding(SecuritySeverity.CRITICAL, "secret", "leaked", "f.py"),),
            summary="Failed",
        )

        with self.assertRaises(ValueError) as ctx:
            self.safe_pipeline.deploy(
                commit_sha=self.initial_commit_sha,
                actor_id="orch-1",
                actor_role="orchestrator",
                environment=Environment.PRODUCTION,
                approval_id=req.approval_id,
                qa_result=qa,
                security_result=sec,
            )
        self.assertIn("Security review failed", str(ctx.exception))

    # 7. Successful deployment records state and audit events
    def test_successful_deployment_records_state_and_audit(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=1, failures=0, errors=0, output="OK", summary="Passed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        rec = self.safe_pipeline.deploy(
            commit_sha=self.initial_commit_sha,
            actor_id="orch-1",
            actor_role="orchestrator",
            environment=Environment.STAGING,
            approval_id=req.approval_id,
            qa_result=qa,
            security_result=sec,
            metadata={"release": "v1.0.0"},
        )

        self.assertEqual(rec.status, DeploymentStatus.SUCCEEDED)
        saved = self.deployment_repo.get_deployment(rec.deployment_id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved.status, DeploymentStatus.SUCCEEDED)
        self.assertEqual(saved.environment, Environment.STAGING)

        actions = [e.action for e in self.audit.events]
        self.assertIn("deployment.requested", actions)
        self.assertIn("deployment.approved", actions)
        self.assertIn("deployment.started", actions)
        self.assertIn("deployment.succeeded", actions)

    # 8. Post-deployment health check failure triggers automatic rollback
    def test_health_check_failure_triggers_automatic_rollback(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        prev_sha = self.initial_commit_sha

        new_file = self.repo_dir / "service.py"
        new_file.write_text("print('service running')\n", encoding="utf-8")
        subprocess.run(["git", "add", "service.py"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "add service"], cwd=self.repo_dir, check=True, capture_output=True)
        new_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo_dir, capture_output=True, text=True, check=True).stdout.strip()

        health_calls = []

        def mock_health(env: Environment) -> HealthCheckResult:
            health_calls.append(env)
            if len(health_calls) == 1:
                return HealthCheckResult(healthy=False, endpoint="/health", status_code=500, message="Service unavailable")
            return HealthCheckResult(healthy=True, endpoint="/health", status_code=200, message="Healthy post-rollback")

        failing_executor = LocalGitDeploymentExecutor(self.repo_dir, health_checker=mock_health)
        pipeline = SafeDeploymentPipeline(
            executor=failing_executor,
            policy_engine=self.policy,
            audit_logger=self.audit,
            deployment_repo=self.deployment_repo,
            approval_store=self.approval_store,
        )

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=1, failures=0, errors=0, output="OK", summary="Passed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        rec = pipeline.deploy(
            commit_sha=new_sha,
            actor_id="orch-1",
            actor_role="orchestrator",
            environment=Environment.PRODUCTION,
            approval_id=req.approval_id,
            qa_result=qa,
            security_result=sec,
            previous_commit_sha=prev_sha,
        )

        self.assertEqual(rec.status, DeploymentStatus.ROLLED_BACK)
        self.assertEqual(rec.previous_commit_sha, prev_sha)

        actions = [e.action for e in self.audit.events]
        self.assertIn("deployment.failed", actions)
        self.assertIn("deployment.rollback", actions)

    # 9. Bounded rollback: does not enter infinite loop
    def test_deployment_rollback_bounded_and_does_not_loop(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        mock_health = lambda env: HealthCheckResult(healthy=False, endpoint="/health", status_code=503, message="Permanently down")
        failing_executor = LocalGitDeploymentExecutor(self.repo_dir, health_checker=mock_health)
        pipeline = SafeDeploymentPipeline(
            executor=failing_executor,
            policy_engine=self.policy,
            audit_logger=self.audit,
            deployment_repo=self.deployment_repo,
            approval_store=self.approval_store,
        )

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=1, failures=0, errors=0, output="OK", summary="Passed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        rec = pipeline.deploy(
            commit_sha=self.initial_commit_sha,
            actor_id="orch-1",
            actor_role="orchestrator",
            environment=Environment.PRODUCTION,
            approval_id=req.approval_id,
            qa_result=qa,
            security_result=sec,
            previous_commit_sha=self.initial_commit_sha,
        )
        self.assertEqual(rec.status, DeploymentStatus.ROLLED_BACK)
        rollback_events = [e for e in self.audit.events if e.action == "deployment.rollback"]
        self.assertEqual(len(rollback_events), 1)

    # 10. SQLite Deployment Repository persistence & querying
    def test_sqlite_deployment_repository_persistence(self) -> None:
        rec1 = DeploymentRecord(
            deployment_id="d-101",
            commit_sha="abc1234",
            environment=Environment.DEVELOPMENT,
            status=DeploymentStatus.SUCCEEDED,
        )
        rec2 = DeploymentRecord(
            deployment_id="d-102",
            commit_sha="def5678",
            environment=Environment.PRODUCTION,
            status=DeploymentStatus.ROLLED_BACK,
            previous_commit_sha="abc1234",
            error="Health check timeout",
        )
        self.deployment_repo.save_deployment(rec1)
        self.deployment_repo.save_deployment(rec2)

        loaded1 = self.deployment_repo.get_deployment("d-101")
        self.assertIsNotNone(loaded1)
        self.assertEqual(loaded1.commit_sha, "abc1234")
        self.assertEqual(loaded1.status, DeploymentStatus.SUCCEEDED)

        prod_list = self.deployment_repo.list_deployments(environment="production")
        self.assertEqual(len(prod_list), 1)
        self.assertEqual(prod_list[0].deployment_id, "d-102")

        latest_dev = self.deployment_repo.get_latest_deployment("development")
        self.assertIsNotNone(latest_dev)
        self.assertEqual(latest_dev.deployment_id, "d-101")

    # 11. Secret redaction in deployment audit events
    def test_deployment_audit_events_contain_no_secrets(self) -> None:
        req = self.approval_store.create("orch-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "lead")

        qa = QAResult(verdict=QAVerdict.PASS, tests_run=1, failures=0, errors=0, output="OK", summary="Passed")
        sec = SecurityResult(verdict=SecuritySeverity.CLEAN, passed=True, findings=(), summary="Clean")

        self.safe_pipeline.deploy(
            commit_sha=self.initial_commit_sha,
            actor_id="orch-1",
            actor_role="orchestrator",
            environment=Environment.STAGING,
            approval_id=req.approval_id,
            qa_result=qa,
            security_result=sec,
            metadata={"api_key": "secret-12345", "auth_token": "token-xyz"},
        )

        for ev in self.audit.events:
            meta_str = str(dict(ev.metadata))
            self.assertNotIn("secret-12345", meta_str)
            self.assertNotIn("token-xyz", meta_str)

    # 12. Controlled PR creation tool: allows valid branch, rejects main
    def test_controlled_pr_creation_tool(self) -> None:
        res = self.pr_tool({
            "branch_name": "feat/my-feature",
            "target_branch": "main",
            "title": "Add feature",
            "body": "Detailed summary",
            "author_role": "developer",
        })
        self.assertTrue(res["success"])
        self.assertEqual(res["target_branch"], "main")
        self.assertEqual(res["status"], "open")

        with self.assertRaises(PermissionError):
            self.pr_tool({
                "branch_name": "main",
                "target_branch": "main",
                "title": "PR from main",
            })

    # 13. Developer agent cannot merge PRs
    def test_pr_cannot_be_merged_by_developer(self) -> None:
        agent = AgentDescriptor("dev-1", AgentRole.DEVELOPER, frozenset({Capability.GITHUB_MERGE_PR}))
        dec = self.policy.evaluate(
            agent=agent,
            capability=Capability.GITHUB_MERGE_PR,
        )
        self.assertFalse(dec.permitted)
        self.assertIn("denied", dec.reason.lower())

    # 14. Full End-to-End Delivery Loop
    def test_full_end_to_end_delivery_loop(self) -> None:
        from orchestrator.agents.developer import create_developer_agent
        from orchestrator.agents.qa import create_qa_agent
        from orchestrator.agents.security import create_security_agent

        dev_desc, dev_agent = create_developer_agent(self.orch, self.repo_dir, agent_id="dev-e2e")
        qa_desc, qa_agent = create_qa_agent(self.orch, agent_id="qa-e2e")
        sec_desc, sec_agent = create_security_agent(self.orch, agent_id="sec-e2e")

        self.orch.register_agent(dev_desc, dev_agent)
        self.orch.register_agent(qa_desc, qa_agent)
        self.orch.register_agent(sec_desc, sec_agent)

        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_ops.py").write_text(
            "import unittest\nfrom operations import multiply\nclass OpsTest(unittest.TestCase):\n    def test_mul(self):\n        self.assertEqual(multiply(2, 3), 6)\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "tests/test_ops.py"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "Add test for ops"], cwd=self.repo_dir, check=True, capture_output=True)
        res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo_dir, capture_output=True, text=True, check=True)
        known_good_commit = res.stdout.strip()

        review_workflow = EngineeringReviewWorkflow(self.orch, max_remediation_rounds=2)

        req = self.approval_store.create("orchestrator-1", Capability.DEPLOYMENT_EXECUTE)
        self.approval_store.approve(req.approval_id, "sec-lead", reason="E2E approval")

        pipeline = ControlledDeliveryPipeline(
            orchestrator=self.orch,
            review_workflow=review_workflow,
            pr_tool=self.pr_tool,
            deployment_pipeline=self.safe_pipeline,
            ci_runner=lambda sha: True,
        )

        delivery_res = pipeline.execute_delivery(
            feature_title="math_operations",
            branch_name="feat/math-e2e",
            commit_message="feat: add safe math function",
            file_modifications={
                "operations.py": "def multiply(a, b):\n    return a * b\n"
            },
            test_target="tests/test_ops.py",
            actor_id="orchestrator-1",
            actor_role="orchestrator",
            environment=Environment.PRODUCTION,
            approval_id=req.approval_id,
            previous_commit_sha=known_good_commit,
        )

        self.assertTrue(delivery_res.success)
        self.assertEqual(delivery_res.stage, "completed")
        self.assertIsNotNone(delivery_res.pr_details)
        self.assertTrue(delivery_res.ci_passed)
        self.assertIsNotNone(delivery_res.deployment_record)
        self.assertEqual(delivery_res.deployment_record.status, DeploymentStatus.SUCCEEDED)


if __name__ == "__main__":
    unittest.main()
