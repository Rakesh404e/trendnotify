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
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "tech_stack", MappingProxyType(dict(self.tech_stack)))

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
        "docs/architecture.md",
        "docs/requirements.md",
        "docs/deployment.md",
    )

    def __init__(self, base_workspace_dir: Path | str = "workspaces") -> None:
        self.base_workspace_dir = Path(base_workspace_dir)

    def resolve_workspace(self, product_id: str) -> Path:
        """Returns the isolated workspace directory for the product."""
        clean_id = product_id.strip().lower().replace(" ", "-")
        return self.base_workspace_dir / clean_id

    def initialize_web_product(
        self,
        product_id: str,
        product_name: str,
        mission: str,
        *,
        tech_stack: dict[str, str] | None = None,
        architecture_overview: str | None = None,
    ) -> ProjectStructureManifest:
        """Executes the Architecture First -> Structure Second workflow."""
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

        # 1. Create directory structure
        for d in self.REQUIRED_DIRS:
            dp = workspace / d
            dp.mkdir(parents=True, exist_ok=True)
            dirs_created.append(d)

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
        )

        manifest_path = workspace / ".project_manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2), encoding="utf-8")
        return manifest

    def validate_structure(self, workspace_path: Path | str) -> bool:
        """Validates that all required directories, docs, and configs exist."""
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

        for cfg in ("package.json", "tsconfig.json", "astro.config.mjs", "wrangler.toml"):
            cfg_p = ws / cfg
            if not cfg_p.is_file():
                logger.warning("Validation failed: missing config %s in %s", cfg, ws)
                return False

        return True
