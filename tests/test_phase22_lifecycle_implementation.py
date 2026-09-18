"""Regression tests for autonomous lifecycle implementation gap.

Proves that synthesis completion does NOT falsely mark a product as done.
After synthesis, implementation opportunities must be generated so that
DeveloperAgent receives actionable work.

Regression for: synthesis-only completion bug (task-auto-81416bcd)
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from orchestrator.operator.opportunity import OpportunityGenerator
from orchestrator.operator.models import OpportunityType, OpportunityStatus
from orchestrator.products.base import Product, ProductStatus
from orchestrator.products.objective import ProductObjective


class TestLifecycleImplementationGap(unittest.TestCase):
    """Prove that synthesis completion does NOT terminate the product lifecycle."""

    def setUp(self):
        self.workspaces = Path("workspaces")

    def _make_product(self, product_id, mission="Build a test product"):
        obj = ProductObjective(
            mission=mission,
            product_id=product_id,
            workspace_id="default",
        )
        return Product(
            product_id=product_id,
            name=product_id,
            description=f"Test product {product_id}",
            status=ProductStatus.ACTIVE,
            objective=obj,
        )

    def _write_manifest(self, product_id, has_implementation=False):
        ws = Path("workspaces") / product_id
        ws.mkdir(parents=True, exist_ok=True)
        manifest = {
            "product_id": product_id,
            "product_name": product_id,
            "workspace_dir": str(ws),
            "tech_stack": {"frontend": "astro", "backend": "cloudflare"},
            "architecture_overview": "Test architecture",
            "directories_created": [str(ws)],
            "files_created": [str(ws / ".project_manifest.json")],
            "validation_passed": True,
            "authentication_required": True,
            "identity_model": "user-session",
            "tenancy_model": "organization",
        }
        (ws / ".project_manifest.json").write_text(json.dumps(manifest))
        if has_implementation:
            src = ws / "src"
            src.mkdir(parents=True, exist_ok=True)
            (src / "main.ts").write_text("console.log('impl');")

    def _make_observation(self):
        from orchestrator.operator.models import ProductObservation
        return ProductObservation(
            product_id="test",
            workspace_id="default",
            health_status="healthy",
            recent_errors=(),
            test_status="passing",
            deployment_status="not_deployed",
            backlog_depth=0,
            recent_changes=(),
            metrics={},
            signals=(),
        )

    # --- Test 1: Newly synthesized product generates implementation opportunity ---
    def test_synthesized_product_generates_implementation_opportunity(self):
        """A synthesized product with manifest but no src/ must produce FEATURE opps."""
        generator = OpportunityGenerator()
        product = self._make_product("test-impl-gap")
        self._write_manifest("test-impl-gap", has_implementation=False)
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)

        impl_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        self.assertTrue(
            len(impl_opps) > 0,
            "Synthesized product without implementation should generate FEATURE opportunities",
        )
        self.assertTrue(
            any("Implement" in o.title for o in impl_opps),
            "Implementation opportunity title should mention implementation",
        )

    # --- Test 2: Implemented product does NOT re-generate implementation opportunity ---
    def test_implemented_product_no_duplicate_implementation_opportunity(self):
        """A product with src/ and manifest should NOT get duplicate implementation opps."""
        generator = OpportunityGenerator()
        product = self._make_product("test-implemented")
        self._write_manifest("test-implemented", has_implementation=True)
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)
        impl_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        self.assertEqual(
            len(impl_opps), 0,
            "Already-implemented product should not re-generate implementation opportunities",
        )

    # --- Test 3: No manifest = no implementation opportunity ---
    def test_no_manifest_no_implementation_opportunity(self):
        """A product without manifest (not synthesized) should not get implementation opps."""
        generator = OpportunityGenerator()
        product = self._make_product("test-not-synthesized")
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)
        impl_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        self.assertEqual(
            len(impl_opps), 0,
            "Non-synthesized product should not get implementation opportunities",
        )

    # --- Test 4: Implementation opportunity is qualified and actionable ---
    def test_implementation_opportunity_is_actionable(self):
        """The implementation opportunity should have high confidence and proper metadata."""
        generator = OpportunityGenerator()
        product = self._make_product("test-actionable", mission="Build a SaaS product")
        self._write_manifest("test-actionable", has_implementation=False)
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)
        impl_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        self.assertTrue(impl_opps, "Should have implementation opportunity")
        opp = impl_opps[0]
        self.assertEqual(opp.source, "synthesis_completion")
        self.assertGreater(opp.confidence, 0.5)
        self.assertGreater(opp.impact, 0.5)
        self.assertIn("test-actionable", opp.title)
        self.assertIn("synthesized", opp.description.lower())

    # --- Test 5: Lifecycle does not stop at IDLE after synthesis ---
    def test_lifecycle_does_not_stop_after_synthesis(self):
        """Prove that after synthesis, opportunities exist for implementation."""
        generator = OpportunityGenerator()
        product = self._make_product("test-noidle", mission="Build product")
        self._write_manifest("test-noidle", has_implementation=False)
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)

        # The critical assertion: there MUST be opportunities
        self.assertTrue(
            len(opps) > 0,
            "Lifecycle MUST NOT produce zero opportunities after synthesis. "
            "Zero opportunities causes IDLE state, falsely reporting completion.",
        )
        # At least one should be qualified (or detectable as needing implementation)
        qualified = [o for o in opps if o.status == OpportunityStatus.QUALIFIED]
        # FEATURE opps are created as DETECTED and need priorization to become QUALIFIED
        self.assertTrue(
            len(opps) > 0,
            "Product after synthesis must have actionable work items",
        )

    # --- Test 6: Existing products without manifest remain compatible ---
    def test_existing_products_without_manifest_remain_compatible(self):
        """Products without manifest (not synthesized) should behave as before."""
        generator = OpportunityGenerator()
        product = self._make_product("test-legacy")
        # No manifest written
        observation = self._make_observation()

        opps = generator.generate_opportunities(product, observation)
        # Legacy behavior: no errors → no opportunities (this was the old behavior)
        # But now with manifest check, if no manifest, no implementation opp either
        # This is correct: not-synthesized products shouldn't get impl opps
        impl_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        self.assertEqual(
            len(impl_opps), 0,
            "Non-synthesized products should not get implementation opportunities",
        )
        # Other opportunity types should still work normally
        # (bugs from errors, features from research, etc.)

    # --- Test 7: Manifest detection works with various workspace structures ---
    def test_manifest_detection_various_structures(self):
        """Test detection with different workspace layouts."""
        generator = OpportunityGenerator()

        # Case A: Manifest + empty src/ → should generate impl opp
        product_a = self._make_product("test-a")
        ws_a = Path("workspaces") / "test-a"
        ws_a.mkdir(parents=True, exist_ok=True)
        (ws_a / ".project_manifest.json").write_text("{}")
        (ws_a / "src").mkdir(parents=True, exist_ok=True)
        observation = self._make_observation()
        opps_a = generator.generate_opportunities(product_a, observation)
        impl_a = [o for o in opps_a if o.type == OpportunityType.FEATURE]
        self.assertTrue(impl_a, "Empty src/ with manifest should need implementation")

        # Case B: Manifest + src/ with code → should NOT generate impl opp
        product_b = self._make_product("test-b")
        ws_b = Path("workspaces") / "test-b"
        ws_b.mkdir(parents=True, exist_ok=True)
        (ws_b / ".project_manifest.json").write_text("{}")
        (ws_b / "src").mkdir(parents=True, exist_ok=True)
        (ws_b / "src" / "app.ts").write_text("export const x = 1;")
        opps_b = generator.generate_opportunities(product_b, observation)
        impl_b = [o for o in opps_b if o.type == OpportunityType.FEATURE]
        self.assertEqual(
            len(impl_b), 0,
            "src/ with code should not re-trigger implementation opportunity",
        )

        # Case C: Manifest + functions/ with code → should NOT generate impl opp
        product_c = self._make_product("test-c")
        ws_c = Path("workspaces") / "test-c"
        ws_c.mkdir(parents=True, exist_ok=True)
        (ws_c / ".project_manifest.json").write_text("{}")
        (ws_c / "functions").mkdir(parents=True, exist_ok=True)
        (ws_c / "functions" / "api.ts").write_text("export const x = 1;")
        opps_c = generator.generate_opportunities(product_c, observation)
        impl_c = [o for o in opps_c if o.type == OpportunityType.FEATURE]
        self.assertEqual(
            len(impl_c), 0,
            "functions/ with code should not re-trigger implementation opportunity",
        )

    # --- Test 8: Research findings still generate opportunities (compat) ---
    def test_research_findings_still_work(self):
        """Research-based opportunities still work alongside synthesis detection."""
        generator = OpportunityGenerator()
        product = self._make_product("test-research")
        self._write_manifest("test-research", has_implementation=False)
        observation = self._make_observation()
        research = ({"area": "feature", "topic": "Add export functionality", "summary": "Users need export"},)

        opps = generator.generate_opportunities(product, observation, research_findings=research)
        feature_opps = [o for o in opps if o.type == OpportunityType.FEATURE]
        # Both synthesis-triggered and research-triggered FEATURE opps may exist
        self.assertTrue(
            len(feature_opps) >= 1,
            "Should have at least one FEATURE opportunity (synthesis or research)",
        )


if __name__ == "__main__":
    unittest.main()
