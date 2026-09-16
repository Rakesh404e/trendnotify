"""Opportunity generator converting observations and research into candidate work items."""

from __future__ import annotations

from typing import Any

from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType, ProductObservation
from orchestrator.products.base import Product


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

        # 3. Generate opportunities from research findings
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

        # 4. Filter against ProductObjective boundaries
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
