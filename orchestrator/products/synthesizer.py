"""Universal Autonomous Product Synthesizer for TrendNotify.

Enforces the Hard CTO Invariant:
Architecture First -> Structure Second -> Implementation Third.

Enables the CTO and DeveloperAgent to autonomously synthesize ANY full-stack web application
or digital product (Frontend + API + Worker + D1 Database + Migrations + Visual/API QA)
without hardcoded product assumptions.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Any, Mapping

from orchestrator.core.task import Task
from orchestrator.products.domain_engine import DesignSystemTokens, DomainEntityDeriver, DomainModel
from orchestrator.products.initializer import ProductInitializer
from orchestrator.products.templates.fullstack_astro import (
    render_api_entity_detail_ts,
    render_api_entity_ts,
    render_auth_login_ts,
    render_auth_logout_ts,
    render_auth_me_ts,
    render_auth_register_ts,
    render_d1_migration,
    render_frontend_api_ts,
    render_frontend_types_ts,
    render_fullstack_index_astro,
    render_fullstack_wrangler_toml,
    render_login_astro,
    render_register_astro,
    render_server_auth_ts,
    render_server_db_ts,
)
from orchestrator.products.templates.web_astro import render_storage_ts, write_web_astro_template

logger = logging.getLogger(__name__)


class UniversalProductSynthesizer:
    """Synthesizes complete, production-grade full-stack products following the Hard CTO Invariant."""

    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()
        self.workspaces_dir = self.repo_dir / "workspaces"
        self.initializer = ProductInitializer(base_workspace_dir=self.workspaces_dir)
        self.domain_deriver = DomainEntityDeriver()

    def extract_product_meta(self, task: Task) -> tuple[str, str, str]:
        """Derives clean product_id, product_name, and mission from task metadata."""
        payload = task.payload or {}
        raw_pid = task.product_id or payload.get("product_id") or "product"
        clean_pid = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(raw_pid).lower()).strip("-") or "product"

        raw_name = payload.get("product_name")
        if raw_name:
            product_name = str(raw_name).strip()
        else:
            product_name = clean_pid.replace("-", " ").replace("_", " ").title()

        mission = str(payload.get("mission") or task.title or f"Build production-grade {product_name} service.")
        return clean_pid, product_name, mission

    def generate_product_tests(self, product_id: str, product_name: str, model: DomainModel) -> str:
        """Generates a strict, standalone full-stack unit and API test suite for the synthesized product."""
        primary_entity = model.primary_domain_entity()
        auth_test_method = ""
        if model.is_authenticated():
            auth_test_method = """
    def test_authentication_and_tenant_security(self) -> None:
        \"\"\"Verifies that security architecture, auth routes, and server context are synthesized.\"\"\"
        self.assertTrue((self.ws_dir / "docs" / "security.md").is_file(), "Missing docs/security.md")
        self.assertTrue((self.ws_dir / "src" / "server" / "auth.ts").is_file(), "Missing src/server/auth.ts")
        self.assertTrue((self.ws_dir / "functions" / "api" / "auth" / "register.ts").is_file(), "Missing auth register")
        self.assertTrue((self.ws_dir / "functions" / "api" / "auth" / "login.ts").is_file(), "Missing auth login")
        self.assertTrue((self.ws_dir / "src" / "pages" / "login.astro").is_file(), "Missing login page")
        self.assertTrue((self.ws_dir / "src" / "pages" / "register.astro").is_file(), "Missing register page")
"""

        return f'''"""Automated verification suite for {product_name} ({product_id})."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import unittest


class Test{product_id.replace("-", "").replace("_", "").title()}Product(unittest.TestCase):
    """Verifies that {product_name} conforms to production full-stack architectural standards."""

    def setUp(self) -> None:
        self.repo_dir = Path(__file__).resolve().parent.parent
        self.ws_dir = self.repo_dir / "workspaces" / "{product_id}"

    def test_production_structure_and_manifest(self) -> None:
        """Verifies that .project_manifest.json exists, is valid, and records full-stack metadata."""
        manifest_p = self.ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_p.is_file(), "Missing .project_manifest.json")
        with manifest_p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["product_id"], "{product_id}")
        self.assertTrue(data["validation_passed"])
        self.assertIn("domain_entities", data)
        self.assertIn("api_routes", data)
        self.assertIn("migrations", data)

    def test_mandatory_architecture_docs(self) -> None:
        """Verifies that all 4 mandatory architecture documents are present and non-empty."""
        for doc in ("tech_research.md", "architecture.md", "requirements.md", "deployment.md"):
            p = self.ws_dir / "docs" / doc
            self.assertTrue(p.is_file(), f"Missing mandatory doc: docs/{{doc}}")
            self.assertGreater(p.stat().st_size, 50, f"Doc docs/{{doc}} is empty")

    def test_d1_migration_validity(self) -> None:
        """Verifies that D1 initial migration exists and executes in SQLite without errors."""
        mig_p = self.ws_dir / "db" / "migrations" / "0001_initial.sql"
        self.assertTrue(mig_p.is_file(), "Missing db/migrations/0001_initial.sql")
        sql = mig_p.read_text(encoding="utf-8")
        self.assertIn('CREATE TABLE IF NOT EXISTS "{primary_entity.table_name}"', sql)

        # In-memory execution verification
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            conn.commit()
            cursor = conn.cursor()
            cursor.execute('SELECT name FROM sqlite_master WHERE type="table" AND name=?', ("{primary_entity.table_name}",))
            row = cursor.fetchone()
            self.assertIsNotNone(row, "Table {primary_entity.table_name} was not created by migration")
        finally:
            conn.close()

    def test_cloudflare_pages_functions_endpoints(self) -> None:
        """Verifies that Cloudflare Pages Functions serverless endpoints exist."""
        func_p = self.ws_dir / "functions" / "api" / "{primary_entity.table_name}.ts"
        self.assertTrue(func_p.is_file(), f"Missing Pages Function: {{func_p}}")
        content = func_p.read_text(encoding="utf-8")
        self.assertIn("onRequestGet", content)
        self.assertIn("onRequestPost", content)

    def test_frontend_fullstack_layer(self) -> None:
        """Verifies that Astro layout, index page, styles, and API client are present."""
        self.assertTrue((self.ws_dir / "src" / "layouts" / "Layout.astro").is_file())
        self.assertTrue((self.ws_dir / "src" / "pages" / "index.astro").is_file())
        self.assertTrue((self.ws_dir / "src" / "styles" / "global.css").is_file())
        self.assertTrue((self.ws_dir / "src" / "lib" / "types.ts").is_file())
        self.assertTrue((self.ws_dir / "src" / "lib" / "api.ts").is_file())
        self.assertTrue((self.ws_dir / "src" / "server" / "db.ts").is_file())

    def test_cloudflare_wrangler_config(self) -> None:
        """Verifies that Cloudflare preview configuration contains pages output and D1 binding."""
        wrangler_p = self.ws_dir / "wrangler.toml"
        self.assertTrue(wrangler_p.is_file(), "Missing wrangler.toml")
        content = wrangler_p.read_text(encoding="utf-8")
        self.assertIn('pages_build_output_dir = "dist"', content)
        self.assertIn('[[d1_databases]]', content)
        self.assertIn('binding = "DB"', content)
{auth_test_method}

if __name__ == "__main__":
    unittest.main()
'''

    def synthesize(self, task: Task) -> list[str]:
        """Executes full autonomous full-stack product synthesis following the CTO sequence."""
        clean_pid, product_name, mission = self.extract_product_meta(task)
        ws_dir = self.workspaces_dir / clean_pid
        modified_files: list[str] = []

        logger.info("UniversalProductSynthesizer: initiating full-stack synthesis for %s (%s)", clean_pid, product_name)

        # 1. Domain Modeling & Entity Derivation (Hard CTO Invariant: Domain -> Data Model -> API -> UI)
        model = self.domain_deriver.derive_model(clean_pid, product_name, mission, payload=task.payload)
        tokens = DesignSystemTokens()

        # Build full-stack metadata for manifest
        is_auth = model.is_authenticated()
        auth_req = model.auth_requirement

        auth_routes = ["/api/auth/register", "/api/auth/login", "/api/auth/logout", "/api/auth/me"] if is_auth else []
        protected_api_routes = [f"/api/{e.table_name}" for e in model.entities if e.table_name not in ("users", "sessions")] + [f"/api/{e.table_name}/:id" for e in model.entities if e.table_name not in ("users", "sessions")] if is_auth else []
        protected_routes = ["/", "/dashboard"] if is_auth else []
        tenant_entities = [e.name for e in model.entities if any(f.name == auth_req.tenant_fk_field for f in e.fields)] if is_auth else []

        api_routes = auth_routes + [f"/api/{e.table_name}" for e in model.entities] + [f"/api/{e.table_name}/:id" for e in model.entities]
        domain_entities = [e.name for e in model.entities]
        schema_dict = {
            e.table_name: [f.name for f in e.fields]
            for e in model.entities
        }
        migrations = ["db/migrations/0001_initial.sql"]
        bindings = {"DB": f"{clean_pid.replace('-', '_')}_db"}
        req_caps = ["deployment.cloudflare.preview", "d1.migrate", "browser.navigate"]
        if is_auth:
            req_caps.extend(["auth.identity", "auth.session", "tenant.resolve", "rbac.enforce"])
        req_skills = ["skill-astro-web-01", "skill-tailwind-astro-01", "skill-cloudflare-d1-fullstack", "skill-design-impeccable"]
        qa_reqs = ["api.crud", "browser.visual_overflow", "security.sql_injection"]
        sec_reqs = ["safe_parameterized_queries", "strict_csp", "least_privilege"]
        if is_auth:
            qa_reqs.extend(["security.cross_tenant_isolation", "security.auth_bypass", "security.session_revocation"])
            sec_reqs.extend(["row_level_tenant_isolation", "httponly_session_cookies", "webcrypto_password_hashing"])

        # 2. Architecture & Production Structure Initialization
        manifest = self.initializer.initialize_web_product(
            product_id=clean_pid,
            product_name=product_name,
            mission=mission,
            backend_runtime="Cloudflare Workers / Pages Functions",
            api_routes=api_routes,
            domain_entities=domain_entities,
            database_schema=schema_dict,
            migrations=migrations,
            bindings=bindings,
            required_capabilities=req_caps,
            required_skills=req_skills,
            qa_requirements=qa_reqs,
            security_requirements=sec_reqs,
            authentication_required=is_auth,
            identity_model=auth_req.identity_provider if is_auth else "none",
            tenancy_model=auth_req.tenancy_type if is_auth else "none",
            roles=auth_req.roles if is_auth else (),
            permissions=tuple(auth_req.authorization_matrix.keys()) if is_auth else (),
            protected_routes=protected_routes,
            protected_api_routes=protected_api_routes,
            tenant_scoped_entities=tenant_entities,
            authorization_matrix=dict(auth_req.authorization_matrix) if is_auth else {},
        )

        for rel_file in manifest.files_created:
            modified_files.append(f"workspaces/{clean_pid}/{rel_file}")

        manifest_rel = f"workspaces/{clean_pid}/.project_manifest.json"
        if manifest_rel not in modified_files:
            modified_files.append(manifest_rel)

        # 3. Full-Stack Application Source Synthesis
        # A. D1 Migration SQL
        db_mig_dir = ws_dir / "db" / "migrations"
        db_mig_dir.mkdir(parents=True, exist_ok=True)
        mig_sql = render_d1_migration(model)
        (db_mig_dir / "0001_initial.sql").write_text(mig_sql, encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/db/migrations/0001_initial.sql")

        # B. Cloudflare Pages Functions REST API Endpoints
        functions_api_dir = ws_dir / "functions" / "api"
        functions_api_dir.mkdir(parents=True, exist_ok=True)

        for entity in model.entities:
            # Collection handler: /api/[table].ts
            entity_ep_file = functions_api_dir / f"{entity.table_name}.ts"
            entity_ep_file.write_text(render_api_entity_ts(entity, model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/{entity.table_name}.ts")

            # Detail handler: /api/[table]/[id].ts
            entity_detail_dir = functions_api_dir / entity.table_name
            entity_detail_dir.mkdir(parents=True, exist_ok=True)
            detail_ep_file = entity_detail_dir / "[id].ts"
            detail_ep_file.write_text(render_api_entity_detail_ts(entity, model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/{entity.table_name}/[id].ts")

        # C. Server D1 Database Client Helper & Auth Middleware
        server_dir = ws_dir / "src" / "server"
        server_dir.mkdir(parents=True, exist_ok=True)
        (server_dir / "db.ts").write_text(render_server_db_ts(clean_pid), encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/src/server/db.ts")

        if is_auth:
            server_auth_file = server_dir / "auth.ts"
            server_auth_file.write_text(render_server_auth_ts(model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/src/server/auth.ts")

            # Auth API endpoints: functions/api/auth/{register,login,logout,me}.ts
            auth_api_dir = functions_api_dir / "auth"
            auth_api_dir.mkdir(parents=True, exist_ok=True)
            (auth_api_dir / "register.ts").write_text(render_auth_register_ts(model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/auth/register.ts")
            (auth_api_dir / "login.ts").write_text(render_auth_login_ts(model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/auth/login.ts")
            (auth_api_dir / "logout.ts").write_text(render_auth_logout_ts(), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/auth/logout.ts")
            (auth_api_dir / "me.ts").write_text(render_auth_me_ts(model), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/functions/api/auth/me.ts")

        # D. Frontend TypeScript Types & API Client SDK
        lib_dir = ws_dir / "src" / "lib"
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / "types.ts").write_text(render_frontend_types_ts(model), encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/src/lib/types.ts")
        (lib_dir / "api.ts").write_text(render_frontend_api_ts(model), encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/src/lib/api.ts")
        (lib_dir / "storage.ts").write_text(render_storage_ts(clean_pid), encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/src/lib/storage.ts")

        # E. Astro UI Components with Design Craft
        pages_dir = ws_dir / "src" / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        (pages_dir / "index.astro").write_text(
            render_fullstack_index_astro(product_name, mission, clean_pid, model, tokens),
            encoding="utf-8",
        )
        modified_files.append(f"workspaces/{clean_pid}/src/pages/index.astro")

        if is_auth:
            (pages_dir / "login.astro").write_text(render_login_astro(product_name, model, tokens), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/src/pages/login.astro")
            (pages_dir / "register.astro").write_text(render_register_astro(product_name, model, tokens), encoding="utf-8")
            modified_files.append(f"workspaces/{clean_pid}/src/pages/register.astro")

        layouts_dir = ws_dir / "src" / "layouts"
        layouts_dir.mkdir(parents=True, exist_ok=True)
        (layouts_dir / "Layout.astro").write_text(
            f"""---
interface Props {{
  title?: string;
}}
const {{ title = "{product_name}" }} = Astro.props;
---
<!doctype html>
<html lang="en" class="dark">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{{title ? `${{title}} · {product_name}` : '{product_name}'}}</title>
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
    <link rel="stylesheet" href="/styles/global.css" />
  </head>
  <body class="bg-zinc-950 text-zinc-100 font-sans min-h-screen">
    <slot />
  </body>
</html>
""",
            encoding="utf-8",
        )
        modified_files.append(f"workspaces/{clean_pid}/src/layouts/Layout.astro")

        styles_dir = ws_dir / "src" / "styles"
        styles_dir.mkdir(parents=True, exist_ok=True)
        css_content = """@tailwind base;
@tailwind components;
@tailwind utilities;

@layer base {
  body {
    @apply bg-zinc-950 text-zinc-100 antialiased;
    font-feature-settings: "cv02", "cv03", "cv04", "cv11";
  }
}
"""
        (styles_dir / "global.css").write_text(css_content, encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/src/styles/global.css")

        public_styles_dir = ws_dir / "public" / "styles"
        public_styles_dir.mkdir(parents=True, exist_ok=True)
        (public_styles_dir / "global.css").write_text(css_content, encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/public/styles/global.css")

        # F. Cloudflare Wrangler Configuration with D1 Database Binding
        (ws_dir / "wrangler.toml").write_text(render_fullstack_wrangler_toml(clean_pid), encoding="utf-8")
        modified_files.append(f"workspaces/{clean_pid}/wrangler.toml")

        # 4. Standalone Product Test Suite Generation
        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_file_name = f"test_{clean_pid.replace('-', '_')}.py"
        test_file_path = tests_dir / test_file_name
        test_content = self.generate_product_tests(clean_pid, product_name, model)
        test_file_path.write_text(test_content, encoding="utf-8")
        test_rel = f"tests/{test_file_name}"
        if test_rel not in modified_files:
            modified_files.append(test_rel)

        logger.info(
            "UniversalProductSynthesizer: full-stack synthesis complete for %s (%d files created)",
            clean_pid,
            len(modified_files),
        )
        return modified_files
