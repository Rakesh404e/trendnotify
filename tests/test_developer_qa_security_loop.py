"""Comprehensive deterministic tests for Phase 7: Developer, QA, Security loop, Review, Concurrency, and Worker."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from uuid import uuid4

from orchestrator.agents.developer import DeveloperAgent, create_developer_agent
from orchestrator.agents.qa import QAAgent, create_qa_agent
from orchestrator.agents.security import SecurityAgent, create_security_agent
from orchestrator.core.agent import AgentRole
from orchestrator.core.engineering import (
    EngineeringReview,
    ImplementationResult,
    QAResult,
    QAVerdict,
    RemediationRequest,
    SecurityFinding,
    SecurityResult,
    SecuritySeverity,
)
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.events.event_bus import InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore
from orchestrator.persistence.sqlite import SQLiteDatabase, SQLiteTaskRepository
from orchestrator.planning.models import Objective, Plan, PlanStatus
from orchestrator.planning.review import EngineeringReviewWorkflow
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.tools.git_tools import (
    GitCommitTool,
    GitCreateBranchTool,
    GitReadTool,
    RunTestsTool,
    register_git_tools,
)
from orchestrator.worker.daemon import WorkerDaemon


class DeveloperQASecurityLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.repo_dir = Path(self.temp_dir) / "test_repo"
        self.repo_dir.mkdir(parents=True)

        subprocess.run(["git", "init", "-b", "main"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test Agent"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "agent@trendnotify.ai"], cwd=self.repo_dir, check=True)

        readme = self.repo_dir / "README.md"
        readme.write_text("# Test Repo\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=self.repo_dir, check=True, capture_output=True)

        self.db = SQLiteDatabase(":memory:")
        self.task_repo = SQLiteTaskRepository(self.db)
        self.rules = [
            CapabilityRule(Capability.GITHUB_READ, frozenset({"orchestrator", "developer", "qa", "security"})),
            CapabilityRule(Capability.GITHUB_CREATE_BRANCH, frozenset({"orchestrator", "developer"})),
            CapabilityRule(Capability.GITHUB_COMMIT, frozenset({"orchestrator", "developer"})),
            CapabilityRule(Capability.LLM_ROUTE, frozenset({"orchestrator", "developer", "qa", "security"})),
        ]
        self.policy = PolicyEngine(self.rules)
        self.audit = InMemoryAuditLogger()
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

        dev_desc, self.dev_agent = create_developer_agent(self.orch, self.repo_dir, agent_id="dev-test")
        qa_desc, self.qa_agent = create_qa_agent(self.orch, agent_id="qa-test")
        sec_desc, self.sec_agent = create_security_agent(self.orch, agent_id="sec-test")

        self.orch.register_agent(dev_desc, self.dev_agent)
        self.orch.register_agent(qa_desc, self.qa_agent)
        self.orch.register_agent(sec_desc, self.sec_agent)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.db.close()

    # 1. Developer task execution and branch creation
    def test_developer_creates_feature_branch_and_modifies_code(self) -> None:
        task = Task.create(
            "Add math utility",
            role=AgentRole.DEVELOPER,
            requested_capabilities=frozenset({
                Capability.GITHUB_READ,
                Capability.GITHUB_CREATE_BRANCH,
                Capability.GITHUB_COMMIT,
            }),
            payload={
                "branch_name": "feat/math-helper",
                "commit_message": "feat: add calculate_sum",
                "file_modifications": {
                    "utils/math_helper.py": "def calculate_sum(a, b):\n    return a + b\n"
                },
            },
        )
        self.orch.submit(task)
        dispatched = self.orch.dispatch_next()

        self.assertIsNotNone(dispatched)
        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.SUCCEEDED)

        branch_tool = GitReadTool(self.repo_dir)
        status_res = branch_tool({"action": "status"})
        self.assertEqual(status_res["branch"], "feat/math-helper")

        target_file = self.repo_dir / "utils" / "math_helper.py"
        self.assertTrue(target_file.exists())
        self.assertIn("calculate_sum", target_file.read_text(encoding="utf-8"))

    # 2. Git safety: Cannot commit directly to main
    def test_git_safety_forbids_commit_to_main(self) -> None:
        commit_tool = GitCommitTool(self.repo_dir)
        test_file = self.repo_dir / "README.md"
        test_file.write_text("modified", encoding="utf-8")

        with self.assertRaises(PermissionError) as ctx:
            commit_tool({"files": ["README.md"], "message": "Illegal commit to main"})
        self.assertIn("Main branch protection", str(ctx.exception))

    # 3. Git safety: Branch must use allowed prefix
    def test_git_safety_forbids_invalid_branch_name(self) -> None:
        branch_tool = GitCreateBranchTool(self.repo_dir)
        with self.assertRaises(PermissionError):
            branch_tool({"branch_name": "main"})

        with self.assertRaises(PermissionError):
            branch_tool({"branch_name": "arbitrary_branch"})

        res = branch_tool({"branch_name": "agent/test-task-1"})
        self.assertEqual(res["status"], "succeeded")

    # 4. Git safety: Forbid staging sensitive credential files
    def test_git_safety_forbids_sensitive_files(self) -> None:
        GitCreateBranchTool(self.repo_dir)({"branch_name": "feat/safe-branch"})

        env_file = self.repo_dir / ".env"
        env_file.write_text("SECRET=123", encoding="utf-8")

        commit_tool = GitCommitTool(self.repo_dir)
        with self.assertRaises(PermissionError) as ctx:
            commit_tool({"files": [".env"], "message": "Add secret"})
        self.assertIn("committing credential/sensitive file", str(ctx.exception))

    # 5. Developer boundary violation: cannot write outside repo root
    def test_developer_boundary_violation_blocked(self) -> None:
        task = Task.create(
            "Path traversal attempt",
            role=AgentRole.DEVELOPER,
            requested_capabilities=frozenset({
                Capability.GITHUB_READ,
                Capability.GITHUB_CREATE_BRANCH,
                Capability.GITHUB_COMMIT,
            }),
            payload={
                "branch_name": "feat/traversal",
                "file_modifications": {
                    "../outside.txt": "malicious content"
                },
            },
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.FAILED)
        self.assertIn("file_safety_violation", res_task.error)

    # 6. QA Agent: PASS on working tests
    def test_qa_agent_passes_clean_tests(self) -> None:
        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_file = tests_dir / "test_sample.py"
        test_file.write_text(
            "import unittest\nclass SampleTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )

        task = Task.create(
            "Run sample QA test",
            role=AgentRole.QA,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"test_target": "tests/test_sample.py"},
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.SUCCEEDED)

    # 7. QA Agent: FAIL on failing tests
    def test_qa_agent_fails_on_broken_test(self) -> None:
        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_file = tests_dir / "test_broken.py"
        test_file.write_text(
            "import unittest\nclass BrokenTest(unittest.TestCase):\n    def test_fail(self):\n        self.assertEqual(1, 2)\n",
            encoding="utf-8",
        )

        task = Task.create(
            "Run broken QA test",
            role=AgentRole.QA,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"test_target": "tests/test_broken.py"},
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.FAILED)
        self.assertIn("qa_failed", res_task.error)

    # 8. Security Agent: CLEAN on benign code
    def test_security_agent_clean_on_benign_code(self) -> None:
        helper = self.repo_dir / "helper.py"
        helper.write_text("def add(x, y):\n    return x + y\n", encoding="utf-8")

        task = Task.create(
            "Scan safe code",
            role=AgentRole.SECURITY,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"files": ["helper.py"]},
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.SUCCEEDED)

    # 9. Security Agent: FAIL on secret leak
    def test_security_agent_detects_openrouter_secret_leak(self) -> None:
        leaked = self.repo_dir / "leaked.py"
        leaked.write_text("API_KEY = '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'\n", encoding="utf-8")

        task = Task.create(
            "Scan leaked code",
            role=AgentRole.SECURITY,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"files": ["leaked.py"]},
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.FAILED)
        self.assertIn("CRITICAL", res_task.error)

    # 10. Security Agent: FAIL on dangerous shell injection
    def test_security_agent_detects_dangerous_shell(self) -> None:
        risky = self.repo_dir / "risky.py"
        risky.write_text("import subprocess\nsubprocess.run(user_cmd, shell=True)\n", encoding="utf-8")

        task = Task.create(
            "Scan risky code",
            role=AgentRole.SECURITY,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"files": ["risky.py"]},
        )
        self.orch.submit(task)
        self.orch.dispatch_next()

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.FAILED)
        self.assertIn("HIGH", res_task.error)

    # 11. Security Agent disclaimer
    def test_security_agent_disclaimer_present(self) -> None:
        sec = SecurityResult(
            verdict=SecuritySeverity.CLEAN,
            passed=True,
            findings=(),
            summary="Clean",
        )
        self.assertIn("not claim or guarantee", sec.disclaimer.lower())

    # 12. SQLite Task Locking: duplicate execution prevention
    def test_sqlite_task_locking_prevents_duplicate_workers(self) -> None:
        task = Task.create("Locked task", role=AgentRole.DEVELOPER)
        self.task_repo.save_task(task)

        acquired1 = self.task_repo.acquire_task_lock(task.task_id, "worker-1", timeout_seconds=60)
        self.assertTrue(acquired1)

        acquired2 = self.task_repo.acquire_task_lock(task.task_id, "worker-2", timeout_seconds=60)
        self.assertFalse(acquired2)

        released = self.task_repo.release_task_lock(task.task_id, "worker-1")
        self.assertTrue(released)

        acquired3 = self.task_repo.acquire_task_lock(task.task_id, "worker-2", timeout_seconds=60)
        self.assertTrue(acquired3)

    # 13. WorkerDaemon: processing tasks and graceful shutdown
    def test_worker_daemon_processes_task(self) -> None:
        daemon = WorkerDaemon(self.orch, worker_id="daemon-1")
        daemon.start()

        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_sample.py").write_text(
            "import unittest\nclass Ok(unittest.TestCase):\n    def test_ok(self):\n        pass\n",
            encoding="utf-8",
        )

        task = Task.create(
            "Worker task",
            role=AgentRole.QA,
            requested_capabilities=frozenset({Capability.GITHUB_READ}),
            payload={"test_target": "tests/test_sample.py"},
        )
        self.orch.submit(task)

        dispatched = daemon.step()
        self.assertIsNotNone(dispatched)
        self.assertEqual(dispatched.task_id, task.task_id)

        res_task = self.orch.get_task(task.task_id)
        self.assertEqual(res_task.status, TaskStatus.SUCCEEDED)

        daemon.stop()
        self.assertFalse(daemon._running)

    # 14. Bounded Remediation: Success loop
    def test_bounded_remediation_workflow_success(self) -> None:
        workflow = EngineeringReviewWorkflow(self.orch, max_remediation_rounds=2)

        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_math.py").write_text(
            "import unittest\nfrom utils.calc import add\nclass MathTest(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )

        review = workflow.execute_engineering_loop(
            task_id="loop-test-1",
            title="Calculator Add",
            file_modifications={
                "utils/calc.py": "def add(a, b):\n    return a + b\n"
            },
            branch_name="feat/calc-add",
            test_target="tests/test_math.py",
        )

        self.assertTrue(review.approved)
        self.assertEqual(review.status, "approved")
        self.assertEqual(review.branch_name, "feat/calc-add")

    # 15. Bounded Remediation: Maximum rounds exceeded leads to terminal failure
    def test_bounded_remediation_max_rounds_exceeded(self) -> None:
        workflow = EngineeringReviewWorkflow(self.orch, max_remediation_rounds=1)

        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_fail.py").write_text(
            "import unittest\nclass AlwaysFail(unittest.TestCase):\n    def test_bad(self):\n        self.fail('intentional failure')\n",
            encoding="utf-8",
        )

        review = workflow.execute_engineering_loop(
            task_id="loop-fail-1",
            title="Always Failing Feature",
            file_modifications={"utils/dummy.py": "x = 1\n"},
            branch_name="feat/fail-test",
            test_target="tests/test_fail.py",
        )

        self.assertFalse(review.approved)
        self.assertEqual(review.status, "terminal_failure")
        self.assertIn("Maximum remediation rounds", review.summary)

    # 16. End-to-end integration test: Safe change to TrendNotify
    def test_end_to_end_safe_change_loop(self) -> None:
        workflow = EngineeringReviewWorkflow(self.orch, max_remediation_rounds=2)

        safe_modifications = {
            "orchestrator/core/health_check.py": (
                "def get_system_health():\n"
                "    return {'status': 'healthy', 'version': '1.0.0'}\n"
            ),
            "tests/test_health_check.py": (
                "import unittest\n"
                "from orchestrator.core.health_check import get_system_health\n"
                "class HealthTest(unittest.TestCase):\n"
                "    def test_health(self):\n"
                "        self.assertEqual(get_system_health()['status'], 'healthy')\n"
            ),
        }

        review = workflow.execute_engineering_loop(
            task_id="e2e-safe-change",
            title="Implement Safe Health Check Helper",
            file_modifications=safe_modifications,
            branch_name="feat/safe-health-check",
            test_target="tests/test_health_check.py",
        )

        self.assertTrue(review.approved)
        self.assertEqual(review.status, "approved")
        self.assertEqual(review.branch_name, "feat/safe-health-check")
        self.assertIn("All QA and Security checks passed cleanly", review.summary)


if __name__ == "__main__":
    unittest.main()
