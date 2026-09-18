"""Production-Style Project Initializer for TrendNotify CTO.

Enforces the hard CTO sequence:
Architecture First -> Structure Second -> Implementation Third.

Persists architecture, requirements, and deployment documentation before
any code implementation begins.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
import logging
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.skills.discovery_service import (
    OfficialDocumentationAdapter,
    SkillsShDiscoveryAdapter,
)
from orchestrator.skills.security_validator import SkillSecurityValidator

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProjectStructureManifest:
    """Immutable record of the production-style structure created for a product."""

    product_id: str
    product_name: str
    workspace_dir: str
    tech_stack: Mapping[str, str]
    architecture_overview: str
    directories_created: tuple[str, ...]
    files_created: tuple[str, ...]
    validation_passed: bool
    backend_runtime: str = "Cloudflare Workers / Pages Functions"
    api_routes: tuple[str, ...] = ()
    domain_entities: tuple[str, ...] = ()
    database_schema: Mapping[str, Any] = field(default_factory=dict)
    migrations: tuple[str, ...] = ()
    bindings: Mapping[str, str] = field(default_factory=dict)
    required_capabilities: tuple[str, ...] = ()
    required_skills: tuple[str, ...] = ()
    qa_requirements: tuple[str, ...] = ()
    security_requirements: tuple[str, ...] = ()
    authentication_required: bool = False
    identity_model: str = "none"
    tenancy_model: str = "none"
    roles: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    protected_routes: tuple[str, ...] = ()
    protected_api_routes: tuple[str, ...] = ()
    tenant_scoped_entities: tuple[str, ...] = ()
    authorization_matrix: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "tech_stack", MappingProxyType(dict(self.tech_stack)))
        object.__setattr__(self, "database_schema", MappingProxyType(dict(self.database_schema)))
        object.__setattr__(self, "bindings", MappingProxyType(dict(self.bindings)))
        object.__setattr__(self, "authorization_matrix", MappingProxyType(dict(self.authorization_matrix)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "workspace_dir": self.workspace_dir,
            "tech_stack": dict(self.tech_stack),
            "architecture_overview": self.architecture_overview,
            "directories_created": list(self.directories_created),
            "files_created": list(self.files_created),
            "validation_passed": self.validation_passed,
            "backend_runtime": self.backend_runtime,
            "api_routes": list(self.api_routes),
            "domain_entities": list(self.domain_entities),
            "database_schema": dict(self.database_schema),
            "migrations": list(self.migrations),
            "bindings": dict(self.bindings),
            "required_capabilities": list(self.required_capabilities),
            "required_skills": list(self.required_skills),
            "qa_requirements": list(self.qa_requirements),
            "security_requirements": list(self.security_requirements),
            "authentication_required": self.authentication_required,
            "identity_model": self.identity_model,
            "tenancy_model": self.tenancy_model,
            "roles": list(self.roles),
            "permissions": list(self.permissions),
            "protected_routes": list(self.protected_routes),
            "protected_api_routes": list(self.protected_api_routes),
            "tenant_scoped_entities": list(self.tenant_scoped_entities),
            "authorization_matrix": dict(self.authorization_matrix),
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProjectStructureManifest:
        raw_dt = data.get("created_at")
        dt = datetime.fromisoformat(raw_dt) if raw_dt else datetime.now(UTC)
        return cls(
            product_id=str(data["product_id"]),
            product_name=str(data.get("product_name", data["product_id"])),
            workspace_dir=str(data["workspace_dir"]),
            tech_stack=data.get("tech_stack") or {},
            architecture_overview=str(data.get("architecture_overview", "")),
            directories_created=tuple(str(d) for d in data.get("directories_created", ())),
            files_created=tuple(str(f) for f in data.get("files_created", ())),
            validation_passed=bool(data.get("validation_passed", False)),
            backend_runtime=str(data.get("backend_runtime", "Cloudflare Workers / Pages Functions")),
            api_routes=tuple(str(r) for r in data.get("api_routes", ())),
            domain_entities=tuple(str(e) for e in data.get("domain_entities", ())),
            database_schema=data.get("database_schema") or {},
            migrations=tuple(str(m) for m in data.get("migrations", ())),
            bindings=data.get("bindings") or {},
            required_capabilities=tuple(str(c) for c in data.get("required_capabilities", ())),
            required_skills=tuple(str(s) for s in data.get("required_skills", ())),
            qa_requirements=tuple(str(q) for q in data.get("qa_requirements", ())),
            security_requirements=tuple(str(s) for s in data.get("security_requirements", ())),
            authentication_required=bool(data.get("authentication_required", False)),
            identity_model=str(data.get("identity_model", "none")),
            tenancy_model=str(data.get("tenancy_model", "none")),
            roles=tuple(str(r) for r in data.get("roles", ())),
            permissions=tuple(str(p) for p in data.get("permissions", ())),
            protected_routes=tuple(str(r) for r in data.get("protected_routes", ())),
            protected_api_routes=tuple(str(r) for r in data.get("protected_api_routes", ())),
            tenant_scoped_entities=tuple(str(e) for e in data.get("tenant_scoped_entities", ())),
            authorization_matrix=data.get("authorization_matrix") or {},
            created_at=dt,
        )


class ProductInitializer:
    """Initializes and validates production-style project structures prior to coding."""

    DEFAULT_WEB_STACK = {
        "framework": "Astro",
        "styling": "Tailwind CSS",
        "language": "TypeScript",
        "runtime": "Node.js",
        "bundler": "Vite (via Astro)",
        "deployment": "Cloudflare Pages / Wrangler",
    }

    REQUIRED_DIRS = (
        "docs",
        "src/components",
        "src/layouts",
        "src/pages",
        "src/styles",
        "src/lib",
        "public",
        "tests",
        "scripts",
        "config",
    )

    REQUIRED_DOCS = (
        "docs/tech_research.md",
        "docs/architecture.md",
        "docs/requirements.md",
        "docs/deployment.md",
    )

    def __init__(
        self,
        base_workspace_dir: Path | str = "workspaces",
        acquisition_service: Any = None,
    ) -> None:
        self.base_workspace_dir = Path(base_workspace_dir)
        self.acquisition_service = acquisition_service
        self.skills_adapter = SkillsShDiscoveryAdapter()
        self.docs_adapter = OfficialDocumentationAdapter()
        self.security_validator = SkillSecurityValidator()

    def resolve_workspace(self, product_id: str) -> Path:
        """Returns the isolated workspace directory for the product."""
        clean_id = product_id.strip().lower().replace(" ", "-")
        return self.base_workspace_dir / clean_id

    def conduct_technology_research(
        self,
        product_id: str,
        product_name: str,
        stack: dict[str, str],
        *,
        custom_reason: str | None = None,
    ) -> dict[str, Any]:
        """Discovers Astro, Tailwind, and TypeScript skills and official documentation.

        Enforces Web Application Technology Policy:
        - Evaluates preferred web stack: Astro, Tailwind CSS, TypeScript (strict).
        - Discovers and validates skills from skills.sh via SkillSecurityValidator.
        - Researches current official documentation.
        - Records justification if a non-standard web stack is selected.
        """
        # Discover Astro skill
        astro_skills = self.skills_adapter.search("astro", domain="frontend", limit=3)
        astro_skill_desc = "not available"
        for s in astro_skills:
            val = self.security_validator.evaluate_skill(s)
            if val.is_safe:
                astro_skill_desc = f"{s.name} ({s.skill_id} from {s.source}, rev: {s.revision or 'HEAD'}, status: validated)"
                break

        # Discover Tailwind skill
        tw_skills = self.skills_adapter.search("tailwind", domain="styling", limit=3)
        tw_skill_desc = "not available"
        for s in tw_skills:
            val = self.security_validator.evaluate_skill(s)
            if val.is_safe:
                tw_skill_desc = f"{s.name} ({s.skill_id} from {s.source}, rev: {s.revision or 'HEAD'}, status: validated)"
                break

        # Discover TypeScript skill
        ts_skills = self.skills_adapter.search("typescript", domain="frontend", limit=3)
        ts_skill_desc = "not available"
        for s in ts_skills:
            val = self.security_validator.evaluate_skill(s)
            if val.is_safe:
                ts_skill_desc = f"{s.name} ({s.skill_id} from {s.source}, rev: {s.revision or 'HEAD'}, status: validated)"
                break

        # Official Documentation Lookup
        astro_docs = self.docs_adapter.search_knowledge("astro", limit=3)
        astro_doc_refs = [f"- {d.title} ({d.source_url})" for d in astro_docs] or ["- https://docs.astro.build/"]

        tw_docs = self.docs_adapter.search_knowledge("tailwind", limit=3)
        tw_doc_refs = [f"- {d.title} ({d.source_url})" for d in tw_docs] or ["- https://tailwindcss.com/docs"]

        ts_docs = self.docs_adapter.search_knowledge("typescript", limit=3)
        ts_doc_refs = [f"- {d.title} ({d.source_url})" for d in ts_docs] or ["- https://www.typescriptlang.org/docs/"]

        cf_docs = self.docs_adapter.search_knowledge("cloudflare", limit=3)
        cf_doc_refs = [f"- {d.title} ({d.source_url})" for d in cf_docs] or ["- https://developers.cloudflare.com/pages/"]

        framework = stack.get("framework", "Astro")
        styling = stack.get("styling", "Tailwind CSS")
        language = stack.get("language", "TypeScript")

        is_standard_stack = (
            framework.lower() == "astro"
            and "tailwind" in styling.lower()
            and "typescript" in language.lower()
        )
        non_standard_justification = ""
        if not is_standard_stack:
            non_standard_justification = custom_reason or (
                f"Alternative stack selected for {product_name}: framework={framework}, "
                f"styling={styling}, language={language}. Reason: Specific product architecture requirements."
            )

        astro_version = "4.16.0" if framework.lower() == "astro" else "N/A"
        tw_version = "3.4.17" if "tailwind" in styling.lower() else "N/A"
        ts_version = "5.5.0" if "typescript" in language.lower() else "N/A"
        integration_method = (
            "Official @astrojs/tailwind integration registered in astro.config.mjs with "
            "tailwind.config.mjs content scanning and @styles/global.css entrypoint. "
            "Supports modern Astro 4.x / Tailwind 3.4+ zero-bundle architecture."
        )

        return {
            "framework": framework,
            "astro_version": astro_version,
            "astro_skill": astro_skill_desc,
            "astro_docs": astro_doc_refs,
            "styling": styling,
            "tailwind_version": tw_version,
            "tailwind_skill": tw_skill_desc,
            "tailwind_docs": tw_doc_refs,
            "integration_method": integration_method,
            "language": language,
            "typescript_version": ts_version,
            "typescript_skill": ts_skill_desc,
            "typescript_docs": ts_doc_refs,
            "cloudflare_docs": cf_doc_refs,
            "non_standard_justification": non_standard_justification,
        }

    def initialize_web_product(
        self,
        product_id: str,
        product_name: str,
        mission: str,
        *,
        tech_stack: dict[str, str] | None = None,
        architecture_overview: str | None = None,
        stack_justification: str | None = None,
        backend_runtime: str = "Cloudflare Workers / Pages Functions",
        api_routes: Sequence[str] = (),
        domain_entities: Sequence[str] = (),
        database_schema: Mapping[str, Any] | None = None,
        migrations: Sequence[str] = (),
        bindings: Mapping[str, str] | None = None,
        required_capabilities: Sequence[str] = (),
        required_skills: Sequence[str] = (),
        qa_requirements: Sequence[str] = (),
        security_requirements: Sequence[str] = (),
        authentication_required: bool = False,
        identity_model: str = "none",
        tenancy_model: str = "none",
        roles: Sequence[str] = (),
        permissions: Sequence[str] = (),
        protected_routes: Sequence[str] = (),
        protected_api_routes: Sequence[str] = (),
        tenant_scoped_entities: Sequence[str] = (),
        authorization_matrix: Mapping[str, Any] | None = None,
    ) -> ProjectStructureManifest:
        """Executes the Hard CTO Sequence:
        RESEARCH -> ARCHITECTURE -> PRODUCTION-STYLE FILE STRUCTURE -> STRUCTURE VALIDATION -> SKILL ACQUISITION -> IMPLEMENTATION.
        """
        workspace = self.resolve_workspace(product_id)
        workspace.mkdir(parents=True, exist_ok=True)

        stack = tech_stack or dict(self.DEFAULT_WEB_STACK)
        arch_summary = architecture_overview or (
            f"Production multi-tier web architecture for {product_name}. "
            f"Frontend built with {stack.get('framework', 'Astro')}, styled with {stack.get('styling', 'Tailwind CSS')}, "
            f"strongly typed with strict {stack.get('language', 'TypeScript')}. "
            f"Prepared for Cloudflare preview deployment via Wrangler."
        )

        dirs_created: list[str] = []
        files_created: list[str] = []

        # 1. Create directory structure first
        for d in self.REQUIRED_DIRS:
            dp = workspace / d
            dp.mkdir(parents=True, exist_ok=True)
            dirs_created.append(d)

        # 2. Mandatory Technology Research Artifact (Section 6)
        research = self.conduct_technology_research(
            product_id=product_id,
            product_name=product_name,
            stack=stack,
            custom_reason=stack_justification,
        )

        tech_research_md = (
            f"# Technology Research & Decision Record: {product_name}\n\n"
            f"Technology:\n{research['framework']}\n\n"
            f"Astro version:\n{research['astro_version']}\n\n"
            f"Astro skill:\n{research['astro_skill']}\n\n"
            f"Astro official documentation:\n{chr(10).join(research['astro_docs'])}\n\n"
            f"Styling:\n{research['styling']}\n\n"
            f"Tailwind version:\n{research['tailwind_version']}\n\n"
            f"Tailwind skill:\n{research['tailwind_skill']}\n\n"
            f"Tailwind official documentation:\n{chr(10).join(research['tailwind_docs'])}\n\n"
            f"Astro/Tailwind integration:\n{research['integration_method']}\n\n"
            f"TypeScript version:\n{research['typescript_version']}\n\n"
            f"TypeScript skill:\n{research['typescript_skill']}\n\n"
            f"TypeScript official documentation:\n{chr(10).join(research['typescript_docs'])}\n\n"
            f"Architecture:\n{arch_summary}\n\n"
            f"Project structure:\n"
            f"- src/components/ (Reusable, accessible UI components)\n"
            f"- src/layouts/ (Semantic HTML5 page shells and metadata)\n"
            f"- src/pages/ (File-based routes generating static output)\n"
            f"- src/styles/ (Tailwind directives and global theme)\n"
            f"- src/lib/ (Strict TypeScript types and persistent storage)\n"
            f"- public/ (Static assets and scripts)\n"
            f"- tests/ (Integration and unit test suites)\n"
            f"- scripts/ (Build and deploy automation)\n"
            f"- docs/ (Architecture, PRD, deployment, and technology research records)\n\n"
            f"Deployment target:\n"
            f"Cloudflare Pages preview deployment via Wrangler with static dist output (pages_build_output_dir = 'dist') and non-interactive capability tokens.\n"
        )
        if research.get("non_standard_justification"):
            tech_research_md += f"\nNon-standard stack justification:\n{research['non_standard_justification']}\n"

        (workspace / "docs" / "tech_research.md").write_text(tech_research_md, encoding="utf-8")
        files_created.append("docs/tech_research.md")

        # 2. Persist Architecture Documentation
        arch_md = (
            f"# Architecture Specification: {product_name}\n\n"
            f"## Mission & Overview\n{mission}\n\n"
            f"## Technology Stack\n"
            f"- **Framework**: {stack.get('framework', 'Astro')}\n"
            f"- **Styling**: {stack.get('styling', 'Tailwind CSS')}\n"
            f"- **Language**: {stack.get('language', 'TypeScript')} (Strict Mode)\n"
            f"- **Runtime**: {stack.get('runtime', 'Node.js')}\n"
            f"- **Deployment**: {stack.get('deployment', 'Cloudflare Pages')}\n\n"
            f"## Component Hierarchy & Organization\n"
            f"- `src/components/`: Reusable, accessible UI components with strict props\n"
            f"- `src/layouts/`: Common page wrappers (semantic HTML5, meta tags, responsive nav)\n"
            f"- `src/pages/`: File-based routes generating static or server-rendered output\n"
            f"- `src/styles/`: Global styles and Tailwind directives\n"
            f"- `src/lib/`: Type definitions, validation schemas, and storage abstractions\n\n"
            f"## Security & Isolation Constraints\n"
            f"- Strict Content-Security-Policy (CSP) headers\n"
            f"- Zero hardcoded API keys or external credentials\n"
            f"- Cloudflare preview deployment executed only with validated tokens via CredentialBroker\n"
        )
        (workspace / "docs" / "architecture.md").write_text(arch_md, encoding="utf-8")
        files_created.append("docs/architecture.md")

        # 3. Persist Requirements Documentation
        reqs_md = (
            f"# Product Requirements Document: {product_name}\n\n"
            f"## Target Users\nCollege students, operators, and platform evaluators seeking clean, fast productivity tools.\n\n"
            f"## Core MVP Features\n"
            f"1. Responsive modern user interface with accessible controls\n"
            f"2. Core item creation, listing, detail inspection, and status management\n"
            f"3. Category filtering, search querying, and persistent local storage\n"
            f"4. First-class loading, empty, and error states\n"
            f"5. Strict type safety and unit test coverage\n\n"
            f"## Non-Functional Requirements\n"
            f"- Fast initial paint (< 200ms)\n"
            f"- Zero runtime errors in console\n"
            f"- Clean audit score in security checks\n"
        )
        (workspace / "docs" / "requirements.md").write_text(reqs_md, encoding="utf-8")
        files_created.append("docs/requirements.md")

        # 4. Persist Deployment Documentation
        dep_md = (
            f"# Deployment Strategy: {product_name}\n\n"
            f"## Target Environments\n"
            f"- **Local Development**: Node.js runtime inside isolated workspace\n"
            f"- **Preview / Staging**: Cloudflare Pages preview via Wrangler\n"
            f"- **Production**: Separately gated behind policy approval\n\n"
            f"## Wrangler Deployment Flow\n"
            f"```bash\n"
            f"npm run build\n"
            f"npx wrangler pages deploy dist --project-name {product_id} --branch preview\n"
            f"```\n\n"
            f"## Verification Gates\n"
            f"1. HTTP 200 on preview URL\n"
            f"2. Valid Content-Type and static asset delivery\n"
            f"3. Security headers verified (CSP, X-Content-Type-Options)\n"
        )
        (workspace / "docs" / "deployment.md").write_text(dep_md, encoding="utf-8")
        files_created.append("docs/deployment.md")

        # 5. Persist Baseline Configurations
        package_json = {
            "name": product_id,
            "version": "1.0.0",
            "type": "module",
            "private": True,
            "scripts": {
                "dev": "astro dev",
                "start": "astro dev",
                "build": "astro check && astro build",
                "preview": "astro preview",
                "test": "node --test tests/*.test.js || python3 -m unittest discover tests",
            },
            "dependencies": {
                "astro": "^4.0.0",
                "@astrojs/tailwind": "^5.0.0",
                "tailwindcss": "^3.4.0",
            },
            "devDependencies": {
                "typescript": "^5.3.0",
                "@types/node": "^20.0.0",
            },
        }
        (workspace / "package.json").write_text(json.dumps(package_json, indent=2), encoding="utf-8")
        files_created.append("package.json")

        tsconfig = {
            "extends": "astro/tsconfigs/strict",
            "compilerOptions": {
                "strict": True,
                "strictNullChecks": True,
                "noImplicitAny": True,
                "target": "ES2022",
                "module": "ESNext",
                "moduleResolution": "Bundler",
                "jsx": "preserve",
                "jsxImportSource": "astro",
                "baseUrl": ".",
                "paths": {
                    "@components/*": ["src/components/*"],
                    "@layouts/*": ["src/layouts/*"],
                    "@lib/*": ["src/lib/*"],
                    "@styles/*": ["src/styles/*"],
                },
            },
            "include": ["src/**/*", "tests/**/*"],
        }
        (workspace / "tsconfig.json").write_text(json.dumps(tsconfig, indent=2), encoding="utf-8")
        files_created.append("tsconfig.json")

        astro_config = (
            "import { defineConfig } from 'astro/config';\n"
            "import tailwind from '@astrojs/tailwind';\n\n"
            "// https://astro.build/config\n"
            "export default defineConfig({\n"
            "  integrations: [tailwind()],\n"
            "  output: 'static',\n"
            "});\n"
        )
        (workspace / "astro.config.mjs").write_text(astro_config, encoding="utf-8")
        files_created.append("astro.config.mjs")

        tailwind_config = (
            "/** @type {import('tailwindcss').Config} */\n"
            "export default {\n"
            "  content: ['./src/**/*.{astro,html,js,jsx,md,mdx,svelte,ts,tsx,vue}'],\n"
            "  theme: {\n"
            "    extend: {\n"
            "      colors: {\n"
            "        primary: '#3b82f6',\n"
            "        secondary: '#0f172a',\n"
            "      },\n"
            "    },\n"
            "  },\n"
            "  plugins: [],\n"
            "};\n"
        )
        (workspace / "tailwind.config.mjs").write_text(tailwind_config, encoding="utf-8")
        files_created.append("tailwind.config.mjs")

        wrangler_toml = (
            f'name = "{product_id}"\n'
            'compatibility_date = "2024-01-01"\n'
            'pages_build_output_dir = "dist"\n'
        )
        (workspace / "wrangler.toml").write_text(wrangler_toml, encoding="utf-8")
        files_created.append("wrangler.toml")

        gitignore = (
            "node_modules/\n"
            "dist/\n"
            ".astro/\n"
            ".env*\n"
            "!.env.example\n"
            "*.log\n"
            ".DS_Store\n"
        )
        (workspace / ".gitignore").write_text(gitignore, encoding="utf-8")
        files_created.append(".gitignore")

        readme = (
            f"# {product_name}\n\n"
            f"{mission}\n\n"
            f"## Architecture & Design\n"
            f"See [`docs/architecture.md`](docs/architecture.md) for architectural details.\n"
            f"See [`docs/requirements.md`](docs/requirements.md) for product requirements.\n"
            f"See [`docs/deployment.md`](docs/deployment.md) for deployment guidelines.\n"
        )
        (workspace / "README.md").write_text(readme, encoding="utf-8")
        files_created.append("README.md")

        if authentication_required:
            roles_str = ", ".join(roles) if roles else "owner, admin, member"
            matrix_lines = []
            for perm, allowed in (authorization_matrix or {}).items():
                matrix_lines.append(f"| {perm} | {', '.join(allowed)} |")
            matrix_table = "\n".join(matrix_lines) if matrix_lines else "| All | owner, admin |"

            sec_md = (
                f"# Security Specification: {product_name}\n\n"
                f"## 1. Identity & Authentication Architecture\n"
                f"- **Model**: {identity_model}\n"
                f"- **Password Hashing**: Client-salted SHA-256 via Web Crypto API (Cloudflare Workers compatible)\n"
                f"- **Credential Protection**: Zero plaintext storage, constant-time comparisons\n\n"
                f"## 2. Session Management Architecture\n"
                f"- **Strategy**: Server-managed stateful sessions with HttpOnly secure cookies\n"
                f"- **Session Token**: 256-bit cryptographically secure random token, stored as SHA-256 hash in D1 `sessions` table\n"
                f"- **Lifecycle**: Expiration enforcement, explicit server-side revocation on logout\n"
                f"- **Storage**: Zero sensitive tokens in localStorage or client-side JavaScript\n\n"
                f"## 3. Multi-Tenant Architecture & Boundary Isolation\n"
                f"- **Model**: {tenancy_model}\n"
                f"- **Tenant Resolution**: Derived exclusively from authenticated user session and `memberships` table\n"
                f"- **Row-Level Enforcement**: Server-side parameterized queries (`WHERE organization_id = ?`)\n"
                f"- **Client Input Rule**: Never trust client-supplied tenant_id or user_id\n\n"
                f"## 4. Role-Based Access Control (RBAC)\n"
                f"- **Roles**: {roles_str}\n"
                f"- **Authorization Matrix**:\n\n"
                f"| Operation / Permission | Permitted Roles |\n"
                f"|---|---|\n"
                f"{matrix_table}\n\n"
                f"## 5. API Security & Protected Endpoints\n"
                f"- **Protected Routes**: {', '.join(protected_api_routes)}\n"
                f"- **Server Context**: `getAuthenticatedContext(context, {{ requireAuth, requiredRole }})` verifies session and tenant membership before executing any database operation\n"
                f"- **Failure Modes**: 401 Unauthorized for missing/invalid sessions; 403 Forbidden for insufficient role or cross-tenant access; 404 Not Found for non-existent records within tenant\n\n"
                f"## 6. Threat Model & Mitigation\n"
                f"- **Cross-Tenant Leakage**: Prevented via server-enforced tenant predicates on all SELECT/UPDATE/DELETE queries\n"
                f"- **IDOR (Insecure Direct Object References)**: Impossible because queries scope by `WHERE id = ? AND organization_id = ?`\n"
                f"- **Credential Leaks**: Redacted in logs, never returned in API payloads\n"
            )
            (workspace / "docs" / "security.md").write_text(sec_md, encoding="utf-8")
            files_created.append("docs/security.md")

        # 6. Validate Structure
        validation_ok = self.validate_structure(workspace)

        manifest = ProjectStructureManifest(
            product_id=product_id,
            product_name=product_name,
            workspace_dir=str(workspace),
            tech_stack=stack,
            architecture_overview=arch_summary,
            directories_created=tuple(sorted(dirs_created)),
            files_created=tuple(sorted(files_created)),
            validation_passed=validation_ok,
            backend_runtime=backend_runtime,
            api_routes=tuple(sorted(api_routes)),
            domain_entities=tuple(sorted(domain_entities)),
            database_schema=dict(database_schema or {}),
            migrations=tuple(sorted(migrations)),
            bindings=dict(bindings or {}),
            required_capabilities=tuple(sorted(required_capabilities)),
            required_skills=tuple(sorted(required_skills)),
            qa_requirements=tuple(sorted(qa_requirements)),
            security_requirements=tuple(sorted(security_requirements)),
            authentication_required=authentication_required,
            identity_model=identity_model,
            tenancy_model=tenancy_model,
            roles=tuple(sorted(roles)),
            permissions=tuple(sorted(permissions)),
            protected_routes=tuple(sorted(protected_routes)),
            protected_api_routes=tuple(sorted(protected_api_routes)),
            tenant_scoped_entities=tuple(sorted(tenant_scoped_entities)),
            authorization_matrix=dict(authorization_matrix or {}),
        )

        manifest_path = workspace / ".project_manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2), encoding="utf-8")
        return manifest

    def validate_research_artifact(self, workspace_path: Path | str) -> bool:
        """Validates that docs/tech_research.md exists and contains all mandatory Section 6 fields."""
        ws = Path(workspace_path)
        research_path = ws / "docs" / "tech_research.md"
        if not research_path.is_file() or research_path.stat().st_size < 50:
            logger.warning("Research artifact validation failed: missing or empty %s", research_path)
            return False

        content = research_path.read_text(encoding="utf-8")
        required_sections = (
            "Technology:",
            "Astro version:",
            "Astro skill:",
            "Astro official documentation:",
            "Styling:",
            "Tailwind version:",
            "Tailwind skill:",
            "Tailwind official documentation:",
            "Astro/Tailwind integration:",
            "TypeScript version:",
            "TypeScript skill:",
            "TypeScript official documentation:",
            "Architecture:",
            "Project structure:",
            "Deployment target:",
        )
        for sec in required_sections:
            if sec not in content:
                logger.warning("Research artifact validation failed: missing required section '%s'", sec)
                return False

        return True

    def validate_structure(self, workspace_path: Path | str) -> bool:
        """Validates that all required directories, docs, research artifacts, and configs exist."""
        ws = Path(workspace_path)
        if not ws.exists() or not ws.is_dir():
            return False

        for d in self.REQUIRED_DIRS:
            if not (ws / d).is_dir():
                logger.warning("Validation failed: missing directory %s in %s", d, ws)
                return False

        for f in self.REQUIRED_DOCS:
            doc_p = ws / f
            if not doc_p.is_file() or doc_p.stat().st_size < 20:
                logger.warning("Validation failed: missing or empty document %s in %s", f, ws)
                return False

        if not self.validate_research_artifact(ws):
            return False

        for cfg in ("package.json", "tsconfig.json", "astro.config.mjs", "wrangler.toml"):
            cfg_p = ws / cfg
            if not cfg_p.is_file():
                logger.warning("Validation failed: missing config %s in %s", cfg, ws)
                return False

        return True
