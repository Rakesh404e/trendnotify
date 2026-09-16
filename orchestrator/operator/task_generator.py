"""Translates qualified opportunities into standard platform Tasks."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from orchestrator.core.agent import AgentRole
from orchestrator.core.task import Task, TaskStatus
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType
from orchestrator.products.base import Product
from orchestrator.security.capabilities import Capability


class AutonomousTaskGenerator:
    """Generates standard Tasks from qualified Opportunities."""

    def select_role_and_capabilities(self, opp: Opportunity) -> tuple[AgentRole, frozenset[Capability]]:
        """Map opportunity type to specialized agent role and minimal least-privilege capabilities."""
        if opp.type in (OpportunityType.RESEARCH, OpportunityType.GROWTH_OPPORTUNITY):
            return AgentRole.RESEARCH, frozenset({Capability.LLM_ROUTE, Capability.RESEARCH_TRIGGER})

        if opp.type == OpportunityType.SECURITY_ISSUE:
            return AgentRole.SECURITY, frozenset({Capability.LLM_ROUTE, Capability.GITHUB_READ})

        # Default for BUG, FEATURE, TECHNICAL_DEBT, PERFORMANCE, MAINTENANCE
        return AgentRole.DEVELOPER, frozenset({Capability.LLM_ROUTE, Capability.GITHUB_COMMIT, Capability.GITHUB_READ})

    def generate_task(self, opp: Opportunity, product: Product) -> Task:
        role, caps = self.select_role_and_capabilities(opp)
        task_id = f"task-auto-{uuid4().hex[:8]}"

        payload = {
            "opportunity_id": opp.opportunity_id,
            "title": opp.title,
            "description": opp.description,
            "evidence": list(opp.evidence),
            "source": opp.source,
            "provenance": "autonomous_product_operator",
            "mission": product.objective.mission if product.objective else "platform maintenance",
            "constraints": list(product.objective.operating_constraints) if product.objective else [],
            "opportunity_type": opp.type.value,
            "priority_score": opp.priority_score,
        }

        return Task(
            task_id=task_id,
            title=f"[{opp.type.value.upper()}] {opp.title}",
            requested_capabilities=caps,
            payload=payload,
            role=role,
            status=TaskStatus.PENDING,
            product_id=product.product_id,
            workspace_id=opp.workspace_id,
        )
