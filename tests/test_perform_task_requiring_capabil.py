"""Automated verification suite for Perform Task Requiring Capabil (perform-task-requiring-capabil)."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


class TestPerformtaskrequiringcapabilProduct(unittest.TestCase):
    """Verifies that Perform Task Requiring Capabil conforms to production architectural standards."""

    def setUp(self) -> None:
        self.repo_dir = Path(__file__).resolve().parent.parent
        self.ws_dir = self.repo_dir / "workspaces" / "perform-task-requiring-capabil"

    def test_production_structure_and_manifest(self) -> None:
        """Verifies that .project_manifest.json exists, is valid, and records verified validation."""
        manifest_p = self.ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_p.is_file(), "Missing .project_manifest.json")
        with manifest_p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["product_id"], "perform-task-requiring-capabil")
        self.assertTrue(data["validation_passed"])

    def test_mandatory_architecture_docs(self) -> None:
        """Verifies that all 4 mandatory architecture documents are present and non-empty."""
        for doc in ("tech_research.md", "architecture.md", "requirements.md", "deployment.md"):
            p = self.ws_dir / "docs" / doc
            self.assertTrue(p.is_file(), f"Missing mandatory doc: docs/{doc}")
            self.assertGreater(p.stat().st_size, 50, f"Doc docs/{doc} is empty")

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
