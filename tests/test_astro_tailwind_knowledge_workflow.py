"""Deterministic regression test suite for Phase 17 Patch:
Mandatory Astro + Tailwind Knowledge Workflow and Hard CTO Invariants.

Enforces Requirements A through J:
A. Astro skill discovery for web applications
B. Tailwind skill discovery
C. TypeScript skill discovery
D. Official documentation research requirement
E. Astro/Tailwind integration research
F. Architecture-before-implementation
G. Production-file-structure-before-feature-work
H. Cloudflare deployment capability separation
I. Missing Cloudflare authorization -> safe blocker
J. No credentials leaked into prompts/logs/files
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.agents.developer import DeveloperAgent
from orchestrator.core.task import Task
from orchestrator.deployment.cloudflare import (
    CloudflareDeploymentRecord,
    CloudflareDeploymentStatus,
    CloudflarePreviewDeployer,
)
from orchestrator.products.initializer import ProductInitializer, ProjectStructureManifest
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import (
    CredentialGrant,
    CredentialRequest,
    InMemoryCredentialBroker,
    SecretReference,
)
from orchestrator.skills.discovery_service import (
    OfficialDocumentationAdapter,
    SkillsShDiscoveryAdapter,
)
from orchestrator.skills.models import SkillTrustLevel
from orchestrator.skills.security_validator import SkillSecurityValidator


class DummyCoordinator:
    """Mock coordinator for DeveloperAgent tool executions."""

    def __init__(self, repo_dir: Path) -> None:
        self.repo_dir = repo_dir
        self.tool_calls: list[tuple[str, dict]] = []

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        arguments: dict,
        approval_id: str | None = None,
        *,
        scope: dict | None = None,
        task_id: str | None = None,
    ) -> dict:
        self.tool_calls.append((tool_name, arguments))
        if tool_name == "git_create_branch":
            return {"status": "ok", "branch": arguments.get("branch_name")}
        if tool_name == "run_tests":
            return {"passed": True, "tests_run": 5, "failures": 0, "errors": 0}
        if tool_name == "git_commit":
            return {"commit_hash": "mockcommit123"}
        return {"status": "ok"}


class TestAstroTailwindKnowledgeWorkflow(unittest.TestCase):
    """Verifies all Phase 17 Patch requirements A through J."""

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.initializer = ProductInitializer(base_workspace_dir=self.tmp_dir / "workspaces")
        self.skills_adapter = SkillsShDiscoveryAdapter()
        self.docs_adapter = OfficialDocumentationAdapter()
        self.validator = SkillSecurityValidator()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_a_astro_skill_discovery_for_web_applications(self) -> None:
        """A. Astro skill discovery from skills.sh for web applications."""
        results = self.skills_adapter.search("astro", domain="frontend", limit=5)
        self.assertTrue(len(results) > 0, "Astro skill must be discoverable from skills.sh")
        astro_skill = next((s for s in results if "astro" in s.name.lower()), None)
        self.assertIsNotNone(astro_skill)
        self.assertEqual(astro_skill.source, "skills.sh")
        self.assertIn("astro.build", astro_skill.capabilities)

        eval_result = self.validator.evaluate_skill(astro_skill)
        self.assertTrue(eval_result.is_safe, "Astro skill must pass security evaluation")
        self.assertEqual(eval_result.trust_level, SkillTrustLevel.COMMUNITY)

    def test_b_tailwind_skill_discovery(self) -> None:
        """B. Tailwind skill discovery from skills.sh."""
        results = self.skills_adapter.search("tailwind", domain="styling", limit=5)
        self.assertTrue(len(results) > 0, "Tailwind skill must be discoverable from skills.sh")
        tw_skill = next((s for s in results if "tailwind" in s.name.lower()), None)
        self.assertIsNotNone(tw_skill)
        self.assertIn("tailwind.style", tw_skill.capabilities)

        eval_result = self.validator.evaluate_skill(tw_skill)
        self.assertTrue(eval_result.is_safe, "Tailwind skill must pass security evaluation")

    def test_c_typescript_skill_discovery(self) -> None:
        """C. TypeScript skill discovery preferring strict typing."""
        results = self.skills_adapter.search("typescript", domain="frontend", limit=5)
        self.assertTrue(len(results) > 0, "TypeScript skill must be discoverable from skills.sh")
        ts_skill = next((s for s in results if "typescript" in s.name.lower()), None)
        self.assertIsNotNone(ts_skill)
        self.assertIn("strict", ts_skill.instructions.lower())

        eval_result = self.validator.evaluate_skill(ts_skill)
        self.assertTrue(eval_result.is_safe, "TypeScript skill must pass security evaluation")

    def test_d_official_documentation_research_requirement(self) -> None:
        """D. Official documentation research requirement for Astro, Tailwind, TypeScript, Cloudflare."""
        astro_docs = self.docs_adapter.search_knowledge("astro")
        self.assertTrue(len(astro_docs) > 0, "Official Astro documentation must be discoverable")
        self.assertTrue(any("astro.build" in d.source_url for d in astro_docs))

        tw_docs = self.docs_adapter.search_knowledge("tailwind")
        self.assertTrue(len(tw_docs) > 0, "Official Tailwind documentation must be discoverable")

        ts_docs = self.docs_adapter.search_knowledge("typescript")
        self.assertTrue(len(ts_docs) > 0, "Official TypeScript documentation must be discoverable")

        cf_docs = self.docs_adapter.search_knowledge("cloudflare")
        self.assertTrue(len(cf_docs) > 0, "Official Cloudflare documentation must be discoverable")

    def test_e_astro_tailwind_integration_research(self) -> None:
        """E. Astro/Tailwind integration research produces validated integration artifact."""
        research = self.initializer.conduct_technology_research(
            product_id="test-portal",
            product_name="TestPortal",
            stack={"framework": "Astro", "styling": "Tailwind CSS", "language": "TypeScript"},
        )
        self.assertEqual(research["framework"], "Astro")
        self.assertEqual(research["styling"], "Tailwind CSS")
        self.assertIn("@astrojs/tailwind", research["integration_method"])
        self.assertTrue(len(research["astro_docs"]) > 0)
        self.assertTrue(len(research["tailwind_docs"]) > 0)
        self.assertTrue(len(research["typescript_docs"]) > 0)

    def test_f_architecture_before_implementation(self) -> None:
        """F. Architecture-before-implementation: DeveloperAgent enforces initialization first."""
        coordinator = DummyCoordinator(self.tmp_dir)
        agent = DeveloperAgent("dev-agent", coordinator, self.tmp_dir)

        # Attempt to modify an implementation file in uninitialized workspace
        uninit_task = Task(
            task_id="task-premature-1",
            title="Premature Implementation",
            assigned_agent_id="dev-agent",
            product_id="premature-app",
            payload={
                "file_modifications": {
                    "workspaces/premature-app/src/pages/index.astro": "<h1>Premature</h1>",
                },
            },
        )
        result = agent.handle(uninit_task)
        self.assertFalse(result.success, "Direct implementation without prior architecture must be rejected")
        self.assertEqual(result.output.get("error"), "invariant_violation")
        self.assertIn("must be established and validated before implementation", result.summary)

    def test_g_production_file_structure_before_feature_work(self) -> None:
        """G. Production-style file structure before feature work."""
        manifest = self.initializer.initialize_web_product(
            product_id="my-web-app",
            product_name="MyWebApp",
            mission="Build student community board.",
        )
        self.assertTrue(manifest.validation_passed)
        ws = Path(manifest.workspace_dir)

        # Check required directories
        for d in self.initializer.REQUIRED_DIRS:
            self.assertTrue((ws / d).is_dir(), f"Required directory '{d}' must exist")

        # Check required documents
        for doc in self.initializer.REQUIRED_DOCS:
            self.assertTrue((ws / doc).is_file(), f"Required document '{doc}' must exist")

        # Verify research artifact contains all required Section 6 fields
        self.assertTrue(self.initializer.validate_research_artifact(ws))
        tech_research = (ws / "docs" / "tech_research.md").read_text(encoding="utf-8")
        self.assertIn("Technology:\nAstro", tech_research)
        self.assertIn("Astro version:", tech_research)
        self.assertIn("Astro skill:", tech_research)
        self.assertIn("Styling:\nTailwind CSS", tech_research)
        self.assertIn("Tailwind version:", tech_research)
        self.assertIn("Tailwind skill:", tech_research)
        self.assertIn("Astro/Tailwind integration:", tech_research)
        self.assertIn("TypeScript version:", tech_research)
        self.assertIn("TypeScript skill:", tech_research)
        self.assertIn("Architecture:", tech_research)
        self.assertIn("Project structure:", tech_research)
        self.assertIn("Deployment target:", tech_research)

    def test_h_cloudflare_deployment_capability_separation(self) -> None:
        """H. Cloudflare deployment capability separation."""
        self.assertEqual(Capability.DEPLOYMENT_CLOUDFLARE_PREVIEW.value, "deployment.cloudflare.preview")
        self.assertNotEqual(Capability.DEPLOYMENT_CLOUDFLARE_PREVIEW, Capability.RUNTIME_EXEC)
        self.assertNotEqual(Capability.DEPLOYMENT_CLOUDFLARE_PREVIEW, Capability.GITHUB_COMMIT)

    def test_i_missing_cloudflare_authorization_safe_blocker(self) -> None:
        """I. Missing Cloudflare authorization safely transitions to WAITING_FOR_AUTHORIZATION."""
        deployer = CloudflarePreviewDeployer(credential_broker=InMemoryCredentialBroker())
        ws = self.tmp_dir / "workspaces" / "test-cf"
        ws.mkdir(parents=True, exist_ok=True)

        record = deployer.deploy_preview("test-cf", ws)
        self.assertIsInstance(record, CloudflareDeploymentRecord)
        self.assertEqual(record.status, CloudflareDeploymentStatus.WAITING_FOR_AUTHORIZATION)
        self.assertIsNone(record.deployment_url)
        self.assertIn("not configured", record.error_message.lower())

    def test_j_no_credentials_leaked_into_prompts_logs_files(self) -> None:
        """J. No credentials leaked into prompts, records, logs, or persisted files."""
        secret_token = "secret-cf-token-998877665544"

        class MockBroker:
            def grant(self, request: CredentialRequest) -> CredentialGrant:
                return CredentialGrant(
                    grant_id="grant-123",
                    request_id=request.request_id,
                    agent_id=request.agent_id,
                    capability=request.capability,
                    reference=SecretReference(provider="cloudflare", reference_id=secret_token),
                    purpose=request.purpose,
                    scope=request.scope,
                    expires_at=None,
                )

        deployer = CloudflarePreviewDeployer(
            credential_broker=MockBroker(),
            wrangler_bin="echo pages deploy",
        )

        ws = self.tmp_dir / "workspaces" / "test-cf-safe"
        ws.mkdir(parents=True, exist_ok=True)
        (ws / "dist").mkdir(parents=True, exist_ok=True)
        (ws / "dist" / "index.html").write_text("<h1>Safe App</h1>", encoding="utf-8")

        record = deployer.deploy_preview("test-cf-safe", ws)
        record_json = json.dumps(record.to_dict())

        self.assertNotIn(secret_token, record_json, "Secret token must never be leaked into deployment records")
        self.assertNotIn(secret_token, str(record.error_message or ""), "Secret token must never be visible in error messages")


if __name__ == "__main__":
    unittest.main()
