"""Unit test suite for Phase 17 TaskBoard production-style web application."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


class TestTaskBoard(unittest.TestCase):
    """Validates TaskBoard production-style architecture, Astro/TS/Tailwind stack, and safety."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_dir = Path(__file__).resolve().parent.parent
        cls.workspace_dir = cls.repo_dir / "workspaces" / "taskboard"
        cls.docs_dir = cls.workspace_dir / "docs"
        cls.src_dir = cls.workspace_dir / "src"
        cls.public_dir = cls.workspace_dir / "public"

    def test_1_production_style_structure_and_manifest(self) -> None:
        """1. Architecture First: docs, manifests, and production directory tree exist."""
        self.assertTrue(self.workspace_dir.is_dir(), "Workspace directory must exist")
        self.assertTrue((self.docs_dir / "tech_research.md").is_file(), "tech_research.md must exist")
        self.assertTrue((self.docs_dir / "architecture.md").is_file(), "architecture.md must exist")
        self.assertTrue((self.docs_dir / "requirements.md").is_file(), "requirements.md must exist")
        self.assertTrue((self.docs_dir / "deployment.md").is_file(), "deployment.md must exist")

        manifest_path = self.workspace_dir / ".project_manifest.json"
        self.assertTrue(manifest_path.is_file(), ".project_manifest.json must exist")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["product_id"], "taskboard")
        self.assertTrue(manifest["validation_passed"])
        self.assertEqual(manifest["tech_stack"]["framework"], "Astro")
        self.assertEqual(manifest["tech_stack"]["styling"], "Tailwind CSS")
        self.assertEqual(manifest["tech_stack"]["language"], "TypeScript")

    def test_2_web_stack_configurations(self) -> None:
        """2. Configuration files: package.json, tsconfig.json, astro.config.mjs, wrangler.toml."""
        pkg_p = self.workspace_dir / "package.json"
        self.assertTrue(pkg_p.is_file())
        pkg = json.loads(pkg_p.read_text(encoding="utf-8"))
        self.assertIn("astro", pkg.get("dependencies", {}))
        self.assertIn("@astrojs/tailwind", pkg.get("dependencies", {}))
        self.assertIn("typescript", pkg.get("devDependencies", {}))

        ts_p = self.workspace_dir / "tsconfig.json"
        self.assertTrue(ts_p.is_file())
        tsconfig = json.loads(ts_p.read_text(encoding="utf-8"))
        compiler_opts = tsconfig.get("compilerOptions", {})
        self.assertTrue(compiler_opts.get("strict"), "TypeScript strict mode must be enabled")
        self.assertTrue(compiler_opts.get("strictNullChecks"), "strictNullChecks must be enabled")

        astro_cfg = (self.workspace_dir / "astro.config.mjs").read_text(encoding="utf-8")
        self.assertIn("defineConfig", astro_cfg)
        self.assertIn("tailwind()", astro_cfg)

        wrangler_cfg = (self.workspace_dir / "wrangler.toml").read_text(encoding="utf-8")
        self.assertIn('name = "taskboard"', wrangler_cfg)
        self.assertIn('pages_build_output_dir = "dist"', wrangler_cfg)

    def test_3_astro_layout_and_semantic_html(self) -> None:
        """3. Astro layout provides semantic structure, CSP, and responsive navbar."""
        layout_p = self.src_dir / "layouts" / "Layout.astro"
        self.assertTrue(layout_p.is_file())
        content = layout_p.read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE html>", content)
        self.assertIn("Content-Security-Policy", content)
        self.assertIn("default-src 'self'", content)
        self.assertIn("<header", content)
        self.assertIn("<main", content)
        self.assertIn("<footer", content)
        self.assertIn("<slot />", content)

    def test_4_index_page_and_state_panels(self) -> None:
        """4. Main page includes task controls, modal, loading, empty, and error states."""
        index_p = self.src_dir / "pages" / "index.astro"
        self.assertTrue(index_p.is_file())
        content = index_p.read_text(encoding="utf-8")
        self.assertIn('id="tasks-grid"', content)
        self.assertIn('id="btn-open-modal"', content)
        self.assertIn('id="filter-buttons"', content)
        self.assertIn('id="task-search"', content)
        self.assertIn('id="loading-state"', content)
        self.assertIn('id="empty-state"', content)
        self.assertIn('id="error-state"', content)
        self.assertIn('id="task-modal"', content)

    def test_5_typescript_models_and_safe_storage(self) -> None:
        """5. Strict TypeScript models and type-safe browser storage."""
        types_p = self.src_dir / "lib" / "types.ts"
        self.assertTrue(types_p.is_file())
        types_content = types_p.read_text(encoding="utf-8")
        self.assertIn("export type TaskStatus", types_content)
        self.assertIn("export type TaskPriority", types_content)
        self.assertIn("export interface TaskItem", types_content)

        storage_p = self.src_dir / "lib" / "storage.ts"
        self.assertTrue(storage_p.is_file())
        storage_content = storage_p.read_text(encoding="utf-8")
        self.assertIn("getStoredTasks", storage_content)
        self.assertIn("saveStoredTasks", storage_content)

    def test_6_security_zero_secrets_and_clean_sinks(self) -> None:
        """6. Security inspection: no hardcoded credentials, no eval, no unpinned external scripts."""
        for p in self.workspace_dir.rglob("*.*"):
            if "node_modules" in p.parts or not p.is_file():
                continue
            if p.suffix in (".astro", ".ts", ".js", ".json", ".md", ".toml", ".mjs"):
                text = p.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn("eval(", text, f"eval found in {p.name}")
                self.assertNotIn("document.write(", text, f"document.write found in {p.name}")
                self.assertNotIn("AKIA", text, f"AWS key pattern found in {p.name}")
                self.assertNotIn("sk-or-v1-", text, f"OpenRouter key pattern found in {p.name}")
                self.assertNotIn("CLOUDFLARE_API_TOKEN =", text, f"Token literal found in {p.name}")


if __name__ == "__main__":
    unittest.main()
