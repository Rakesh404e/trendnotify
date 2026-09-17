"""Universal Autonomous Product Synthesizer for TrendNotify.

Enforces the Hard CTO Invariant:
Architecture First -> Structure Second -> Implementation Third.

Enables the CTO and DeveloperAgent to autonomously synthesize ANY web application
or digital product without hardcoded product assumptions.
"""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Mapping

from orchestrator.core.task import Task
from orchestrator.products.initializer import ProductInitializer
from orchestrator.products.templates.web_astro import write_web_astro_template

logger = logging.getLogger(__name__)


class UniversalProductSynthesizer:
    """Synthesizes complete, production-grade products following the Hard CTO Invariant."""

    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()
        self.workspaces_dir = self.repo_dir / "workspaces"
        self.initializer = ProductInitializer(base_workspace_dir=self.workspaces_dir)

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

    def generate_product_tests(self, product_id: str, product_name: str) -> str:
        """Generates a strict, standalone unit test suite for the synthesized product."""
        return f'''"""Automated verification suite for {product_name} ({product_id})."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


class Test{product_id.replace("-", "").replace("_", "").title()}Product(unittest.TestCase):
    """Verifies that {product_name} conforms to production architectural standards."""

    def setUp(self) -> None:
        self.repo_dir = Path(__file__).resolve().parent.parent
        self.ws_dir = self.repo_dir / "workspaces" / "{product_id}"

    def test_production_structure_and_manifest(self) -> None:
        """Verifies that .project_manifest.json exists, is valid, and records verified validation."""
        manifest_p = self.ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_p.is_file(), "Missing .project_manifest.json")
        with manifest_p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["product_id"], "{product_id}")
        self.assertTrue(data["validation_passed"])

    def test_mandatory_architecture_docs(self) -> None:
        """Verifies that all 4 mandatory architecture documents are present and non-empty."""
        for doc in ("tech_research.md", "architecture.md", "requirements.md", "deployment.md"):
            p = self.ws_dir / "docs" / doc
            self.assertTrue(p.is_file(), f"Missing mandatory doc: docs/{{doc}}")
            self.assertGreater(p.stat().st_size, 50, f"Doc docs/{{doc}} is empty")

    def test_astro_and_tailwind_source_files(self) -> None:
        """Verifies that Astro layout, index page, and styles are present."""
        self.assertTrue((self.ws_dir / "src" / "layouts" / "Layout.astro").is_file())
        self.assertTrue((self.ws_dir / "src" / "pages" / "index.astro").is_file())
        self.assertTrue((self.ws_dir / "src" / "styles" / "global.css").is_file())

    def test_typescript_layer(self) -> None:
        """Verifies that strict TypeScript types and storage modules exist."""
        self.assertTrue((self.ws_dir / "src" / "lib" / "types.ts").is_file())
        self.assertTrue((self.ws_dir / "src" / "lib" / "storage.ts").is_file())

    def test_cloudflare_wrangler_config(self) -> None:
        """Verifies that Cloudflare preview configuration exists."""
        wrangler_p = self.ws_dir / "wrangler.toml"
        self.assertTrue(wrangler_p.is_file(), "Missing wrangler.toml")
        content = wrangler_p.read_text(encoding="utf-8")
        self.assertIn('pages_build_output_dir = "dist"', content)


if __name__ == "__main__":
    unittest.main()
'''

    def synthesize(self, task: Task) -> list[str]:
        """Executes full autonomous product synthesis following the CTO sequence."""
        clean_pid, product_name, mission = self.extract_product_meta(task)
        ws_dir = self.workspaces_dir / clean_pid
        modified_files: list[str] = []

        logger.info("UniversalProductSynthesizer: initiating synthesis for %s (%s)", clean_pid, product_name)

        # 1. Architecture & Production Structure Initialization (docs + configs + manifest)
        manifest = self.initializer.initialize_web_product(
            product_id=clean_pid,
            product_name=product_name,
            mission=mission,
        )

        for rel_file in manifest.files_created:
            modified_files.append(f"workspaces/{clean_pid}/{rel_file}")

        # Ensure .project_manifest.json is tracked
        manifest_rel = f"workspaces/{clean_pid}/.project_manifest.json"
        if manifest_rel not in modified_files:
            modified_files.append(manifest_rel)

        # 2. Web Application Source Synthesis (Astro + TS + Tailwind + Storage + Scripts)
        template_files = write_web_astro_template(
            workspace_dir=ws_dir,
            product_name=product_name,
            mission=mission,
            product_id=clean_pid,
        )
        for rel_file in template_files:
            ws_path = f"workspaces/{clean_pid}/{rel_file}"
            if ws_path not in modified_files:
                modified_files.append(ws_path)

        # 3. Unit Test Suite Generation
        tests_dir = self.repo_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_file_name = f"test_{clean_pid.replace('-', '_')}.py"
        test_file_path = tests_dir / test_file_name
        test_content = self.generate_product_tests(clean_pid, product_name)
        test_file_path.write_text(test_content, encoding="utf-8")
        test_rel = f"tests/{test_file_name}"
        if test_rel not in modified_files:
            modified_files.append(test_rel)

        logger.info("UniversalProductSynthesizer: synthesis complete for %s (%d files created)", clean_pid, len(modified_files))
        return modified_files
