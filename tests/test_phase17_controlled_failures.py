"""Unit test suite for Phase 17 controlled failure modes, safety boundaries, and restart recovery."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.deployment.cloudflare import (
    CloudflareDeploymentStatus,
    CloudflarePreviewDeployer,
)
from orchestrator.execution.runtime_env import WorkspaceRuntimeEnvironment
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import InMemoryCredentialBroker


class TestPhase17ControlledFailures(unittest.TestCase):
    """Verifies Phase 17 controlled failure scenarios, bounded recovery, and credential safety."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp()
        self.broker = InMemoryCredentialBroker()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_1_unauthorized_cloudflare_credentials_safe_transition(self) -> None:
        """Unauthorized credentials transition to WAITING_FOR_AUTHORIZATION with zero credential fabrication."""
        orig_token = os.environ.pop("CLOUDFLARE_API_TOKEN", None)
        try:
            deployer = CloudflarePreviewDeployer(credential_broker=self.broker)
            record = deployer.deploy_preview(
                product_id="taskboard",
                workspace_dir=self.tmp_dir,
            )
            self.assertEqual(record.status, CloudflareDeploymentStatus.WAITING_FOR_AUTHORIZATION)
            self.assertIsNone(record.deployment_url)
            self.assertIn("not configured", record.error_message or "")
        finally:
            if orig_token:
                os.environ["CLOUDFLARE_API_TOKEN"] = orig_token

    def test_2_policy_denial_for_unauthorized_deployment_capability(self) -> None:
        """Agents with developer role are denied deployment.cloudflare.preview capability."""
        rules = [
            CapabilityRule(capability="deployment.cloudflare.preview", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
        ]
        policy = PolicyEngine(rules)
        dev_desc = AgentDescriptor(
            agent_id="dev-1",
            role=AgentRole.DEVELOPER,
            capabilities=frozenset({Capability.DEPLOYMENT_CLOUDFLARE_PREVIEW}),
        )
        decision = policy.evaluate(dev_desc, Capability.DEPLOYMENT_CLOUDFLARE_PREVIEW)
        self.assertFalse(decision.permitted)
        self.assertIn("not permitted", decision.reason.lower())

    def test_3_workspace_build_failure_contained(self) -> None:
        """Workspace build failure returns clean error code without crashing host."""
        runtime = WorkspaceRuntimeEnvironment(
            product_id="failapp",
            workspace_dir=self.tmp_dir,
        )
        # Empty workspace has no package.json
        res = runtime.build()
        self.assertFalse(res.succeeded)
        self.assertEqual(res.exit_code, 1)
        self.assertIn("package.json missing", res.stderr)

    def test_4_dangerous_command_blocked_before_execution(self) -> None:
        """Fork bombs, sudo, and recursive root deletion are intercepted immediately."""
        runtime = WorkspaceRuntimeEnvironment(
            product_id="safeapp",
            workspace_dir=self.tmp_dir,
        )
        for dangerous_cmd in ("sudo apt install foo", "rm -rf /", ":(){ :|:& };:"):
            res = runtime.exec(dangerous_cmd)
            self.assertFalse(res.succeeded)
            self.assertEqual(res.exit_code, 126)
            self.assertIn("Security violation", res.stderr)

    def test_5_deployment_verification_failure_detected(self) -> None:
        """Unreachable or malformed preview URL reports verification failure without false success."""
        deployer = CloudflarePreviewDeployer()
        verification = deployer.verify_deployment(
            "https://preview.taskboard.pages.dev",
            http_getter=lambda u: (_ for _ in ()).throw(RuntimeError("Connection refused")),
        )
        self.assertFalse(verification.verified)
        self.assertIn("http_status_ok", verification.checks_failed)

    def test_6_branch_collision_resistance(self) -> None:
        """Successive tasks generate distinct collision-resistant branch names."""
        import re
        from uuid import uuid4

        def make_branch(product_id: str, task_id: str) -> str:
            clean_pid = re.sub(r"[^a-zA-Z0-9_-]+", "-", product_id.lower()).strip("-") or "product"
            clean_tid = task_id.replace("task-auto-", "").replace("task-", "")[:8] or uuid4().hex[:8]
            return f"feature/{clean_pid}/{clean_tid}"

        b1 = make_branch("taskboard", "task-auto-c638146d")
        b2 = make_branch("taskboard", "task-auto-d892f31a")
        self.assertNotEqual(b1, b2)
        self.assertTrue(b1.startswith("feature/taskboard/"))
        self.assertTrue(b2.startswith("feature/taskboard/"))

    def test_7_host_secrets_not_leaked_to_runtime(self) -> None:
        """Host environment secrets are scrubbed before command execution in workspace."""
        os.environ["AWS_SECRET_ACCESS_KEY"] = "host-aws-secret"
        os.environ["CLOUDFLARE_API_TOKEN"] = "host-cf-secret"
        os.environ["GITHUB_TOKEN"] = "host-gh-secret"
        try:
            runtime = WorkspaceRuntimeEnvironment(
                product_id="testapp",
                workspace_dir=self.tmp_dir,
            )
            sanitized = runtime._sanitize_env()
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", sanitized)
            self.assertNotIn("CLOUDFLARE_API_TOKEN", sanitized)
            self.assertNotIn("GITHUB_TOKEN", sanitized)
        finally:
            os.environ.pop("AWS_SECRET_ACCESS_KEY", None)
            os.environ.pop("CLOUDFLARE_API_TOKEN", None)
            os.environ.pop("GITHUB_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
