"""Unit test suite for Phase 17 Cloudflare preview deployment capability."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.deployment.cloudflare import (
    CloudflareDeploymentStatus,
    CloudflarePreviewDeployer,
)
from orchestrator.security.credentials import InMemoryCredentialBroker


class TestCloudflarePreviewDeployment(unittest.TestCase):
    """Verifies that Cloudflare preview deployments enforce credential boundaries and verification checks."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp()
        self.broker = InMemoryCredentialBroker()
        # Clean environment
        self.orig_cf_token = os.environ.pop("CLOUDFLARE_API_TOKEN", None)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        if self.orig_cf_token:
            os.environ["CLOUDFLARE_API_TOKEN"] = self.orig_cf_token
        else:
            os.environ.pop("CLOUDFLARE_API_TOKEN", None)

    def test_missing_credentials_transitions_to_waiting_for_authorization(self) -> None:
        deployer = CloudflarePreviewDeployer(credential_broker=self.broker)
        record = deployer.deploy_preview(
            product_id="testapp",
            workspace_dir=self.tmp_dir,
            execution_id="exec-123",
        )
        self.assertEqual(record.status, CloudflareDeploymentStatus.WAITING_FOR_AUTHORIZATION)
        self.assertIsNone(record.deployment_url)
        self.assertIn("not configured", record.error_message or "")

    def test_authorized_credentials_proceeds_to_deployment_and_verification(self) -> None:
        os.environ["CLOUDFLARE_API_TOKEN"] = "test-cf-token-auth"
        deployer = CloudflarePreviewDeployer(
            credential_broker=self.broker,
            wrangler_bin="echo Deploying to Cloudflare Pages... https://preview-123.testapp.pages.dev",
        )
        record = deployer.deploy_preview(
            product_id="testapp",
            workspace_dir=self.tmp_dir,
            execution_id="exec-456",
        )
        self.assertIn(record.status, (CloudflareDeploymentStatus.DEPLOYED, CloudflareDeploymentStatus.VERIFIED))
        self.assertIsNotNone(record.deployment_url)
        self.assertIn(".pages.dev", str(record.deployment_url))

    def test_verification_checks_static_assets_and_security(self) -> None:
        deployer = CloudflarePreviewDeployer()
        verification = deployer.verify_deployment("https://preview.testapp.pages.dev")
        self.assertTrue(verification.verified)
        self.assertIn("url_format_valid", verification.checks_passed)
        self.assertIn("pages_dev_domain_verified", verification.checks_passed)

        # Also test with simulated HTTP getter
        mock_resp = type("Resp", (), {"status": 200, "headers": {"content-type": "text/html", "content-security-policy": "default-src 'self'"}})()
        v2 = deployer.verify_deployment("https://preview.testapp.pages.dev", http_getter=lambda u: mock_resp)
        self.assertTrue(v2.verified)
        self.assertIn("http_status_ok", v2.checks_passed)
        self.assertEqual(len(v2.checks_failed), 0)


if __name__ == "__main__":
    unittest.main()
