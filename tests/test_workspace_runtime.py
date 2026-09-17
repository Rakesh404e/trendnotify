"""Unit test suite for Phase 17 WorkspaceRuntimeEnvironment and security sandboxing."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.execution.runtime_env import WorkspaceRuntimeEnvironment


class TestWorkspaceRuntimeEnvironment(unittest.TestCase):
    """Verifies that WorkspaceRuntimeEnvironment enforces bounded execution and security controls."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp()
        self.runtime = WorkspaceRuntimeEnvironment(
            product_id="testapp",
            workspace_dir=self.tmp_dir,
            default_timeout_sec=5.0,
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_environment_sanitization_removes_secrets(self) -> None:
        os.environ["AWS_SECRET_ACCESS_KEY"] = "super-secret"
        os.environ["CLOUDFLARE_API_TOKEN"] = "cf-token-123"
        os.environ["GITHUB_TOKEN"] = "gh-secret"

        env = self.runtime._sanitize_env()
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)
        self.assertNotIn("CLOUDFLARE_API_TOKEN", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env.get("CI"), "true")

    def test_dangerous_commands_are_blocked(self) -> None:
        res = self.runtime.exec("sudo rm -rf /")
        self.assertFalse(res.succeeded)
        self.assertEqual(res.exit_code, 126)
        self.assertIn("Security violation", res.stderr)

        res2 = self.runtime.exec(":(){ :|:& };:")
        self.assertFalse(res2.succeeded)
        self.assertEqual(res2.exit_code, 126)

    def test_safe_command_execution(self) -> None:
        import sys
        res = self.runtime.exec([sys.executable, "-c", "print('hello runtime')"])
        self.assertTrue(res.succeeded)
        self.assertIn("hello runtime", res.stdout)
        self.assertGreaterEqual(res.duration_ms, 0.0)

    def test_runtime_health(self) -> None:
        health = self.runtime.health()
        self.assertTrue(health["exists"])
        self.assertEqual(health["product_id"], "testapp")


if __name__ == "__main__":
    unittest.main()
