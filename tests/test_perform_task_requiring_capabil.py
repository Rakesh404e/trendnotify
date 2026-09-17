"""Automated verification suite for Perform Task Requiring Capabil (perform-task-requiring-capabil)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import unittest


class TestPerformtaskrequiringcapabilProduct(unittest.TestCase):
    """Verifies that Perform Task Requiring Capabil conforms to production full-stack architectural standards."""

    def setUp(self) -> None:
        self.repo_dir = Path(__file__).resolve().parent.parent
        self.ws_dir = self.repo_dir / "workspaces" / "perform-task-requiring-capabil"

    def test_production_structure_and_manifest(self) -> None:
        """Verifies that .project_manifest.json exists, is valid, and records full-stack metadata."""
        manifest_p = self.ws_dir / ".project_manifest.json"
        self.assertTrue(manifest_p.is_file(), "Missing .project_manifest.json")
        with manifest_p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["product_id"], "perform-task-requiring-capabil")
        self.assertTrue(data["validation_passed"])
        self.assertIn("domain_entities", data)
        self.assertIn("api_routes", data)
        self.assertIn("migrations", data)

    def test_mandatory_architecture_docs(self) -> None:
        """Verifies that all 4 mandatory architecture documents are present and non-empty."""
        for doc in ("tech_research.md", "architecture.md", "requirements.md", "deployment.md"):
            p = self.ws_dir / "docs" / doc
            self.assertTrue(p.is_file(), f"Missing mandatory doc: docs/{doc}")
            self.assertGreater(p.stat().st_size, 50, f"Doc docs/{doc} is empty")

    def test_d1_migration_validity(self) -> None:
        """Verifies that D1 initial migration exists and executes in SQLite without errors."""
        mig_p = self.ws_dir / "db" / "migrations" / "0001_initial.sql"
        self.assertTrue(mig_p.is_file(), "Missing db/migrations/0001_initial.sql")
        sql = mig_p.read_text(encoding="utf-8")
        self.assertIn('CREATE TABLE IF NOT EXISTS "performtaskrequiringcapabils"', sql)

        # In-memory execution verification
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            conn.commit()
            cursor = conn.cursor()
            cursor.execute('SELECT name FROM sqlite_master WHERE type="table" AND name=?', ("performtaskrequiringcapabils",))
            row = cursor.fetchone()
            self.assertIsNotNone(row, "Table performtaskrequiringcapabils was not created by migration")
        finally:
            conn.close()

    def test_cloudflare_pages_functions_endpoints(self) -> None:
        """Verifies that Cloudflare Pages Functions serverless endpoints exist."""
        func_p = self.ws_dir / "functions" / "api" / "performtaskrequiringcapabils.ts"
        self.assertTrue(func_p.is_file(), f"Missing Pages Function: {func_p}")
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


if __name__ == "__main__":
    unittest.main()
