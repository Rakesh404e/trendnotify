"""Bounded Autonomous Self-Improvement Loop for Post-Deployment Product Operation.

Coordinates continuous observation -> diagnosis -> fix -> deploy -> re-verify cycles
with strict bounding limits, regression detection, and SSRF/authorization protection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
from typing import TYPE_CHECKING, Any, Callable
from uuid import uuid4

if TYPE_CHECKING:
    from orchestrator.browser.driver import PlaywrightBrowserDriver
    from orchestrator.browser.qa_engine import BrowserQAEngine, BrowserQAReport
    from orchestrator.browser.target_allowlist import BrowserTargetAuthorizer

from orchestrator.operator.budget import OperatorBudget
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType
from orchestrator.operator.opportunity import OpportunityGenerator
from orchestrator.products.base import Product

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ImprovementCycleRecord:
    """Record of an individual iteration in the bounded improvement loop."""

    cycle_number: int
    target_url: str
    qa_report: BrowserQAReport
    opportunities_generated: tuple[Opportunity, ...]
    remediation_applied: str | None
    remediation_success: bool
    status: str  # "all_passed", "remediation_pending", "remediation_completed", "failed", "regression"
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_number": self.cycle_number,
            "target_url": self.target_url,
            "qa_report": self.qa_report.to_dict(),
            "opportunities_generated": [o.to_dict() for o in self.opportunities_generated],
            "remediation_applied": self.remediation_applied,
            "remediation_success": self.remediation_success,
            "status": self.status,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class ImprovementLoopResult:
    """Overall outcome of bounded autonomous self-improvement execution."""

    loop_id: str
    product_id: str
    target_url: str
    initial_pass_rate: float
    final_pass_rate: float
    cycles_executed: int
    total_fixes_applied: int
    terminated_reason: str  # "all_tests_passed", "max_cycles_reached", "max_fixes_reached", "regression_detected", "unauthorized_target", "browser_unavailable"
    success: bool
    cycle_records: tuple[ImprovementCycleRecord, ...]
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "loop_id": self.loop_id,
            "product_id": self.product_id,
            "target_url": self.target_url,
            "initial_pass_rate": self.initial_pass_rate,
            "final_pass_rate": self.final_pass_rate,
            "cycles_executed": self.cycles_executed,
            "total_fixes_applied": self.total_fixes_applied,
            "terminated_reason": self.terminated_reason,
            "success": self.success,
            "cycle_records": [c.to_dict() for c in self.cycle_records],
            "timestamp": self.timestamp.isoformat(),
        }


class AutonomousImprovementSupervisor:
    """Supervises bounded post-deployment QA and automated self-improvement cycles."""

    def __init__(
        self,
        qa_engine: Any | None = None,
        authorizer: Any | None = None,
        budget: OperatorBudget | None = None,
        opportunity_generator: OpportunityGenerator | None = None,
    ) -> None:
        if authorizer is None:
            from orchestrator.browser.target_allowlist import BrowserTargetAuthorizer
            self.authorizer = BrowserTargetAuthorizer()
        else:
            self.authorizer = authorizer

        if qa_engine is None:
            from orchestrator.browser.driver import PlaywrightBrowserDriver
            from orchestrator.browser.qa_engine import BrowserQAEngine
            self.qa_engine = BrowserQAEngine(driver=PlaywrightBrowserDriver(authorizer=self.authorizer))
        else:
            self.qa_engine = qa_engine

        self.budget = budget or OperatorBudget()
        self.opportunity_generator = opportunity_generator or OpportunityGenerator()

    def run_loop(
        self,
        product: Product,
        target_url: str,
        *,
        deployment_id: str = "dep-auto",
        workspace_id: str = "default",
        remediation_handler: Callable[[Opportunity], bool] | None = None,
        redeploy_handler: Callable[[], str | None] | None = None,
    ) -> ImprovementLoopResult:
        """Executes bounded self-improvement loop up to safety budget limits."""
        loop_id = f"loop-{uuid4().hex[:8]}"
        cycle_records: list[ImprovementCycleRecord] = []
        fixes_applied = 0
        current_url = target_url
        initial_pass_rate = 0.0
        final_pass_rate = 0.0
        previous_failures = -1

        # Register target URL before execution
        is_auth, auth_err = self.authorizer.authorize_target(current_url, product.product_id)
        if not is_auth:
            return ImprovementLoopResult(
                loop_id=loop_id,
                product_id=product.product_id,
                target_url=current_url,
                initial_pass_rate=0.0,
                final_pass_rate=0.0,
                cycles_executed=0,
                total_fixes_applied=0,
                terminated_reason="unauthorized_target",
                success=False,
                cycle_records=(),
            )

        for cycle_idx in range(1, self.budget.max_autonomous_improvement_cycles + 1):
            logger.info("Starting improvement cycle %d/%d for product %s", cycle_idx, self.budget.max_autonomous_improvement_cycles, product.product_id)

            # 1. Run browser QA
            qa_report = self.qa_engine.run_qa_suite(
                product_id=product.product_id,
                target_url=current_url,
                deployment_id=f"{deployment_id}-c{cycle_idx}",
                workspace_id=workspace_id,
            )

            if cycle_idx == 1:
                initial_pass_rate = qa_report.pass_rate
            final_pass_rate = qa_report.pass_rate

            # Handle browser capability unavailable
            if qa_report.status == "unavailable":
                cycle_records.append(
                    ImprovementCycleRecord(
                        cycle_number=cycle_idx,
                        target_url=current_url,
                        qa_report=qa_report,
                        opportunities_generated=(),
                        remediation_applied=None,
                        remediation_success=False,
                        status="failed",
                    )
                )
                return ImprovementLoopResult(
                    loop_id=loop_id,
                    product_id=product.product_id,
                    target_url=current_url,
                    initial_pass_rate=initial_pass_rate,
                    final_pass_rate=final_pass_rate,
                    cycles_executed=cycle_idx,
                    total_fixes_applied=fixes_applied,
                    terminated_reason="browser_unavailable",
                    success=False,
                    cycle_records=tuple(cycle_records),
                )

            # 2. Check regression (failure count grew compared to previous cycle)
            current_failures = qa_report.failed_count
            if previous_failures != -1 and current_failures > previous_failures:
                logger.warning("Regression detected: failed tests increased from %d to %d", previous_failures, current_failures)
                cycle_records.append(
                    ImprovementCycleRecord(
                        cycle_number=cycle_idx,
                        target_url=current_url,
                        qa_report=qa_report,
                        opportunities_generated=(),
                        remediation_applied=None,
                        remediation_success=False,
                        status="regression",
                    )
                )
                return ImprovementLoopResult(
                    loop_id=loop_id,
                    product_id=product.product_id,
                    target_url=current_url,
                    initial_pass_rate=initial_pass_rate,
                    final_pass_rate=final_pass_rate,
                    cycles_executed=cycle_idx,
                    total_fixes_applied=fixes_applied,
                    terminated_reason="regression_detected",
                    success=False,
                    cycle_records=tuple(cycle_records),
                )

            previous_failures = current_failures

            # 3. Check if all tests passed
            if qa_report.failed_count == 0 and qa_report.status == "verified":
                cycle_records.append(
                    ImprovementCycleRecord(
                        cycle_number=cycle_idx,
                        target_url=current_url,
                        qa_report=qa_report,
                        opportunities_generated=(),
                        remediation_applied=None,
                        remediation_success=True,
                        status="all_passed",
                    )
                )
                return ImprovementLoopResult(
                    loop_id=loop_id,
                    product_id=product.product_id,
                    target_url=current_url,
                    initial_pass_rate=initial_pass_rate,
                    final_pass_rate=final_pass_rate,
                    cycles_executed=cycle_idx,
                    total_fixes_applied=fixes_applied,
                    terminated_reason="all_tests_passed",
                    success=True,
                    cycle_records=tuple(cycle_records),
                )

            # 4. Generate candidate opportunities from findings
            opps = qa_report.opportunities
            if not opps:
                # If report had no direct opportunities, generate from mock observation
                from orchestrator.operator.models import ProductObservation
                obs = ProductObservation(
                    product_id=product.product_id,
                    workspace_id=workspace_id,
                    metrics={"browser_qa": qa_report.to_dict()},
                )
                opps = self.opportunity_generator.generate_opportunities(product, obs)

            # 5. Check if fixes limit reached
            if fixes_applied >= self.budget.max_fixes_per_deployment:
                cycle_records.append(
                    ImprovementCycleRecord(
                        cycle_number=cycle_idx,
                        target_url=current_url,
                        qa_report=qa_report,
                        opportunities_generated=tuple(opps),
                        remediation_applied=None,
                        remediation_success=False,
                        status="failed",
                    )
                )
                return ImprovementLoopResult(
                    loop_id=loop_id,
                    product_id=product.product_id,
                    target_url=current_url,
                    initial_pass_rate=initial_pass_rate,
                    final_pass_rate=final_pass_rate,
                    cycles_executed=cycle_idx,
                    total_fixes_applied=fixes_applied,
                    terminated_reason="max_fixes_reached",
                    success=False,
                    cycle_records=tuple(cycle_records),
                )

            # 6. Apply remediation
            remediation_success = False
            remediation_desc = None
            if remediation_handler and opps:
                target_opp = opps[0]
                remediation_desc = f"Remediate: {target_opp.title}"
                try:
                    remediation_success = remediation_handler(target_opp)
                    if remediation_success:
                        fixes_applied += 1
                except Exception as r_err:
                    logger.error("Remediation execution failed: %s", r_err)
                    remediation_success = False

            # Redeploy if redeploy_handler provided and remediation was successful
            if remediation_success and redeploy_handler:
                try:
                    new_url = redeploy_handler()
                    if new_url:
                        current_url = new_url
                        self.authorizer.register_target(
                            product_id=product.product_id,
                            base_url=current_url,
                            deployment_id=f"{deployment_id}-c{cycle_idx+1}",
                            workspace_id=workspace_id,
                        )
                except Exception as d_err:
                    logger.error("Redeployment failed: %s", d_err)

            cycle_records.append(
                ImprovementCycleRecord(
                    cycle_number=cycle_idx,
                    target_url=current_url,
                    qa_report=qa_report,
                    opportunities_generated=tuple(opps),
                    remediation_applied=remediation_desc,
                    remediation_success=remediation_success,
                    status="remediation_completed" if remediation_success else "remediation_pending",
                )
            )

            # If no remediation handler or fix failed, we cannot make progress
            if not remediation_success:
                break

        return ImprovementLoopResult(
            loop_id=loop_id,
            product_id=product.product_id,
            target_url=current_url,
            initial_pass_rate=initial_pass_rate,
            final_pass_rate=final_pass_rate,
            cycles_executed=len(cycle_records),
            total_fixes_applied=fixes_applied,
            terminated_reason="max_cycles_reached",
            success=final_pass_rate == 1.0,
            cycle_records=tuple(cycle_records),
        )
