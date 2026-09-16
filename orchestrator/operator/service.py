"""Autonomous Product Operator service supervising continuous product improvement cycles."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import TaskStatus
from orchestrator.operator.budget import DuplicateDetector, OperatorBudget
from orchestrator.operator.models import OpportunityStatus, OperatorCycleResult
from orchestrator.operator.observation import ObserverRegistry, PlatformProductObserver, ProductObserver
from orchestrator.operator.opportunity import OpportunityGenerator
from orchestrator.operator.prioritization import Prioritizer
from orchestrator.operator.research import AutonomousResearcher
from orchestrator.operator.task_generator import AutonomousTaskGenerator
from orchestrator.products.base import ProductStatus
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class AutonomousProductOperator:
    """Supervises the autonomous product lifecycle: observe -> research -> prioritize -> task -> verify."""

    def __init__(
        self,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        product_repo: Any,
        task_repo: Any,
        opportunity_repo: Any,
        cycle_repo: Any,
        observer_registry: ObserverRegistry | None = None,
        researcher: AutonomousResearcher | None = None,
        generator: OpportunityGenerator | None = None,
        prioritizer: Prioritizer | None = None,
        task_generator: AutonomousTaskGenerator | None = None,
        budget: OperatorBudget | None = None,
        task_queue: Any = None,
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.product_repo = product_repo
        self.task_repo = task_repo
        self.opportunity_repo = opportunity_repo
        self.cycle_repo = cycle_repo
        self.observer_registry = observer_registry or ObserverRegistry()
        self.researcher = researcher or AutonomousResearcher()
        self.generator = generator or OpportunityGenerator()
        self.prioritizer = prioritizer or Prioritizer()
        self.task_generator = task_generator or AutonomousTaskGenerator()
        self.budget = budget or OperatorBudget()
        self.duplicate_detector = DuplicateDetector()
        self.task_queue = task_queue

    def run_cycle(
        self,
        product_id: str,
        workspace_id: str = "default",
        actor_id: str = "operator-daemon",
        actor_role: AgentRole = AgentRole.OPERATOR,
    ) -> OperatorCycleResult:
        """Executes a single autonomous product improvement cycle within policy and budget boundaries."""
        cycle_id = f"cycle-{uuid4().hex[:8]}"

        # 1. Authorize trigger capability
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=actor_role,
            capabilities=frozenset({Capability.OPERATOR_TRIGGER, Capability.PRODUCT_READ}),
        )
        decision = self.policy_engine.evaluate(
            agent=agent_desc,
            capability=Capability.OPERATOR_TRIGGER,
            scope={"product_id": product_id},
        )
        if not decision.permitted:
            err = f"Operator trigger denied for role {actor_role.value}: {decision.reason}"
            logger.warning(err)
            raise PermissionError(err)

        # 2. Retrieve and validate product status
        product = self.product_repo.get_product(product_id)
        if not product:
            res = OperatorCycleResult(
                cycle_id=cycle_id,
                product_id=product_id,
                workspace_id=workspace_id,
                status="failed",
                error=f"Product {product_id} not found",
                summary="Cycle aborted: product does not exist.",
            )
            self.cycle_repo.save_cycle(res)
            return res

        if product.status != ProductStatus.ACTIVE:
            res = OperatorCycleResult(
                cycle_id=cycle_id,
                product_id=product_id,
                workspace_id=workspace_id,
                status="paused",
                summary=f"Cycle skipped: product status is {product.status.value}.",
            )
            self.cycle_repo.save_cycle(res)
            return res

        # 3. Observe product state
        observation = self.observer_registry.observe(product, workspace_id)

        # 4. Check safety budget concurrency
        if observation.backlog_depth >= self.budget.max_concurrent_tasks:
            res = OperatorCycleResult(
                cycle_id=cycle_id,
                product_id=product_id,
                workspace_id=workspace_id,
                status="budget_exceeded",
                observation=observation,
                summary=f"Cycle skipped: backlog depth ({observation.backlog_depth}) reaches max concurrent limit ({self.budget.max_concurrent_tasks}).",
            )
            self.cycle_repo.save_cycle(res)
            return res

        # 5. Conduct research (if backlog has room)
        research_findings: tuple[dict[str, Any], ...] = ()
        if observation.backlog_depth == 0 or observation.recent_errors:
            research_findings = self.researcher.research_opportunities(
                product=product,
                recent_errors=observation.recent_errors,
            )

        # 6. Generate candidate opportunities
        raw_opps = self.generator.generate_opportunities(
            product=product,
            observation=observation,
            research_findings=research_findings,
        )

        # 7. Deduplicate opportunities
        unique_opps: list[Any] = []
        for opp in raw_opps:
            if not self.duplicate_detector.is_duplicate(opp):
                self.duplicate_detector.record(opp)
                unique_opps.append(opp)

        # 8. Score & Prioritize
        scored_opps = self.prioritizer.prioritize_all(tuple(unique_opps), product.objective)
        for opp in scored_opps:
            self.opportunity_repo.save_opportunity(opp)

        # 9. Convert qualified opportunities to tasks up to budget limit
        qualified = [o for o in scored_opps if o.status == OpportunityStatus.QUALIFIED]
        tasks_generated: list[str] = []

        for opp in qualified[:self.budget.max_tasks_per_cycle]:
            task = self.task_generator.generate_task(opp, product)
            self.task_repo.save_task(task)
            if self.task_queue and hasattr(self.task_queue, "enqueue"):
                self.task_queue.enqueue(task)

            # Mark converted
            converted_opp = self.opportunity_repo.get_opportunity(opp.opportunity_id)
            if converted_opp:
                updated = type(converted_opp)(
                    opportunity_id=converted_opp.opportunity_id,
                    product_id=converted_opp.product_id,
                    workspace_id=converted_opp.workspace_id,
                    type=converted_opp.type,
                    title=converted_opp.title,
                    description=converted_opp.description,
                    evidence=converted_opp.evidence,
                    source=converted_opp.source,
                    confidence=converted_opp.confidence,
                    impact=converted_opp.impact,
                    urgency=converted_opp.urgency,
                    effort_estimate=converted_opp.effort_estimate,
                    risk=converted_opp.risk,
                    status=OpportunityStatus.CONVERTED_TO_TASK,
                    priority_score=converted_opp.priority_score,
                    rejection_reason=converted_opp.rejection_reason,
                    converted_task_id=task.task_id,
                    metadata=converted_opp.metadata,
                )
                self.opportunity_repo.save_opportunity(updated)

            tasks_generated.append(task.task_id)

        # 10. Record cycle results & audit
        summary = (
            f"Observed {product.name} ({observation.health_status}). "
            f"Detected {len(scored_opps)} opportunities ({len(qualified)} qualified). "
            f"Generated {len(tasks_generated)} autonomous tasks."
        )

        cycle_result = OperatorCycleResult(
            cycle_id=cycle_id,
            product_id=product_id,
            workspace_id=workspace_id,
            status="succeeded",
            observation=observation,
            opportunities_detected=len(scored_opps),
            opportunities_qualified=len(qualified),
            tasks_generated=tuple(tasks_generated),
            summary=summary,
            metadata={"budget": self.budget.max_tasks_per_cycle},
        )
        self.cycle_repo.save_cycle(cycle_result)

        self.audit_logger.record(
            actor_id=actor_id,
            action="operator.cycle_completed",
            result="succeeded",
            capability=Capability.OPERATOR_TRIGGER,
            metadata={
                "cycle_id": cycle_id,
                "product_id": product_id,
                "tasks_generated": tasks_generated,
                "opportunities_qualified": len(qualified),
            },
        )

        return cycle_result
