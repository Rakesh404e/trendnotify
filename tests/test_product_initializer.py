"""Unit test suite for Phase 17 ProductInitializer and production-style project structure."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from orchestrator.products.initializer import ProductInitializer, ProjectStructureManifest


class TestProductInitializer(unittest.TestCase):
    """Verifies that ProductInitializer enforces Architecture First -> Structure Second."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp()
        self.initializer = ProductInitializer(base_workspace_dir=self.tmp_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_initialize_web_product_creates_expected_tree_and_docs(self) -> None:
        manifest = self.initializer.initialize_web_product(
            product_id="test-portal",
            product_name="TestPortal",
            mission="A test student portal.",
        )
        self.assertIsInstance(manifest, ProjectStructureManifest)
        self.assertEqual(manifest.product_id, "test-portal")
        self.assertTrue(manifest.validation_passed)

        ws = Path(manifest.workspace_dir)
        self.assertTrue(ws.is_dir())

        # Check required documentation
        self.assertTrue((ws / "docs" / "tech_research.md").is_file())
        self.assertTrue((ws / "docs" / "architecture.md").is_file())
        self.assertTrue((ws / "docs" / "requirements.md").is_file())
        self.assertTrue((ws / "docs" / "deployment.md").is_file())
        self.assertTrue((ws / "README.md").is_file())
        self.assertTrue(self.initializer.validate_research_artifact(ws))

        # Check configuration files
        self.assertTrue((ws / "package.json").is_file())
        self.assertTrue((ws / "tsconfig.json").is_file())
        self.assertTrue((ws / "astro.config.mjs").is_file())
        self.assertTrue((ws / "tailwind.config.mjs").is_file())
        self.assertTrue((ws / "wrangler.toml").is_file())
        self.assertTrue((ws / ".gitignore").is_file())

        # Check manifest serialization
        manifest_file = ws / ".project_manifest.json"
        self.assertTrue(manifest_file.is_file())
        saved_data = json.loads(manifest_file.read_text(encoding="utf-8"))
        self.assertEqual(saved_data["product_name"], "TestPortal")
        self.assertEqual(saved_data["tech_stack"]["framework"], "Astro")
        self.assertEqual(saved_data["tech_stack"]["styling"], "Tailwind CSS")
        self.assertEqual(saved_data["tech_stack"]["language"], "TypeScript")


if __name__ == "__main__":
    unittest.main()
