"""Opportunity generator converting observations and research into candidate work items."""

from __future__ import annotations

from typing import Any

from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType, ProductObservation
from orchestrator.products.base import Product
from pathlib import Path


class OpportunityGenerator:
    """Evaluates product observations and research findings against ProductObjective."""

    def generate_opportunities(
        self,
        product: Product,
        observation: ProductObservation,
        research_findings: tuple[dict[str, Any], ...] = (),
    ) -> tuple[Opportunity, ...]:
        opportunities: list[Opportunity] = []
        obj = product.objective

        # 1. Generate opportunities from recent errors (Bugs)
        for idx, err in enumerate(observation.recent_errors):
            opp = Opportunity.create(
                product_id=product.product_id,
                workspace_id=observation.workspace_id,
                type=OpportunityType.BUG,
                title=f"Fix operational error: {err[:60]}",
                description=f"Automated error detection recorded: {err}",
                evidence=(err,),
                source="observation_error",
                confidence=0.95,
                impact=0.85,
                urgency=0.90,
                effort_estimate="low",
                risk=0.1,
            )
            opportunities.append(opp)

        # 2. Generate opportunities from test failures
        if observation.test_status == "failing" and not observation.recent_errors:
            opp = Opportunity.create(
                product_id=product.product_id,
                workspace_id=observation.workspace_id,
                type=OpportunityType.TECHNICAL_DEBT,
                title="Resolve failing test suite regression",
                description="Observation indicates automated tests are failing in this product.",
                evidence=("Observation: test_status == failing",),
                source="observation_tests",
                confidence=0.90,
                impact=0.80,
                urgency=0.85,
                effort_estimate="medium",
                risk=0.2,
            )
            opportunities.append(opp)

        # 3. Generate opportunities from Browser QA findings
        b_qa = observation.metrics.get("browser_qa") if hasattr(observation, "metrics") and observation.metrics else None
        if isinstance(b_qa, dict):
            # 3a. Visual layout overflow findings
            for vf in b_qa.get("visual_findings", []):
                if vf.get("has_horizontal_overflow"):
                    vp = vf.get("viewport_name", "mobile")
                    opp = Opportunity.create(
                        product_id=product.product_id,
                        workspace_id=observation.workspace_id,
                        type=OpportunityType.UX_IMPROVEMENT,
                        title=f"Fix layout horizontal overflow on {vp} viewport",
                        description=f"Autonomous Browser QA observed horizontal scrolling overflow on {vp}: {vf.get('description', '')}",
                        evidence=(vf.get("description", "Visual overflow"),),
                        source="browser_qa_visual",
                        confidence=0.95,
                        impact=0.75,
                        urgency=0.80,
                        effort_estimate="low",
                        risk=0.15,
                        metadata={"viewport": vp, "screenshot": vf.get("screenshot_path")},
                    )
                    opportunities.append(opp)

            # 3b. Browser console errors
            for c_err in b_qa.get("console_errors", []):
                opp = Opportunity.create(
                    product_id=product.product_id,
                    workspace_id=observation.workspace_id,
                    type=OpportunityType.BUG,
                    title=f"Resolve browser client error: {c_err[:60]}",
                    description=f"Autonomous Browser QA recorded client-side console error: {c_err}",
                    evidence=(c_err,),
                    source="browser_qa_console",
                    confidence=0.95,
                    impact=0.85,
                    urgency=0.85,
                    effort_estimate="medium",
                    risk=0.2,
                )
                opportunities.append(opp)

            # 3c. Browser network errors
            for n_err in b_qa.get("network_errors", []):
                err_text = f"{n_err.get('url', '')}: {n_err.get('error', '')}"
                opp = Opportunity.create(
                    product_id=product.product_id,
                    workspace_id=observation.workspace_id,
                    type=OpportunityType.BUG,
                    title=f"Fix failed network asset: {err_text[:60]}",
                    description=f"Autonomous Browser QA recorded network request failure: {err_text}",
                    evidence=(err_text,),
                    source="browser_qa_network",
                    confidence=0.90,
                    impact=0.80,
                    urgency=0.80,
                    effort_estimate="medium",
                    risk=0.2,
                )
                opportunities.append(opp)

            # 3d. Performance regressions
            perf = b_qa.get("performance_metrics", {})
            load_time = perf.get("initial_page_load_ms", 0)
            if load_time > 3000:
                opp = Opportunity.create(
                    product_id=product.product_id,
                    workspace_id=observation.workspace_id,
                    type=OpportunityType.PERFORMANCE,
                    title=f"Optimize page load performance ({load_time}ms)",
                    description=f"Autonomous Browser QA recorded initial page load duration of {load_time}ms exceeding 3000ms target.",
                    evidence=(f"initial_page_load_ms = {load_time}",),
                    source="browser_qa_performance",
                    confidence=0.85,
                    impact=0.70,
                    urgency=0.60,
                    effort_estimate="medium",
                    risk=0.2,
                    metadata=perf,
                )
                opportunities.append(opp)

        # 4. Generate opportunities from research findings
        for finding in research_findings:
            area = finding.get("area", "general")
            opp_type = OpportunityType.FEATURE if "feature" in area else (
                OpportunityType.PERFORMANCE if "performance" in area or "optimization" in area else OpportunityType.MAINTENANCE
            )
            opp = Opportunity.create(
                product_id=product.product_id,
                workspace_id=observation.workspace_id,
                type=opp_type,
                title=finding.get("topic", "Proposed improvement"),
                description=finding.get("summary", "Autonomous research discovery"),
                evidence=tuple(finding.get("evidence", ())),
                source="autonomous_research",
                confidence=float(finding.get("confidence", 0.7)),
                impact=float(finding.get("impact", 0.6)),
                urgency=0.5,
                effort_estimate="medium",
                risk=0.2,
                metadata={"area": area},
            )
            opportunities.append(opp)

        # 6. Detect synthesized-but-not-implemented state
        for opp in self._synthesis_implementation_opportunities(product, observation.workspace_id):
            opportunities.append(opp)

        # 5. Filter against ProductObjective boundaries
        evaluated: list[Opportunity] = []
        for opp in opportunities:
            if obj:
                # Check excluded areas
                is_excluded = any(exc.lower() in opp.title.lower() or exc.lower() in opp.description.lower() for exc in obj.excluded_areas)
                if is_excluded:
                    evaluated.append(Opportunity(
                        opportunity_id=opp.opportunity_id,
                        product_id=opp.product_id,
                        workspace_id=opp.workspace_id,
                        type=opp.type,
                        title=opp.title,
                        description=opp.description,
                        evidence=opp.evidence,
                        source=opp.source,
                        confidence=opp.confidence,
                        impact=opp.impact,
                        urgency=opp.urgency,
                        effort_estimate=opp.effort_estimate,
                        risk=opp.risk,
                        status=OpportunityStatus.REJECTED,
                        rejection_reason="Area explicitly excluded by product objective",
                        metadata=opp.metadata,
                    ))
                    continue

            evaluated.append(opp)

        return tuple(evaluated)

    def _synthesis_implementation_opportunities(self, product: Product, workspace_id: str) -> list[Opportunity]:
        """Detect products that have been synthesized (architecture/structure) but not yet implemented."""
        opportunities: list[Opportunity] = []
        workspace = Path("workspaces") / product.product_id
        manifest = workspace / ".project_manifest.json"
        if not manifest.is_file():
            return opportunities
        src_dir = workspace / "src"
        functions_dir = workspace / "functions"
        has_implementation = False
        for d in (src_dir, functions_dir):
            if d.is_dir():
                for f in d.rglob("*"):
                    if f.is_file() and f.suffix in (".ts", ".tsx", ".js", ".jsx"):
                        has_implementation = True
                        break
            if has_implementation:
                break
        if has_implementation:
            return opportunities
        obj = product.objective
        title = f"Implement {product.product_id} product features and business logic" if obj else "Implement product features"
        mission = obj.mission if obj else ""
        description = f"Product {product.product_id} has been synthesized (architecture, D1 schema, auth, and frontend structure are in place) but implementation has not started. Mission: {mission}" if mission else f"Product {product.product_id} requires implementation of business logic and features."
        opp = Opportunity.create(
            product_id=product.product_id,
            workspace_id=workspace_id,
            type=OpportunityType.FEATURE,
            title=title,
            description=description,
            evidence=(f"manifest={manifest}", "implementation_files=0"),
            source="synthesis_completion",
            confidence=0.95,
            impact=0.90,
            urgency=0.85,
            effort_estimate="high",
            risk=0.15,
        )
        opportunities.append(opp)
        return opportunities
