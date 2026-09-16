"""Transparent, explainable prioritization scoring for discovered opportunities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from orchestrator.operator.models import Opportunity, OpportunityStatus
from orchestrator.products.objective import ProductObjective


@dataclass(frozen=True, slots=True)
class PrioritizationResult:
    """Prioritization verdict with transparent scoring explanation."""

    opportunity_id: str
    priority_score: float
    is_qualified: bool
    explanation: dict[str, Any]


class Prioritizer:
    """Calculates deterministic, explainable priority scores for opportunities."""

    def __init__(self, min_qualification_score: float = 0.40) -> None:
        self.min_qualification_score = min_qualification_score
        self.effort_weights = {"low": 0.8, "medium": 1.0, "high": 1.5}

    def score_opportunity(
        self,
        opp: Opportunity,
        objective: ProductObjective | None = None,
    ) -> PrioritizationResult:
        if opp.status == OpportunityStatus.REJECTED:
            return PrioritizationResult(
                opportunity_id=opp.opportunity_id,
                priority_score=0.0,
                is_qualified=False,
                explanation={"status": "rejected", "reason": opp.rejection_reason or "pre-rejected"},
            )

        effort_factor = self.effort_weights.get(opp.effort_estimate.lower(), 1.0)
        strategic_relevance = 1.0
        if objective and objective.allowed_improvement_areas:
            matched_areas = [a for a in objective.allowed_improvement_areas if a.lower() in opp.title.lower() or a.lower() in opp.description.lower()]
            if matched_areas:
                strategic_relevance = 1.25

        # Priority formula: (Impact * Confidence * Urgency * StrategicRelevance) / (EffortFactor * (1.0 + Risk))
        numerator = opp.impact * opp.confidence * opp.urgency * strategic_relevance
        denominator = effort_factor * (1.0 + opp.risk)
        score = round(numerator / denominator, 4) if denominator > 0 else 0.0

        is_qualified = score >= self.min_qualification_score

        explanation = {
            "formula": "(impact * confidence * urgency * strategic_relevance) / (effort_factor * (1.0 + risk))",
            "impact": opp.impact,
            "confidence": opp.confidence,
            "urgency": opp.urgency,
            "strategic_relevance": strategic_relevance,
            "effort_estimate": opp.effort_estimate,
            "effort_factor": effort_factor,
            "risk": opp.risk,
            "final_score": score,
            "threshold": self.min_qualification_score,
            "verdict": "qualified" if is_qualified else "below_threshold",
        }

        return PrioritizationResult(
            opportunity_id=opp.opportunity_id,
            priority_score=score,
            is_qualified=is_qualified,
            explanation=explanation,
        )

    def prioritize_all(
        self,
        opportunities: tuple[Opportunity, ...],
        objective: ProductObjective | None = None,
    ) -> tuple[Opportunity, ...]:
        scored: list[Opportunity] = []
        for opp in opportunities:
            res = self.score_opportunity(opp, objective)
            new_status = opp.status
            if opp.status != OpportunityStatus.REJECTED:
                new_status = OpportunityStatus.QUALIFIED if res.is_qualified else OpportunityStatus.DETECTED

            updated_opp = Opportunity(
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
                status=new_status,
                priority_score=res.priority_score,
                rejection_reason=opp.rejection_reason,
                converted_task_id=opp.converted_task_id,
                metadata={**dict(opp.metadata), "prioritization": res.explanation},
            )
            scored.append(updated_opp)

        # Sort descending by priority score
        scored.sort(key=lambda o: o.priority_score, reverse=True)
        return tuple(scored)
