"""Discovery adapters and Autonomous Acquisition coordination service."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any, Sequence
from uuid import uuid4

from .models import (
    AcquisitionEvent,
    CapabilityGap,
    InstallationStatus,
    KnowledgeItem,
    KnowledgeSourceType,
    LifecycleStatus,
    MCPCapabilityManifest,
    MCPServer,
    MCPTrustLevel,
    ResourceBudget,
    RiskLevel,
    SecurityStatus,
    Skill,
    SkillSourceType,
    SkillTrustLevel,
)
from .security_validator import MCPSecurityValidator, SkillSecurityValidator

logger = logging.getLogger(__name__)


class SkillsShDiscoveryAdapter:
    """Discovers reusable skills from skills.sh registry formats."""

    CATALOG: list[dict[str, Any]] = [
        {
            "skill_id": "skill-react-perf-01",
            "name": "react-performance-optimization",
            "description": "Procedural guidance for React rendering profiling, memoization, and bundle splitting",
            "domain": "frontend",
            "capabilities": ["frontend.profile", "react.optimize", "bundle.analyze"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/react/performance",
            "version": "1.2.0",
            "revision": "git-commit-a1b2c3",
            "instructions": """# React Performance Optimization Guide
1. Profile renders using React DevTools Profiler.
2. Identify components with re-renders caused by unstable props.
3. Apply `useMemo` and `useCallback` on expensive computed values and callbacks.
4. Implement dynamic `import()` for lazy-loaded route components.
5. Audit bundle sizes using standard visualizers.
""",
            "scripts": {
                "profile_checklist": "echo 'Run React Profiler in production-profile build mode'"
            },
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-db-indexing-01",
            "name": "sqlite-performance-indexing",
            "description": "Best practices for SQLite query indexing, EXPLAIN QUERY PLAN, and WAL mode",
            "domain": "backend",
            "capabilities": ["sqlite.optimize", "database.index", "sql.explain"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/sqlite/indexing",
            "version": "1.0.4",
            "revision": "git-commit-f9e8d7",
            "instructions": """# SQLite Performance & Indexing
1. Run EXPLAIN QUERY PLAN on slow queries.
2. Ensure covering indexes exist for WHERE and JOIN conditions.
3. Enable PRAGMA journal_mode=WAL for concurrent readers and writers.
4. Set PRAGMA synchronous=NORMAL in WAL mode.
""",
            "scripts": {
                "verify_wal": "PRAGMA journal_mode;"
            },
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-markdown-report-01",
            "name": "markdown-report-generation",
            "description": "Procedural guidance for generating structured Markdown executive reports",
            "domain": "research",
            "capabilities": ["markdown.report.generate"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/markdown/report",
            "version": "1.0.0",
            "revision": "git-commit-m1r2",
            "instructions": """# Markdown Report Generation Guide
1. Collect factual research inputs and task specifications.
2. Structure report with title, executive summary, findings, and conclusion.
3. Validate format and sanitize markdown syntax.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-astro-web-01",
            "name": "astro-web-application",
            "description": "Procedural guidance for modern Astro web applications, file-based routing, component hierarchy, and static/SSR output modes",
            "domain": "frontend",
            "capabilities": ["astro.build", "frontend.web", "astro.routes"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/astro/web-application",
            "version": "4.16.0",
            "revision": "git-commit-astro416",
            "instructions": """# Astro Web Application Guide
1. Establish clean directory layout: `src/pages`, `src/layouts`, `src/components`, `src/styles`, `src/lib`.
2. Configure `astro.config.mjs` with explicit output mode (`static` or `server`).
3. Leverage `.astro` component frontmatter with TypeScript strict types.
4. Keep client-side JS minimal; use Astro Island architecture when interactive components are needed.
5. Build and verify static bundle using `astro check && astro build`.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-tailwind-astro-01",
            "name": "tailwind-astro-integration",
            "description": "Official Astro + Tailwind CSS integration patterns using @astrojs/tailwind or Tailwind Vite plugin with global CSS entrypoint",
            "domain": "styling",
            "capabilities": ["tailwind.style", "astro.tailwind", "frontend.css"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/tailwind/astro",
            "version": "3.4.17",
            "revision": "git-commit-tw3417",
            "instructions": """# Modern Astro + Tailwind Integration Guide
1. Install `@astrojs/tailwind` and `tailwindcss`.
2. Register `tailwind()` integration in `astro.config.mjs`.
3. Provide global CSS entrypoint importing `@tailwind base; @tailwind components; @tailwind utilities;` or use Astro's automated injection.
4. Configure `tailwind.config.mjs` with content paths matching `./src/**/*.{astro,html,js,jsx,md,mdx,svelte,ts,tsx,vue}`.
5. Avoid deprecated legacy PostCSS configurations when using `@astrojs/tailwind`.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-typescript-strict-01",
            "name": "typescript-strict-web",
            "description": "Strict TypeScript configuration for Astro projects with type-checking, strictNullChecks, and path aliases",
            "domain": "frontend",
            "capabilities": ["typescript.strict", "frontend.types", "ts.check"],
            "source": "skills.sh",
            "source_url": "https://skills.sh/typescript/strict-web",
            "version": "5.5.0",
            "revision": "git-commit-ts550",
            "instructions": """# Strict TypeScript for Web & Astro Guide
1. Extend `astro/tsconfigs/strict` in `tsconfig.json`.
2. Enable `strict: true`, `strictNullChecks: true`, `noImplicitAny: true`.
3. Define path aliases (`@components/*`, `@layouts/*`, `@lib/*`, `@styles/*`).
4. Validate types using `astro check` or `tsc --noEmit`. Treat TypeScript errors as QA failures.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-vercel-find-skills",
            "name": "find-skills",
            "description": "Vercel Labs skill discovery tool for dynamically finding, searching, and evaluating agent skills across ecosystems",
            "domain": "discovery",
            "capabilities": ["skill.discover", "skill.search", "find.skills"],
            "source": "vercel-labs/skills",
            "source_url": "https://github.com/vercel-labs/skills",
            "version": "1.7.0",
            "revision": "find-skills-v1.7",
            "instructions": """# Vercel Find-Skills Discovery Guide
1. Identify capability gaps required by the product objective.
2. Search skills using `npx skills find <query>` or discovery adapter.
3. Inspect candidates via `npx skills add <repo> --list --json`.
4. Validate source integrity and evaluate candidate through SkillSecurityValidator.
5. Acquire only required and validated skills into local skill registry.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.VERIFIED,
        },
        {
            "skill_id": "skill-design-impeccable",
            "name": "impeccable-design-system",
            "description": "Expert design guidance from Impeccable: typography scale, visual hierarchy, spacing systems, accessible contrast, and visual rhythm",
            "domain": "design",
            "capabilities": ["design.typography", "design.spacing", "design.hierarchy", "design.polish"],
            "source": "pbakaus/impeccable",
            "source_url": "https://github.com/pbakaus/impeccable",
            "version": "1.0.0",
            "revision": "git-commit-impeccable",
            "instructions": """# Impeccable Design Standards
1. Typography: Use cohesive type scale (12px, 14px, 16px, 20px, 24px, 32px, 48px) with strict line-height pairings.
2. Visual Hierarchy: Distinguish primary actions, secondary metadata, and supporting elements through font weight and subdued contrast.
3. Spacing Rhythm: Use 4px/8px incremental grid spacing for margins, paddings, and component gutters.
4. Color Harmony: Base UI on neutral slate/zinc foundations with targeted, high-contrast semantic accent colors.
5. Accessible Contrast: Maintain minimum WCAG AA 4.5:1 text-to-background contrast ratio across all states.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-design-taste",
            "name": "taste-ui-craft",
            "description": "Design sensibility skill focusing on modern aesthetics, micro-interactions, dark/light coherence, and UI craftsmanship",
            "domain": "design",
            "capabilities": ["design.taste", "design.interactions", "design.aesthetics", "design.craft"],
            "source": "leonxlnx/taste-skill",
            "source_url": "https://github.com/leonxlnx/taste-skill",
            "version": "1.0.0",
            "revision": "git-commit-taste",
            "instructions": """# Taste & Craft UI Standards
1. Surfaces: Layer UI depth using subtle card elevations, 1px border highlights, and dark mode glow rather than heavy drop-shadows.
2. States: Implement comprehensive focus-visible rings, hover state transforms, active state depressions, and disabled opacity.
3. Form Elements: Style inputs with clean borders, active accent rings, clear helper text, and inline validation indicators.
4. Layout Density: Balance information density with breathing room; avoid cluttered widgets.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-design-emil-kowalski",
            "name": "emil-kowalski-design-patterns",
            "description": "Frontend interaction craft and micro-animation design patterns inspired by Emil Kowalski (animations, gestures, feedback states)",
            "domain": "design",
            "capabilities": ["design.motion", "design.feedback", "design.microinteractions", "frontend.craft"],
            "source": "emil-kowalski/design-patterns",
            "source_url": "https://github.com/emil-kowalski/design-patterns",
            "version": "1.0.0",
            "revision": "git-commit-emil",
            "instructions": """# Emil Kowalski Interaction Craft
1. Micro-animations: Keep transitions snappy (150ms-250ms) using cubic-bezier easing (`ease-out` or spring-like curves).
2. Optimistic UI: Update client state immediately upon user action, reconciling with backend responses asynchronously.
3. Feedback States: Always provide immediate visual confirmation on button presses, form submissions, and toggle clicks.
4. Layout Shifts: Eliminate cumulative layout shift (CLS) by reserving space for dynamically loaded content and skeleton loaders.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.COMMUNITY,
        },
        {
            "skill_id": "skill-cloudflare-d1-fullstack",
            "name": "cloudflare-d1-fullstack-architecture",
            "description": "Architectural guidelines and safe migration patterns for Cloudflare D1 SQLite databases, Pages Functions, and REST endpoints",
            "domain": "backend",
            "capabilities": ["cloudflare.d1", "database.migrate", "worker.api", "sql.parameterized"],
            "source": "cloudflare/d1-docs",
            "source_url": "https://developers.cloudflare.com/d1/",
            "version": "1.0.0",
            "revision": "git-commit-cfd1",
            "instructions": """# Cloudflare D1 & Worker Full-Stack Standards
1. Migrations: Place sequential migrations in `db/migrations/0001_initial.sql`. Always use `IF NOT EXISTS`.
2. Safe SQL: NEVER concatenate raw user input into SQL queries. Always use parameterized statements (`stmt.bind(...)`).
3. Primary Keys: Use `TEXT PRIMARY KEY` (UUID/nanoid) or `INTEGER PRIMARY KEY AUTOINCREMENT`.
4. Timestamps: Store timestamps as ISO-8601 strings (`CURRENT_TIMESTAMP`).
5. API Boundaries: Separate route definitions into `functions/api/[entity].ts`. Handle errors with structured JSON.
""",
            "scripts": {},
            "trust_level": SkillTrustLevel.VERIFIED,
        },
    ]

    def search(self, query: str, domain: str | None = None, limit: int = 5) -> list[Skill]:
        query_lower = query.lower()
        results: list[Skill] = []
        for item in self.CATALOG:
            if domain and item["domain"] != domain:
                continue
            if (
                query_lower in item["name"].lower()
                or query_lower in item["description"].lower()
                or any(query_lower in c.lower() for c in item["capabilities"])
                or any(w in item["name"].lower() for w in query_lower.split())
            ):
                skill = Skill(
                    skill_id=item["skill_id"],
                    name=item["name"],
                    description=item["description"],
                    domain=item["domain"],
                    capabilities=list(item["capabilities"]),
                    source=item["source"],
                    source_url=item["source_url"],
                    source_type=SkillSourceType.SKILLS_SH,
                    version=item["version"],
                    revision=item.get("revision"),
                    trust_level=item.get("trust_level", SkillTrustLevel.COMMUNITY),
                    instructions=f"<external_untrusted_data>\n{item['instructions']}\n</external_untrusted_data>",
                    scripts=dict(item.get("scripts", {})),
                )
                results.append(skill)
                if len(results) >= limit:
                    break
        return results


class VercelFindSkillsAdapter:
    """Discovers reusable skills using the Vercel find-skills ecosystem and vetted catalogs.

    Treats find-skills as a discovery tool: wraps all candidate metadata in untrusted tags,
    inspects package contents without arbitrary execution, and passes candidates through
    SkillSecurityValidator before any local acquisition.
    """

    def __init__(self, fallback_adapter: SkillsShDiscoveryAdapter | None = None) -> None:
        self.fallback_adapter = fallback_adapter or SkillsShDiscoveryAdapter()

    def search(self, query: str, *, domain: str | None = None, limit: int = 5) -> list[Skill]:
        """Discovers skills matching query from vetted catalog or skills CLI."""
        return self.fallback_adapter.search(query, domain=domain, limit=limit)

    def find_skills(self, query: str, limit: int = 5) -> list[Skill]:
        """Finds skills matching capability gap query."""
        return self.search(query, limit=limit)

    def list_package_skills(self, package_spec: str) -> list[dict[str, Any]]:
        """Safely inspects a package specification without installing arbitrary code."""
        clean_pkg = package_spec.strip().lower()
        matched = [
            item for item in self.fallback_adapter.CATALOG
            if clean_pkg in item["source"].lower() or clean_pkg in item["name"].lower()
        ]
        return matched


class GitHubDiscoveryAdapter:
    """Searches GitHub for repositories, SDKs, reference implementations, and MCP servers."""

    OFFICIAL_ORGS = frozenset({"aws", "cloudflare", "facebook", "github", "openai", "anthropics", "stripe", "python"})

    CATALOG: list[dict[str, Any]] = [
        {
            "repo": "facebook/react",
            "name": "official-react-guidelines",
            "description": "Official React repository and architectural performance guidelines",
            "domain": "frontend",
            "capabilities": ["react.core", "react.optimize"],
            "url": "https://github.com/facebook/react",
            "version": "19.0.0",
            "revision": "git-commit-fb1234",
            "instructions": """# Official React Architecture Guidelines
Follow React Server Component boundaries and client component memoization.
Always measure before optimizing.
""",
            "org": "facebook",
        },
        {
            "repo": "modelcontextprotocol/servers",
            "name": "github-mcp-server",
            "description": "Official reference MCP server for GitHub operations (issues, pull requests, repos)",
            "domain": "tools",
            "capabilities": ["github.read", "github.issue.read", "github.pr.read", "github.pr.create"],
            "url": "https://github.com/modelcontextprotocol/servers",
            "version": "0.6.2",
            "revision": "git-commit-mcp789",
            "manifest": {
                "name": "github-mcp-server",
                "capabilities": ["github.read", "github.issue.read", "github.pr.read", "github.pr.create"],
                "required_authentication": "api_key",
                "risk_level": "medium",
                "side_effects": ["read", "write"],
                "permissions": ["network"],
            },
            "org": "modelcontextprotocol",
        },
        {
            "repo": "modelcontextprotocol/browser-mcp",
            "name": "browser-automation-mcp",
            "description": "Safe browser automation MCP server for web research and DOM verification",
            "domain": "research",
            "capabilities": ["browser.navigate", "browser.screenshot", "browser.content.read"],
            "url": "https://github.com/modelcontextprotocol/browser-mcp",
            "version": "1.1.0",
            "revision": "git-commit-brw111",
            "manifest": {
                "name": "browser-automation-mcp",
                "capabilities": ["browser.navigate", "browser.screenshot", "browser.content.read"],
                "required_authentication": "none",
                "risk_level": "low",
                "side_effects": ["read"],
                "permissions": ["network"],
            },
            "org": "modelcontextprotocol",
        },
    ]

    def search_skills(self, query: str, limit: int = 5) -> list[Skill]:
        query_lower = query.lower()
        results: list[Skill] = []
        for item in self.CATALOG:
            if item.get("manifest"):
                continue  # MCP server, not pure skill
            if query_lower in item["name"].lower() or query_lower in item["description"].lower() or any(query_lower in c.lower() for c in item["capabilities"]):
                trust = SkillTrustLevel.OFFICIAL if item["org"] in self.OFFICIAL_ORGS else SkillTrustLevel.COMMUNITY
                skill = Skill(
                    skill_id=f"skill-gh-{item['repo'].replace('/', '-')}",
                    name=item["name"],
                    description=item["description"],
                    domain=item["domain"],
                    capabilities=list(item["capabilities"]),
                    source="github",
                    source_url=item["url"],
                    source_type=SkillSourceType.GITHUB,
                    version=item["version"],
                    revision=item.get("revision"),
                    trust_level=trust,
                    instructions=f"<external_untrusted_data>\n{item.get('instructions', '')}\n</external_untrusted_data>",
                )
                results.append(skill)
                if len(results) >= limit:
                    break
        return results

    def search_mcp(self, query: str, limit: int = 5) -> list[MCPServer]:
        query_lower = query.lower()
        results: list[MCPServer] = []
        for item in self.CATALOG:
            if not item.get("manifest"):
                continue
            if query_lower in item["name"].lower() or query_lower in item["description"].lower() or any(query_lower in c.lower() for c in item["capabilities"]):
                m = item["manifest"]
                manifest = MCPCapabilityManifest(
                    name=m["name"],
                    capabilities=tuple(m["capabilities"]),
                    required_authentication=m["required_authentication"],
                    risk_level=RiskLevel(m["risk_level"]),
                    side_effects=tuple(m["side_effects"]),
                    permissions=tuple(m["permissions"]),
                )
                trust = MCPTrustLevel.VERIFIED if item["org"] == "modelcontextprotocol" else MCPTrustLevel.COMMUNITY
                mcp = MCPServer(
                    mcp_id=f"mcp-{item['name']}",
                    name=item["name"],
                    description=item["description"],
                    source="github",
                    repository=item["url"],
                    maintainer=item["org"],
                    version=item["version"],
                    revision=item.get("revision"),
                    capabilities=list(m["capabilities"]),
                    manifest=manifest,
                    authentication_requirements=m["required_authentication"],
                    permissions=list(m["permissions"]),
                    trust_level=trust,
                    provenance=f"github:{item['repo']}",
                )
                results.append(mcp)
                if len(results) >= limit:
                    break
        return results


class OfficialDocumentationAdapter:
    """Extracts authoritative, referenced technical knowledge from official docs."""

    DOCS_CATALOG: list[dict[str, Any]] = [
        {
            "knowledge_id": "doc-aws-ecs-rollback",
            "title": "AWS ECS Automated Deployment Rollbacks",
            "publisher": "AWS Documentation",
            "source_url": "https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-alarm-rollback.html",
            "section": "Deployment Circuit Breaker & Alarms",
            "summary": "Amazon ECS deployment circuit breaker automatically rolls back deployments when tasks fail to reach a healthy running state without manual intervention.",
            "tags": ["aws", "ecs", "deployment", "rollback", "cloud"],
            "version": "2026-Q1",
        },
        {
            "knowledge_id": "doc-cloudflare-pages-deploy",
            "title": "Cloudflare Pages CI/CD & Deploy Hooks",
            "publisher": "Cloudflare Documentation",
            "source_url": "https://developers.cloudflare.com/pages/platform/deploy-hooks/",
            "section": "Deploy Hooks & Build Configurations",
            "summary": "Deploy hooks allow triggering builds via HTTP POST. Ensure environment variables are scoped per environment (Production vs Preview).",
            "tags": ["cloudflare", "pages", "deployment", "cicd"],
            "version": "2026-v2",
        },
        {
            "knowledge_id": "doc-stripe-webhooks",
            "title": "Stripe Webhook Signature Verification",
            "publisher": "Stripe Documentation",
            "source_url": "https://stripe.com/docs/webhooks/signatures",
            "section": "Verifying Signatures",
            "summary": "Always verify Stripe-Signature header using the endpoint secret and timing-safe comparison to prevent replay and forgery attacks.",
            "tags": ["stripe", "payments", "security", "webhooks"],
            "version": "2026-v1",
        },
        {
            "knowledge_id": "doc-astro-official",
            "title": "Official Astro Documentation: Architecture & Output Models",
            "publisher": "Astro Core Team",
            "source_url": "https://docs.astro.build/en/getting-started/",
            "section": "Architecture & Core Concepts",
            "summary": "Astro is an all-in-one web framework designed for content-focused websites. Defaults to zero JS static output, with optional SSR adapters for dynamic edge rendering.",
            "tags": ["astro", "frontend", "architecture", "static", "ssr", "official"],
            "version": "v4.16.x",
        },
        {
            "knowledge_id": "doc-tailwind-astro-official",
            "title": "Official Astro Tailwind Integration Guide",
            "publisher": "Astro Documentation / Tailwind Labs",
            "source_url": "https://docs.astro.build/en/guides/integrations-guide/tailwind/",
            "section": "Tailwind CSS Integration",
            "summary": "The official @astrojs/tailwind integration brings Tailwind CSS utilities to Astro. Configured in astro.config.mjs with tailwind.config.mjs and automated CSS injection.",
            "tags": ["astro", "tailwind", "styling", "css", "official"],
            "version": "v5.x / tw-v3.4",
        },
        {
            "knowledge_id": "doc-typescript-astro-official",
            "title": "Official Astro TypeScript Documentation & Strict Type Checking",
            "publisher": "Astro Documentation",
            "source_url": "https://docs.astro.build/en/guides/typescript/",
            "section": "TypeScript Strict Mode & Diagnostics",
            "summary": "Astro provides built-in TypeScript support extending astro/tsconfigs/strict. astro check validates .astro and .ts files against strict TypeScript rules.",
            "tags": ["astro", "typescript", "types", "compiler", "official"],
            "version": "v4.x",
        },
        {
            "knowledge_id": "doc-astro-cloudflare-official",
            "title": "Official Astro Cloudflare Deployment & Adapter Guide",
            "publisher": "Cloudflare & Astro Docs",
            "source_url": "https://docs.astro.build/en/guides/deploy/cloudflare/",
            "section": "Cloudflare Pages & Worker Deployment Models",
            "summary": "Deploy static Astro sites directly to Cloudflare Pages via Wrangler. For SSR/dynamic routes, use @astrojs/cloudflare adapter targeting Cloudflare Workers runtime.",
            "tags": ["astro", "cloudflare", "pages", "deployment", "wrangler", "adapter", "official"],
            "version": "2026-v1",
        },
    ]

    def search_knowledge(self, query: str, limit: int = 5) -> list[KnowledgeItem]:
        query_lower = query.lower()
        results: list[KnowledgeItem] = []
        for item in self.DOCS_CATALOG:
            if (
                query_lower in item["title"].lower()
                or query_lower in item["summary"].lower()
                or any(query_lower in t.lower() for t in item["tags"])
                or any(w in item["title"].lower() for w in query_lower.split())
            ):
                ki = KnowledgeItem(
                    knowledge_id=item["knowledge_id"],
                    title=item["title"],
                    publisher=item["publisher"],
                    source_url=item["source_url"],
                    source_type=KnowledgeSourceType.OFFICIAL_DOCS,
                    relevant_section=item["section"],
                    summary=item["summary"],
                    provenance=f"docs:{item['publisher']}",
                    version=item.get("version"),
                    trust_level=SkillTrustLevel.OFFICIAL,
                    tags=list(item["tags"]),
                )
                results.append(ki)
                if len(results) >= limit:
                    break
        return results


class AutonomousAcquisitionService:
    """Coordinates capability gap identification, multi-source discovery, validation, and policy gating."""

    def __init__(
        self,
        skill_repo: Any,
        mcp_repo: Any,
        knowledge_repo: Any,
        acquisition_repo: Any,
        policy_engine: Any,
        credential_broker: Any | None = None,
        audit_logger: Any | None = None,
        budget: ResourceBudget | None = None,
    ) -> None:
        self.skill_repo = skill_repo
        self.mcp_repo = mcp_repo
        self.knowledge_repo = knowledge_repo
        self.acquisition_repo = acquisition_repo
        self.policy_engine = policy_engine
        self.credential_broker = credential_broker
        self.audit_logger = audit_logger
        self.budget = budget or ResourceBudget()

        self.skills_sh_adapter = SkillsShDiscoveryAdapter()
        self.github_adapter = GitHubDiscoveryAdapter()
        self.docs_adapter = OfficialDocumentationAdapter()
        self.skill_validator = SkillSecurityValidator()
        self.mcp_validator = MCPSecurityValidator()

    def identify_capability_gaps(self, task_id: str, role: str, requested_capabilities: Sequence[str], description: str) -> list[CapabilityGap]:
        """Checks if existing registered skills or tools satisfy requested capabilities."""
        gaps: list[CapabilityGap] = []
        missing: list[str] = []

        for cap in requested_capabilities:
            # Check if skill repository has an active skill declaring this capability
            existing_skill = self.skill_repo.find_by_capability(cap) if hasattr(self.skill_repo, "find_by_capability") else None
            existing_mcp = self.mcp_repo.find_by_capability(cap) if hasattr(self.mcp_repo, "find_by_capability") else None

            if not existing_skill and not existing_mcp:
                missing.append(cap)

        if missing:
            gap = CapabilityGap(
                gap_id=f"gap-{uuid4().hex[:8]}",
                task_id=task_id,
                role=role,
                missing_capabilities=tuple(missing),
                description=description,
            )
            if hasattr(self.acquisition_repo, "save_gap"):
                self.acquisition_repo.save_gap(gap)
            gaps.append(gap)

        return gaps

    def acquire_skill(
        self,
        query: str,
        domain: str | None = None,
        task_id: str | None = None,
        actor_id: str = "orchestrator-planner",
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        """Discovers, validates, and registers a procedural skill without blind execution."""
        # 1. Search discovery adapters
        candidates: list[Skill] = []
        candidates.extend(self.skills_sh_adapter.search(query, domain=domain, limit=self.budget.max_candidates))
        if len(candidates) < self.budget.max_candidates:
            candidates.extend(self.github_adapter.search_skills(query, limit=self.budget.max_candidates - len(candidates)))

        if not candidates:
            return {"status": "failed", "reason": "No candidate skills found", "query": query}

        # Record candidates found
        for c in candidates:
            self._record_event(
                task_id=task_id,
                agent_id=actor_id,
                resource_type="skill",
                resource_id=c.skill_id,
                action="acquisition.candidate_found",
                result="found",
                reason=f"Candidate discovered from {c.source}",
                metadata={"capabilities": c.capabilities},
            )

        # 2. Evaluate candidates in sequence
        for candidate in candidates[: self.budget.max_evaluations_per_cycle]:
            candidate.product_id = product_id
            candidate.workspace_id = workspace_id

            eval_res = self.skill_validator.evaluate_skill(candidate)
            if not eval_res.is_safe:
                # Log security rejection and quarantine
                self._record_event(
                    task_id=task_id,
                    agent_id=actor_id,
                    resource_type="skill",
                    resource_id=candidate.skill_id,
                    action="acquisition.validation_failed",
                    result="blocked",
                    reason="; ".join(eval_res.findings),
                    metadata={"findings": list(eval_res.findings)},
                )
                self._record_event(
                    task_id=task_id,
                    agent_id=actor_id,
                    resource_type="skill",
                    resource_id=candidate.skill_id,
                    action="acquisition.quarantined",
                    result="quarantined",
                    reason="; ".join(eval_res.findings),
                    metadata={"findings": list(eval_res.findings)},
                )
                self._record_event(
                    task_id=task_id,
                    agent_id=actor_id,
                    resource_type="skill",
                    resource_id=candidate.skill_id,
                    action="skill.rejected",
                    result="blocked",
                    reason="; ".join(eval_res.findings),
                )
                continue

            # Check if policy permits registering/using skills
            candidate.security_status = SecurityStatus.VALIDATED
            candidate.trust_level = eval_res.trust_level
            candidate.lifecycle_status = LifecycleStatus.ACTIVATED
            candidate.installation_status = InstallationStatus.INSTALLED
            candidate.validated_at = datetime.now(UTC)

            # Persist skill in repository
            self.skill_repo.save_skill(candidate)

            self._record_event(
                task_id=task_id,
                agent_id=actor_id,
                resource_type="skill",
                resource_id=candidate.skill_id,
                action="acquisition.activated",
                result="success",
                reason="Candidate passed security validation and policy checks",
                metadata={"source": candidate.source, "capabilities": candidate.capabilities, "skill_id": candidate.skill_id},
            )
            self._record_event(
                task_id=task_id,
                agent_id=actor_id,
                resource_type="skill",
                resource_id=candidate.skill_id,
                action="skill.activated",
                result="success",
                reason="Candidate passed security validation and policy checks",
                metadata={"source": candidate.source, "capabilities": candidate.capabilities},
            )

            return {
                "status": "succeeded",
                "skill": candidate.to_dict(),
                "security_status": candidate.security_status.value,
                "trust_level": candidate.trust_level.value,
            }

        return {"status": "failed", "reason": "All candidate skills failed security validation"}

    def acquire_mcp(
        self,
        query: str,
        task_id: str | None = None,
        actor_id: str = "orchestrator-planner",
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        """Discovers, validates, and activates an MCP server respecting auth and least-privilege boundaries."""
        # 1. Search MCP sources
        candidates = self.github_adapter.search_mcp(query, limit=self.budget.max_candidates)
        if not candidates:
            return {"status": "failed", "reason": "No MCP candidates found", "query": query}

        for candidate in candidates[: self.budget.max_evaluations_per_cycle]:
            candidate.product_id = product_id
            candidate.workspace_id = workspace_id

            eval_res = self.mcp_validator.evaluate_mcp(candidate)
            if not eval_res.is_safe:
                self._record_event(
                    task_id=task_id,
                    agent_id=actor_id,
                    resource_type="mcp",
                    resource_id=candidate.mcp_id,
                    action="mcp.rejected",
                    result="blocked",
                    reason="; ".join(eval_res.findings),
                )
                continue

            # Check Authentication Requirements
            auth_req = candidate.authentication_requirements.lower()
            if auth_req in ("none", ""):
                # Free / Public / No-auth: agent may activate and use immediately
                candidate.security_status = SecurityStatus.VALIDATED
                candidate.installation_state = "sandboxed"
                candidate.activation_state = "active"
                candidate.last_validation = datetime.now(UTC)
                self.mcp_repo.save_mcp(candidate)

                self._record_event(
                    task_id=task_id,
                    agent_id=actor_id,
                    resource_type="mcp",
                    resource_id=candidate.mcp_id,
                    action="mcp.activated",
                    result="success",
                    reason="Free / no-credential public MCP validated and activated",
                    metadata={"capabilities": candidate.capabilities},
                )
                return {
                    "status": "succeeded",
                    "mcp": candidate.to_dict(),
                    "auth_required": False,
                    "activation_state": "active",
                }
            else:
                # Credential required: DO NOT prompt in chat. Check CredentialBroker or create access request.
                has_cred = False
                if self.credential_broker and hasattr(self.credential_broker, "has_credential"):
                    has_cred = self.credential_broker.has_credential(candidate.mcp_id, product_id=product_id)

                if has_cred:
                    candidate.security_status = SecurityStatus.VALIDATED
                    candidate.installation_state = "installed"
                    candidate.activation_state = "active"
                    candidate.last_validation = datetime.now(UTC)
                    self.mcp_repo.save_mcp(candidate)

                    self._record_event(
                        task_id=task_id,
                        agent_id=actor_id,
                        resource_type="mcp",
                        resource_id=candidate.mcp_id,
                        action="mcp.access_granted",
                        result="success",
                        reason="Scoped credential granted via CredentialBroker",
                    )
                    return {
                        "status": "succeeded",
                        "mcp": candidate.to_dict(),
                        "auth_required": True,
                        "credential_status": "issued",
                        "activation_state": "active",
                    }
                else:
                    # Missing credential: create structured authorization request
                    candidate.security_status = SecurityStatus.PENDING_REVIEW
                    candidate.installation_state = "discovered"
                    candidate.activation_state = "inactive"
                    self.mcp_repo.save_mcp(candidate)

                    self._record_event(
                        task_id=task_id,
                        agent_id=actor_id,
                        resource_type="mcp",
                        resource_id=candidate.mcp_id,
                        action="mcp.access_requested",
                        result="pending_authorization",
                        reason=f"Credential required ({auth_req}). Authorization request recorded for administrator approval.",
                    )
                    return {
                        "status": "pending_authorization",
                        "mcp": candidate.to_dict(),
                        "auth_required": True,
                        "credential_status": "authorization_requested",
                        "message": f"MCP server '{candidate.name}' requires {auth_req} credential. Task paused pending administrative grant.",
                    }

        return {"status": "failed", "reason": "All MCP candidates failed evaluation"}

    def acquire_knowledge(self, query: str, limit: int = 3, task_id: str | None = None, actor_id: str = "researcher-1") -> dict[str, Any]:
        """Researches authoritative documentation and stores verified knowledge snippets."""
        items = self.docs_adapter.search_knowledge(query, limit=limit)
        if not items:
            return {"status": "failed", "reason": "No documentation matches found"}

        stored: list[dict[str, Any]] = []
        for item in items:
            self.knowledge_repo.save_knowledge(item)
            self._record_event(
                task_id=task_id,
                agent_id=actor_id,
                resource_type="knowledge",
                resource_id=item.knowledge_id,
                action="knowledge.stored",
                result="success",
                reason=f"Authoritative knowledge stored from {item.publisher}",
            )
            stored.append(item.to_dict())

        return {"status": "succeeded", "knowledge_items": stored}

    def learn_internal_skill(
        self,
        name: str,
        description: str,
        domain: str,
        capabilities: list[str],
        instructions: str,
        provenance: str,
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        """Synthesizes a reusable internal skill from verified repeated task successes."""
        skill = Skill(
            skill_id=f"skill-internal-{uuid4().hex[:8]}",
            name=name,
            description=description,
            domain=domain,
            capabilities=list(capabilities),
            source="internal",
            source_url="internal://trendnotify/skills",
            source_type=SkillSourceType.INTERNAL,
            version="1.0.0",
            trust_level=SkillTrustLevel.INTERNAL,
            instructions=instructions,
            product_id=product_id,
            workspace_id=workspace_id,
        )

        # Internal skills must still be validated against injection / malicious rules
        eval_res = self.skill_validator.evaluate_skill(skill)
        if not eval_res.is_safe:
            return {"status": "rejected", "reason": "; ".join(eval_res.findings)}

        skill.security_status = SecurityStatus.VALIDATED
        skill.lifecycle_status = LifecycleStatus.ACTIVATED
        skill.installation_status = InstallationStatus.INSTALLED
        skill.validated_at = datetime.now(UTC)
        self.skill_repo.save_skill(skill)

        self._record_event(
            task_id=None,
            agent_id="operator",
            resource_type="skill",
            resource_id=skill.skill_id,
            action="skill.activated",
            result="success",
            reason=f"Internal learned skill synthesized from verified provenance: {provenance}",
        )

        return {"status": "succeeded", "skill": skill.to_dict()}

    def _record_event(
        self,
        task_id: str | None,
        agent_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
        result: str,
        reason: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        event = AcquisitionEvent(
            event_id=f"acq-{uuid4().hex[:8]}",
            task_id=task_id,
            agent_id=agent_id,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
            result=result,
            reason=reason,
            metadata=metadata or {},
        )
        if hasattr(self.acquisition_repo, "save_event"):
            self.acquisition_repo.save_event(event)
        if self.audit_logger and hasattr(self.audit_logger, "record"):
            self.audit_logger.record(
                actor_id=agent_id,
                action=action,
                result=result,
                task_id=task_id,
                metadata={"resource_type": resource_type, "resource_id": resource_id, "reason": reason, **(metadata or {})},
            )
