"""Test suite for Phase 21 — End-to-End Authentication, Authorization & Multi-Tenant Isolation.

Covers:
- Autonomous Authentication & Tenancy Requirement Detection (public vs SaaS)
- Identity Model (Users, Sessions) and Tenancy Model (Organizations/Memberships)
- Row-Level Tenant Isolation Enforcement at API/Database Boundary
- Cross-Tenant Attack & IDOR Rejection
- RBAC Authorization Matrix and Role Validation
- D1 SQL Schema Generation & SQLite Execution
- Synthesizer Full Synthesis of Multi-Tenant SaaS (TeamFlow)
- Project Structure Manifest Extension & docs/security.md
- Backward Compatibility for Public Products (TaskBoard, StatusPulse)
- Security Capabilities & Credential Broker Boundary Verification
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from orchestrator.core.task import Task
from orchestrator.execution.api_qa import APIQAEngine
from orchestrator.products.domain_engine import (
    AuthRequirement,
    AuthRequirementDetector,
    DomainEntityDeriver,
    DomainModel,
)
from orchestrator.products.initializer import ProductInitializer, ProjectStructureManifest
from orchestrator.products.synthesizer import UniversalProductSynthesizer
from orchestrator.products.templates.fullstack_astro import (
    render_api_entity_detail_ts,
    render_api_entity_ts,
    render_auth_login_ts,
    render_auth_register_ts,
    render_d1_migration,
    render_server_auth_ts,
)
from orchestrator.security.capabilities import (
    Capability,
    CapabilityRegistry,
    DefaultCapabilityResolver,
)
from orchestrator.security.credentials import CredentialBroker


class TestPhase21AuthRequirementDetector(unittest.TestCase):
    """Tests autonomous detection of authentication, tenancy, and RBAC requirements."""

    def setUp(self) -> None:
        self.detector = AuthRequirementDetector()

    def test_public_products_remain_unauthenticated(self) -> None:
        """Public products and reference products must never have authentication forced."""
        # StatusPulse
        req = self.detector.detect("statuspulse", "StatusPulse", "Public system status and uptime monitor.")
        self.assertFalse(req.required)
        self.assertEqual(req.tenancy_type, "none")
        self.assertEqual(req.session_strategy, "none")

        # Reference TaskBoard without explicit SaaS keywords
        req_tb = self.detector.detect("taskboard", "TaskBoard", "Simple Kanban task board.")
        self.assertFalse(req_tb.required)

        # Public calculator
        req_calc = self.detector.detect("mortgage-calc", "Mortgage Calculator", "Public mortgage and loan estimator.")
        self.assertFalse(req_calc.required)

        # Explicit public override in payload
        req_override = self.detector.detect(
            "custom-app", "Custom App", "An internal app", payload={"authentication_required": False}
        )
        self.assertFalse(req_override.required)

    def test_multi_tenant_saas_detection(self) -> None:
        """Multi-user and team SaaS products must autonomously synthesize identity, tenancy, and RBAC."""
        # TeamFlow
        req = self.detector.detect(
            "teamflow", "TeamFlow", "Multi-tenant project management SaaS with team workspaces and collaboration."
        )
        self.assertTrue(req.required)
        self.assertEqual(req.tenancy_type, "organization")
        self.assertEqual(req.tenant_table_name, "workspaces")
        self.assertEqual(req.tenant_fk_field, "workspace_id")
        self.assertIn("owner", req.roles)
        self.assertIn("admin", req.roles)
        self.assertIn("member", req.roles)
        self.assertIn("read", req.authorization_matrix)
        self.assertIn("delete", req.authorization_matrix)

        # Enterprise SaaS with organizations
        req_ent = self.detector.detect(
            "clientportal", "ClientPortal", "Enterprise multi-tenant client portal with organization memberships."
        )
        self.assertTrue(req_ent.required)
        self.assertEqual(req_ent.tenancy_type, "organization")
        self.assertEqual(req_ent.tenant_table_name, "organizations")
        self.assertEqual(req_ent.tenant_fk_field, "organization_id")

    def test_single_user_private_product_detection(self) -> None:
        """Private personal tools must require user authentication without organization tenancy."""
        req = self.detector.detect(
            "personallog", "PersonalLog", "Private authenticated daily journal with secure login."
        )
        self.assertTrue(req.required)
        self.assertEqual(req.tenancy_type, "single_user")
        self.assertEqual(req.tenant_table_name, "accounts")


class TestPhase21DomainModelAndD1Schema(unittest.TestCase):
    """Tests D1 schema synthesis with identity, tenancy, and row-level isolation."""

    def setUp(self) -> None:
        self.deriver = DomainEntityDeriver()

    def test_multi_tenant_d1_schema_generation(self) -> None:
        """Verifies that users, sessions, organizations, memberships, and domain tables are generated in correct order."""
        model = self.deriver.derive_model(
            "teamflow", "TeamFlow", "Multi-tenant collaboration SaaS for teams"
        )
        self.assertTrue(model.is_authenticated())
        self.assertTrue(model.auth_requirement.is_multi_tenant())

        entity_names = [e.name for e in model.entities]
        self.assertIn("User", entity_names)
        self.assertIn("Session", entity_names)
        self.assertIn("Team", entity_names)
        self.assertIn("Membership", entity_names)

        # Domain entities must have tenant foreign key injected
        primary_domain = model.primary_domain_entity()
        field_names = [f.name for f in primary_domain.fields]
        self.assertIn("team_id", field_names)
        self.assertIn("created_by", field_names)

        # Verify SQL migration executes cleanly in SQLite
        sql = model.generate_migration_sql()
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            conn.commit()
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in cursor.fetchall()]
            self.assertIn("users", tables)
            self.assertIn("sessions", tables)
            self.assertIn("teams", tables)
            self.assertIn("memberships", tables)
            self.assertIn(primary_domain.table_name, tables)
        finally:
            conn.close()


class TestPhase21CrossTenantSecurityQA(unittest.TestCase):
    """Tests adversarial cross-tenant attacks against SQLite database boundary."""

    def setUp(self) -> None:
        self.deriver = DomainEntityDeriver()
        self.qa_engine = APIQAEngine()

    def test_adversarial_cross_tenant_isolation(self) -> None:
        """Proves that User A cannot read, list, update, or delete Tenant B data, and unauthenticated/expired requests fail."""
        model = self.deriver.derive_model(
            "clouddesk", "CloudDesk", "Multi-tenant customer support ticket desk SaaS"
        )
        report = self.qa_engine.test_domain_model_api("clouddesk", model)
        self.assertTrue(report.migration_passed, f"Migration failed: {report.errors}")
        self.assertEqual(report.failed_count, 0, f"QA failures: {[r for r in report.results if not r.passed]}")
        self.assertGreater(report.endpoints_tested, 10)

        # Ensure cross-tenant results are recorded
        cross_tenant_results = [r for r in report.results if "Cross-Tenant" in r.details or "IDOR" in r.details]
        self.assertGreaterEqual(len(cross_tenant_results), 3)
        for ctr in cross_tenant_results:
            self.assertTrue(ctr.passed, f"Failed attack check: {ctr.endpoint} - {ctr.details}")


class TestPhase21UniversalSynthesizerMultiTenant(unittest.TestCase):
    """Verifies that UniversalProductSynthesizer generates complete multi-tenant SaaS products."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.temp_dir.name)
        self.synthesizer = UniversalProductSynthesizer(self.repo_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_synthesize_teamflow_multitenant_saas(self) -> None:
        """Synthesizes TeamFlow SaaS with auth, server middleware, pages, and manifest."""
        task = Task(
            task_id="task-teamflow-001",
            title="Synthesize TeamFlow multi-tenant project management SaaS",
            payload={
                "product_id": "teamflow",
                "product_name": "TeamFlow",
                "mission": "Multi-tenant project management and sprint tracking SaaS for distributed teams.",
            },
        )
        files = self.synthesizer.synthesize(task)
        self.assertGreater(len(files), 15)

        ws_dir = self.repo_dir / "workspaces" / "teamflow"

        # 1. Manifest verification
        manifest_file = ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_file.is_file())
        with manifest_file.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        self.assertTrue(manifest["authentication_required"])
        self.assertEqual(manifest["tenancy_model"], "organization")
        self.assertIn("owner", manifest["roles"])
        self.assertIn("read", manifest["authorization_matrix"])
        self.assertIn("workspaces/teamflow/docs/security.md", files)

        # 2. Security Documentation
        sec_doc = ws_dir / "docs" / "security.md"
        self.assertTrue(sec_doc.is_file())
        sec_content = sec_doc.read_text(encoding="utf-8")
        self.assertIn("Identity & Authentication Architecture", sec_content)
        self.assertIn("Multi-Tenant Architecture", sec_content)
        self.assertIn("Row-Level Enforcement", sec_content)

        # 3. Server-side Auth Context
        auth_ts = ws_dir / "src" / "server" / "auth.ts"
        self.assertTrue(auth_ts.is_file())
        auth_code = auth_ts.read_text(encoding="utf-8")
        self.assertIn("getAuthenticatedContext", auth_code)
        self.assertIn("crypto.subtle.digest", auth_code)
        self.assertIn("HttpOnly", auth_code)

        # 4. Auth API Endpoints
        self.assertTrue((ws_dir / "functions" / "api" / "auth" / "register.ts").is_file())
        self.assertTrue((ws_dir / "functions" / "api" / "auth" / "login.ts").is_file())
        self.assertTrue((ws_dir / "functions" / "api" / "auth" / "logout.ts").is_file())
        self.assertTrue((ws_dir / "functions" / "api" / "auth" / "me.ts").is_file())

        # 5. Frontend Auth Pages
        self.assertTrue((ws_dir / "src" / "pages" / "login.astro").is_file())
        self.assertTrue((ws_dir / "src" / "pages" / "register.astro").is_file())

        # 6. Primary Domain API has tenant scoping
        domain_api = ws_dir / "functions" / "api" / "teamtasks.ts"
        self.assertTrue(domain_api.is_file())
        api_code = domain_api.read_text(encoding="utf-8")
        self.assertIn('getAuthenticatedContext(context, { requireAuth: true })', api_code)
        self.assertIn('"team_id" = ?', api_code)


class TestPhase21BackwardCompatibility(unittest.TestCase):
    """Ensures public products remain public without auth overhead."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.temp_dir.name)
        self.synthesizer = UniversalProductSynthesizer(self.repo_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_statuspulse_remains_public(self) -> None:
        """StatusPulse must not synthesize auth routes or force login."""
        task = Task(
            task_id="task-statuspulse-001",
            title="Synthesize StatusPulse public uptime monitor",
            payload={
                "product_id": "statuspulse",
                "product_name": "StatusPulse",
                "mission": "Public uptime monitoring and status incident board.",
            },
        )
        self.synthesizer.synthesize(task)
        ws_dir = self.repo_dir / "workspaces" / "statuspulse"

        manifest_file = ws_dir / ".project_manifest.json"
        with manifest_file.open("r", encoding="utf-8") as f:
            manifest = json.load(f)

        self.assertFalse(manifest["authentication_required"])
        self.assertEqual(manifest["identity_model"], "none")
        self.assertFalse((ws_dir / "src" / "server" / "auth.ts").exists())
        self.assertFalse((ws_dir / "functions" / "api" / "auth").exists())


class TestPhase21SecurityCapabilities(unittest.TestCase):
    """Verifies that new authentication and tenancy capabilities are registered and controlled."""

    def test_phase21_capabilities_registered(self) -> None:
        capabilities = [
            Capability.AUTH_IDENTITY,
            Capability.AUTH_SESSION,
            Capability.AUTH_AUTHORIZE,
            Capability.TENANT_RESOLVE,
            Capability.TENANT_READ,
            Capability.TENANT_MANAGE,
            Capability.RBAC_ENFORCE,
        ]
        registry = CapabilityRegistry()
        for cap in capabilities:
            self.assertTrue(registry.is_registered(cap), f"Capability {cap.value} not registered")

    def test_credential_broker_boundary(self) -> None:
        """Verifies CredentialBroker safely resolves non-interactive tokens."""
        broker = CredentialBroker()
        # Non-permitted capability must return None
        secret = broker.get_credential("attacker-agent", "unregistered.credential")
        self.assertIsNone(secret)


if __name__ == "__main__":
    unittest.main()
