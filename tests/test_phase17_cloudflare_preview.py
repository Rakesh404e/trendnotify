"""Regression tests for Phase 17.2: Autonomous Cloudflare Preview Deployment.

Verifies:
1. CredentialBroker gating and WAITING_FOR_AUTHORIZATION when unauthorized
2. State semantics: DEPLOYING, DEPLOYED, VERIFIED, VERIFICATION_FAILED, DEPLOYMENT_FAILED
3. deployment_healthy is True ONLY when real deployed application is verified
4. Zero credential leakage in deployment records, errors, or serialized outputs
5. Non-interactive deployment execution compatibility
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.deployment.cloudflare import (
    CloudflareDeploymentRecord,
    CloudflareDeploymentStatus,
    CloudflarePreviewDeployer,
    CloudflareVerificationResult,
)
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import (
    CredentialGrant,
    CredentialRequest,
    InMemoryCredentialBroker,
    SecretReference,
)


class MockSuccessDeployer(CloudflarePreviewDeployer):
    """Deployer that uses mock commands without external network calls."""

    def __init__(self, credential_broker=None, mock_url: str = "https://preview-123.taskboard.pages.dev") -> None:
        super().__init__(
            credential_broker=credential_broker,
            wrangler_bin=f"echo 'Deployment complete! Preview URL: {mock_url}' && echo",
        )
        self.mock_url = mock_url

    def verify_deployment(self, url: str, *, http_getter=None) -> CloudflareVerificationResult:
        return CloudflareVerificationResult(
            verified=True,
            status_code=200,
            url=url,
            checks_passed=("http_status_ok", "security_headers_present", "content_type_valid"),
            checks_failed=(),
            details="Mock HTTP verification successful",
        )


class MockVerificationFailedDeployer(CloudflarePreviewDeployer):
    def __init__(self, credential_broker=None) -> None:
        super().__init__(
            credential_broker=credential_broker,
            wrangler_bin="echo 'Deployment complete! Preview URL: https://preview-fail.pages.dev' && echo",
        )

    def verify_deployment(self, url: str, *, http_getter=None) -> CloudflareVerificationResult:
        return CloudflareVerificationResult(
            verified=False,
            status_code=500,
            url=url,
            checks_passed=(),
            checks_failed=("http_status_ok",),
            details="HTTP 500 Internal Server Error",
        )


class TestPhase17CloudflarePreview(unittest.TestCase):
    """Validates Cloudflare Preview Deployer state transitions, security, and verification."""

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.workspace = self.tmp_dir / "workspaces" / "taskboard"
        self.workspace.mkdir(parents=True, exist_ok=True)
        (self.workspace / "dist").mkdir(parents=True, exist_ok=True)
        (self.workspace / "dist" / "index.html").write_text("<h1>TaskBoard</h1>", encoding="utf-8")
        self.orig_cf_token = os.environ.pop("CLOUDFLARE_API_TOKEN", None)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        if self.orig_cf_token:
            os.environ["CLOUDFLARE_API_TOKEN"] = self.orig_cf_token
        else:
            os.environ.pop("CLOUDFLARE_API_TOKEN", None)

    def test_1_unauthorized_enters_waiting_for_authorization(self) -> None:
        """1. When Cloudflare capability is not authorized, enters WAITING_FOR_AUTHORIZATION."""
        broker = InMemoryCredentialBroker()
        broker.revoke_provider("cloudflare")
        deployer = CloudflarePreviewDeployer(credential_broker=broker)

        record = deployer.deploy_preview("taskboard", self.workspace)
        self.assertEqual(record.status, CloudflareDeploymentStatus.WAITING_FOR_AUTHORIZATION)
        self.assertFalse(record.deployment_healthy)
        self.assertIsNone(record.deployment_url)
        self.assertIn("not configured", record.error_message.lower())

    def test_2_authorized_deployment_and_healthy_state(self) -> None:
        """2. When authorized, executes deployment and sets deployment_healthy=True on verification."""
        broker = InMemoryCredentialBroker()
        broker.authorize_provider("cloudflare", reference_id="system-auth")
        deployer = MockSuccessDeployer(credential_broker=broker)

        record = deployer.deploy_preview("taskboard", self.workspace)
        self.assertEqual(record.status, CloudflareDeploymentStatus.VERIFIED)
        self.assertTrue(record.deployment_healthy)
        self.assertIsNotNone(record.deployment_url)
        self.assertTrue(record.verification.verified)

    def test_3_verification_failure_state_semantics(self) -> None:
        """3. When Wrangler succeeds but HTTP verification fails -> VERIFICATION_FAILED & healthy=False."""
        broker = InMemoryCredentialBroker()
        broker.authorize_provider("cloudflare", reference_id="system-auth")
        deployer = MockVerificationFailedDeployer(credential_broker=broker)

        record = deployer.deploy_preview("taskboard", self.workspace)
        self.assertEqual(record.status, CloudflareDeploymentStatus.VERIFICATION_FAILED)
        self.assertFalse(record.deployment_healthy)
        self.assertFalse(record.verification.verified)

    def test_4_wrangler_command_failure_state_semantics(self) -> None:
        """4. When Wrangler command fails -> DEPLOYMENT_FAILED & healthy=False."""
        broker = InMemoryCredentialBroker()
        broker.authorize_provider("cloudflare", reference_id="system-auth")
        deployer = CloudflarePreviewDeployer(
            credential_broker=broker,
            wrangler_bin="exit 1 #",
        )

        record = deployer.deploy_preview("taskboard", self.workspace)
        self.assertEqual(record.status, CloudflareDeploymentStatus.DEPLOYMENT_FAILED)
        self.assertFalse(record.deployment_healthy)
        self.assertIn("failed", record.error_message.lower())

    def test_5_zero_credential_leakage_in_records_and_errors(self) -> None:
        """5. Sensitive tokens never appear in records, serialization, or error strings."""
        secret_token = "cf_secret_token_998877665544332211"
        broker = InMemoryCredentialBroker()
        broker.authorize_provider("cloudflare", reference_id=secret_token)
        deployer = CloudflarePreviewDeployer(
            credential_broker=broker,
            wrangler_bin=f"echo 'Deploying with {secret_token}' >&2 && exit 1 #",
        )

        record = deployer.deploy_preview("taskboard", self.workspace)
        serialized = json.dumps(record.to_dict())

        self.assertNotIn(secret_token, serialized, "Secret token must not appear in serialized record")
        self.assertNotIn(secret_token, str(record.error_message or ""), "Secret token must not appear in error message")


if __name__ == "__main__":
    unittest.main()
