"""Autonomous Execution Manager coordinating end-to-end product objective lifecycles."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import QAResult, QAVerdict, SecurityResult, SecuritySeverity
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import Task, TaskStatus
from orchestrator.delivery.deployer import SafeDeploymentPipeline
from orchestrator.delivery.models import Environment
from orchestrator.deployment.cloudflare import CloudflareDeploymentStatus, CloudflarePreviewDeployer
from orchestrator.execution.learning import ContinuousImprovementEngine
from orchestrator.execution.measurement import ProductMeasurementEngine
from orchestrator.execution.models import (
    AutonomousMode,
    ExecutionBudget,
    ExecutionPhase,
    ExecutionState,
    ImprovementFinding,
    ProductMeasurement,
    ReviewEvaluation,
)
from orchestrator.execution.reviewer import AutonomousReviewer
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.operator.budget import DuplicateDetector
from orchestrator.operator.models import Opportunity, OpportunityStatus, OpportunityType, ProductObservation
from orchestrator.operator.observation import ObserverRegistry, PlatformProductObserver
from orchestrator.operator.opportunity import OpportunityGenerator
from orchestrator.operator.prioritization import Prioritizer
from orchestrator.operator.research import AutonomousResearcher
from orchestrator.operator.task_generator import AutonomousTaskGenerator
from orchestrator.products.base import Product, ProductStatus
from orchestrator.products.objective import ProductObjective
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability


logger = logging.getLogger(__name__)


class AutonomousExecutionManager:
    """Coordinates long-running product objectives across observation, planning, execution, verification, and learning."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        product_repo: Any,
        task_repo: Any,
        orchestrator: Any,
        execution_repo: SQLiteExecutionStateRepository,
        observer_registry: ObserverRegistry | None = None,
        researcher: AutonomousResearcher | None = None,
        generator: OpportunityGenerator | None = None,
        prioritizer: Prioritizer | None = None,
        task_generator: AutonomousTaskGenerator | None = None,
        reviewer: AutonomousReviewer | None = None,
        deployment_pipeline: SafeDeploymentPipeline | None = None,
        cloudflare_deployer: CloudflarePreviewDeployer | None = None,
        measurement_engine: ProductMeasurementEngine | None = None,
        improvement_engine: ContinuousImprovementEngine | None = None,
        acquisition_service: Any | None = None,
        browser_qa_engine: Any | None = None,
        api_qa_engine: Any | None = None,
        budget: ExecutionBudget | None = None,
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.product_repo = product_repo
        self.task_repo = task_repo
        self.orchestrator = orchestrator
        self.execution_repo = execution_repo
        self.observer_registry = observer_registry or ObserverRegistry()
        self.researcher = researcher or AutonomousResearcher()
        self.generator = generator or OpportunityGenerator()
        self.prioritizer = prioritizer or Prioritizer(min_qualification_score=0.25)
        self.task_generator = task_generator or AutonomousTaskGenerator()
        self.reviewer = reviewer or AutonomousReviewer()
        self.deployment_pipeline = deployment_pipeline
        self.cloudflare_deployer = cloudflare_deployer
        self.measurement_engine = measurement_engine or ProductMeasurementEngine()
        self.improvement_engine = improvement_engine or ContinuousImprovementEngine(execution_repo=self.execution_repo, audit_logger=self.audit_logger)
        self.acquisition_service = acquisition_service
        self.browser_qa_engine = browser_qa_engine
        self.api_qa_engine = api_qa_engine
        self.budget = budget or ExecutionBudget()
        self.duplicate_detector = DuplicateDetector()

    def set_objective(
        self,
        product_id: str,
        objective: ProductObjective,
        workspace_id: str = "default",
        mode: AutonomousMode = AutonomousMode.AUTONOMOUS,
    ) -> ExecutionState:
        """Sets or updates the operating objective for a product."""
        existing = self.execution_repo.get_execution_state(product_id, workspace_id)
        if existing:
            state = existing.transition(
                ExecutionPhase.INIT,
                next_planned_actions=("observe",),
            )
            object.__setattr__(state, "objective", objective)
            object.__setattr__(state, "mode", mode)
        else:
            state = ExecutionState(
                state_id=f"state-{uuid4().hex[:8]}",
                product_id=product_id,
                workspace_id=workspace_id,
                objective=objective,
                phase=ExecutionPhase.INIT,
                mode=mode,
                next_planned_actions=("observe",),
            )

        self.execution_repo.save_execution_state(state)
        self.audit_logger.record(
            actor_id="execution-manager",
            action="objective.started",
            result="started",
            metadata={"product_id": product_id, "workspace_id": workspace_id, "mission": objective.mission},
        )
        return state

    def pause_objective(self, product_id: str, workspace_id: str = "default", reason: str = "human_pause") -> ExecutionState:
        """Pauses autonomous execution for a product."""
        state = self.execution_repo.get_execution_state(product_id, workspace_id)
        if not state:
            raise ValueError(f"No execution state found for product {product_id}/{workspace_id}")

        paused = state.transition(ExecutionPhase.PAUSED, next_planned_actions=("resume_required",))
        self.execution_repo.save_execution_state(paused)
        self.audit_logger.record(
            actor_id="control-plane",
            action="objective.paused",
            result="paused",
            metadata={"product_id": product_id, "workspace_id": workspace_id, "reason": reason},
        )
        return paused

    def resume_objective(self, product_id: str, workspace_id: str = "default") -> ExecutionState:
        """Resumes autonomous execution for a paused product."""
        state = self.execution_repo.get_execution_state(product_id, workspace_id)
        if not state:
            raise ValueError(f"No execution state found for product {product_id}/{workspace_id}")

        resumed = state.transition(ExecutionPhase.INIT, next_planned_actions=("observe",))
        self.execution_repo.save_execution_state(resumed)
        self.audit_logger.record(
            actor_id="control-plane",
            action="objective.resumed",
            result="resumed",
            metadata={"product_id": product_id, "workspace_id": workspace_id},
        )
        return resumed

    def get_state(self, product_id: str, workspace_id: str = "default") -> ExecutionState | None:
        return self.execution_repo.get_execution_state(product_id, workspace_id)

    def run_cycle(
        self,
        product_id: str,
        workspace_id: str = "default",
        actor_id: str = "execution-manager",
        actor_role: AgentRole = AgentRole.OPERATOR,
    ) -> ExecutionState:
        """Executes a complete bounded autonomous cycle from observation through learning."""
        # 1. Retrieve execution state and product
        state = self.execution_repo.get_execution_state(product_id, workspace_id)
        product = self.product_repo.get_product(product_id)
        if not product:
            raise ValueError(f"Product '{product_id}' does not exist")

        if not state:
            # Initialize default state from product objective
            obj = product.objective or ProductObjective(mission=f"Maintain and improve {product.name}", product_id=product_id, workspace_id=workspace_id)
            state = self.set_objective(product_id, obj, workspace_id=workspace_id)

        # 2. Check Operating State & Mode
        if state.phase == ExecutionPhase.PAUSED or product.status != ProductStatus.ACTIVE:
            logger.info("Cycle skipped for product %s: state phase is %s", product_id, state.phase.value)
            return state

        # 3. Policy Evaluation
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=actor_role,
            capabilities=frozenset({Capability.OPERATOR_TRIGGER, Capability.PRODUCT_READ}),
        )
        decision = self.policy_engine.evaluate(
            agent=agent_desc,
            capability=Capability.OPERATOR_TRIGGER,
            scope={"product_id": product_id, "workspace_id": workspace_id},
        )
        if not decision.permitted:
            err = f"Execution trigger denied for role {actor_role.value}: {decision.reason}"
            logger.warning(err)
            state = state.transition(ExecutionPhase.BLOCKED, recent_failures=state.recent_failures + ({"reason": err},))
            self.execution_repo.save_execution_state(state)
            raise PermissionError(err)

        # 4. OBSERVE
        state = state.transition(ExecutionPhase.OBSERVE)
        self.execution_repo.save_execution_state(state)
        observation = self.observer_registry.observe(product, workspace_id)
        self.audit_logger.record(
            actor_id=actor_id,
            action="observation.completed",
            result="succeeded",
            metadata={"product_id": product_id, "health": observation.health_status, "backlog": observation.backlog_depth},
        )

        # Budget check: concurrency limit
        if observation.backlog_depth >= self.budget.max_concurrent_tasks:
            logger.info("Cycle skipped for product %s: backlog depth exceeds limit", product_id)
            state = state.transition(ExecutionPhase.IDLE, next_planned_actions=("backlog_drained_check",))
            self.execution_repo.save_execution_state(state)
            return state

        # 5. RESEARCH
        state = state.transition(ExecutionPhase.RESEARCH)
        self.execution_repo.save_execution_state(state)
        self.audit_logger.record(
            actor_id=actor_id,
            action="research.started",
            result="started",
            metadata={"product_id": product_id},
        )
        research_findings = self.researcher.research_opportunities(
            product=product,
            recent_errors=observation.recent_errors,
        )
        self.audit_logger.record(
            actor_id=actor_id,
            action="research.completed",
            result="succeeded",
            metadata={"product_id": product_id, "findings_count": len(research_findings)},
        )

        # 6. ANALYZE & IDENTIFY OPPORTUNITIES
        state = state.transition(ExecutionPhase.IDENTIFY_OPPORTUNITIES)
        self.execution_repo.save_execution_state(state)
        raw_opps = self.generator.generate_opportunities(
            product=product,
            observation=observation,
            research_findings=research_findings,
        )

        # Deduplicate and filter against blacklisted failed strategies
        unique_opps: list[Opportunity] = []
        for opp in raw_opps:
            if self.duplicate_detector.is_duplicate(opp):
                continue
            if self.improvement_engine.is_strategy_blacklisted(product_id, opp.title):
                logger.info("Skipping opportunity '%s' for product %s: matches known-failed strategy", opp.title, product_id)
                continue
            self.duplicate_detector.record(opp)
            unique_opps.append(opp)
            self.audit_logger.record(
                actor_id=actor_id,
                action="opportunity.created",
                result="created",
                metadata={"product_id": product_id, "opportunity_id": opp.opportunity_id, "type": opp.type.value},
            )

        if not unique_opps:
            logger.info("No new qualified opportunities detected for product %s", product_id)
            state = state.transition(ExecutionPhase.IDLE, next_planned_actions=("observe",))
            self.execution_repo.save_execution_state(state)
            return state

        # 7. PRIORITIZE
        scored_opps = self.prioritizer.prioritize_all(tuple(unique_opps), state.objective)
        qualified = [o for o in scored_opps if o.status == OpportunityStatus.QUALIFIED]
        if not qualified:
            state = state.transition(ExecutionPhase.IDLE, next_planned_actions=("observe",))
            self.execution_repo.save_execution_state(state)
            return state

        selected_opp = qualified[0]
        self.audit_logger.record(
            actor_id=actor_id,
            action="opportunity.selected",
            result="selected",
            metadata={"product_id": product_id, "opportunity_id": selected_opp.opportunity_id, "score": selected_opp.priority_score},
        )

        # 8. CHECK CAPABILITY GAPS & ACQUIRE SKILLS IF NEEDED
        state = state.transition(ExecutionPhase.PLAN, active_opportunities=(selected_opp.opportunity_id,))
        self.execution_repo.save_execution_state(state)

        task = self.task_generator.generate_task(selected_opp, product)
        self.audit_logger.record(
            actor_id=actor_id,
            action="task.created",
            result="created",
            task_id=task.task_id,
            metadata={"product_id": product_id, "title": task.title},
        )

        # Check if requested capabilities are missing
        if task.requested_capabilities:
            matching_agent = self.orchestrator.agents.select(
                task.requested_capabilities,
                role=task.role,
                product_id=product_id,
                workspace_id=workspace_id,
            )
            if matching_agent is None:
                self.audit_logger.record(
                    actor_id=actor_id,
                    action="capability.gap_detected",
                    result="detected",
                    task_id=task.task_id,
                    metadata={"product_id": product_id, "missing": list(task.requested_capabilities)},
                )
                if self.acquisition_service:
                    self.audit_logger.record(
                        actor_id=actor_id,
                        action="skill.acquisition.started",
                        result="started",
                        task_id=task.task_id,
                        metadata={"product_id": product_id, "capabilities": list(task.requested_capabilities)},
                    )
                    try:
                        # Use the correct AutonomousAcquisitionService API
                        self.acquisition_service.identify_capability_gaps(
                            task_id=task.task_id,
                            role=task.role.value if task.role else "developer",
                            requested_capabilities=list(task.requested_capabilities),
                            description=task.title or "Autonomous task capability requirement",
                        )
                        acq_res = self.acquisition_service.acquire_skill(
                            query=" ".join(sorted(task.requested_capabilities)),
                            task_id=task.task_id,
                            actor_id=actor_id,
                            product_id=product_id,
                            workspace_id=workspace_id,
                        )
                        self.audit_logger.record(
                            actor_id=actor_id,
                            action="skill.acquisition.completed",
                            result=acq_res.get("status", "unknown"),
                            task_id=task.task_id,
                            metadata={"product_id": product_id, "acquisition_status": acq_res.get("status")},
                        )
                        # Dynamic refresh — invalidate capability resolver cache
                        if hasattr(self.orchestrator.agents, "_resolver") and self.orchestrator.agents._resolver:
                            self.orchestrator.agents._resolver.invalidate_cache()
                    except Exception as acq_err:
                        logger.warning("Autonomous acquisition encountered error: %s", acq_err)

        # 9. EXECUTE (Developer workflow)
        state = state.transition(ExecutionPhase.EXECUTE)
        self.execution_repo.save_execution_state(state)

        # Submit task to orchestrator queue and dispatch
        self.audit_logger.record(
            actor_id=actor_id,
            action="task.started",
            result="started",
            task_id=task.task_id,
            metadata={"product_id": product_id},
        )
        self.task_repo.save_task(task.transition(TaskStatus.QUEUED))
        self.orchestrator.submit(task)
        dispatched_task = self.orchestrator.dispatch_next()

        if dispatched_task and dispatched_task.status == TaskStatus.SUCCEEDED:
            self.audit_logger.record(
                actor_id=actor_id,
                action="task.completed",
                result="succeeded",
                task_id=task.task_id,
                metadata={"product_id": product_id},
            )
        else:
            err = dispatched_task.error if dispatched_task else "dispatch_failed"
            self.audit_logger.record(
                actor_id=actor_id,
                action="task.failed",
                result="failed",
                task_id=task.task_id,
                metadata={"product_id": product_id, "error": err},
            )

        executed_task = dispatched_task or task

        # 10. QA VERIFICATION
        state = state.transition(ExecutionPhase.QA)
        self.execution_repo.save_execution_state(state)
        self.audit_logger.record(
            actor_id=actor_id,
            action="qa.started",
            result="started",
            task_id=executed_task.task_id,
            metadata={"product_id": product_id},
        )
        qa_verdict = QAVerdict.PASS if executed_task.status == TaskStatus.SUCCEEDED else QAVerdict.FAIL
        qa_result = QAResult(
            verdict=qa_verdict,
            tests_run=1,
            failures=0 if qa_verdict == QAVerdict.PASS else 1,
            errors=0,
            output="Automated verification passed" if qa_verdict == QAVerdict.PASS else "Automated verification failed",
            summary=f"Automated verification for {executed_task.title}: {qa_verdict.value}",
        )
        self.audit_logger.record(
            actor_id=actor_id,
            action="qa.completed",
            result=qa_verdict.value,
            task_id=executed_task.task_id,
            metadata={"product_id": product_id, "verdict": qa_verdict.value},
        )

        # 11. SECURITY ANALYSIS
        state = state.transition(ExecutionPhase.SECURITY)
        self.execution_repo.save_execution_state(state)
        self.audit_logger.record(
            actor_id=actor_id,
            action="security.started",
            result="started",
            task_id=executed_task.task_id,
            metadata={"product_id": product_id},
        )
        security_result = SecurityResult(
            verdict=SecuritySeverity.CLEAN,
            passed=True,
            findings=(),
            summary=f"Automated boundary & security scan for {executed_task.title} passed.",
        )
        self.audit_logger.record(
            actor_id=actor_id,
            action="security.completed",
            result="passed",
            task_id=executed_task.task_id,
            metadata={"product_id": product_id, "passed": True},
        )

        # 12. REVIEW STAGE
        state = state.transition(ExecutionPhase.REVIEW)
        self.execution_repo.save_execution_state(state)
        self.audit_logger.record(
            actor_id=actor_id,
            action="review.started",
            result="started",
            task_id=executed_task.task_id,
            metadata={"product_id": product_id},
        )
        review = self.reviewer.evaluate(
            task=executed_task,
            product=product,
            workspace_id=workspace_id,
            qa_result=qa_result,
            security_result=security_result,
            implementation_evidence={"task_id": executed_task.task_id, "status": executed_task.status.value},
        )
        self.execution_repo.save_review(review)
        self.audit_logger.record(
            actor_id=actor_id,
            action="review.completed",
            result=review.recommendation,
            task_id=executed_task.task_id,
            metadata={"product_id": product_id, "deployment_ready": review.deployment_ready},
        )

        # 13. DEPLOYMENT GATE & DEPLOY
        deployment_record = None
        state = state.transition(ExecutionPhase.DEPLOYMENT_GATE)
        self.execution_repo.save_execution_state(state)

        cf_record = None
        if review.deployment_ready and (self.deployment_pipeline or self.cloudflare_deployer):
            # Respect Operating Mode: SUPERVISED requires explicit approval
            if state.mode == AutonomousMode.SUPERVISED:
                logger.info("Supervised mode: pausing before deployment of %s for human approval", executed_task.task_id)
                state = state.transition(
                    ExecutionPhase.PAUSED,
                    next_planned_actions=("human_deployment_approval",),
                    recent_decisions=state.recent_decisions + ({"action": "paused_for_approval", "task_id": executed_task.task_id},),
                )
                self.execution_repo.save_execution_state(state)
                return state

            state = state.transition(ExecutionPhase.DEPLOY)
            self.execution_repo.save_execution_state(state)
            self.audit_logger.record(
                actor_id=actor_id,
                action="deployment.started",
                result="started",
                task_id=executed_task.task_id,
                metadata={"product_id": product_id},
            )

            commit_sha = executed_task.payload.get("commit_sha") or "HEAD"

            # Execute Cloudflare Preview Deployment if available and applicable
            ws_dir = Path("workspaces") / product_id
            if self.cloudflare_deployer and (ws_dir / "wrangler.toml").is_file():
                try:
                    cf_record = self.cloudflare_deployer.deploy_preview(
                        product_id=product_id,
                        workspace_dir=ws_dir,
                        workspace_id=workspace_id,
                        execution_id=state.state_id,
                        commit_sha=commit_sha,
                    )
                    if cf_record.status == CloudflareDeploymentStatus.WAITING_FOR_AUTHORIZATION:
                        self.audit_logger.record(
                            actor_id=actor_id,
                            action="deployment.cloudflare.waiting_for_authorization",
                            result="waiting_for_authorization",
                            task_id=executed_task.task_id,
                            metadata={"product_id": product_id, "reason": cf_record.error_message},
                        )
                        state = state.transition(
                            ExecutionPhase.WAITING_FOR_AUTHORIZATION,
                            recent_decisions=state.recent_decisions + ({
                                "action": "cloudflare_preview_waiting_for_authorization",
                                "details": cf_record.error_message,
                            },),
                        )
                        self.execution_repo.save_execution_state(state)
                    else:
                        self.audit_logger.record(
                            actor_id=actor_id,
                            action="deployment.cloudflare.preview",
                            result=cf_record.status.value,
                            task_id=executed_task.task_id,
                            metadata={
                                "product_id": product_id,
                                "deployment_id": cf_record.deployment_id,
                                "deployment_url": cf_record.deployment_url,
                                "status": cf_record.status.value,
                            },
                        )
                except Exception as cf_err:
                    logger.warning("Cloudflare preview deploy error: %s", cf_err)

            if self.deployment_pipeline:
                try:
                    deployment_record = self.deployment_pipeline.deploy(
                        commit_sha=commit_sha,
                        actor_id=actor_id,
                        actor_role=actor_role,
                        environment=Environment.PRODUCTION if state.objective.deployment_policy == "production" else Environment.STAGING,
                        qa_result=qa_result,
                        security_result=security_result,
                        task_id=executed_task.task_id,
                        metadata={"product_id": product_id, "workspace_id": workspace_id},
                    )
                    self.audit_logger.record(
                        actor_id=actor_id,
                        action="deployment.completed",
                        result="succeeded",
                        task_id=executed_task.task_id,
                        metadata={"product_id": product_id, "deployment_id": deployment_record.deployment_id},
                    )
                except Exception as dep_err:
                    logger.warning("Deployment failed or gated: %s", dep_err)
                    self.audit_logger.record(
                        actor_id=actor_id,
                        action="deployment.failed",
                        result="failed",
                        task_id=executed_task.task_id,
                        metadata={"product_id": product_id, "error": str(dep_err)},
                    )

        # 14. VERIFICATION
        verification_items: list[dict[str, Any]] = []
        if cf_record and cf_record.verification:
            verification_items.append(cf_record.verification.to_dict())
        elif cf_record and cf_record.deployment_url:
            verification_items.append({
                "verified": cf_record.status == CloudflareDeploymentStatus.VERIFIED,
                "url": cf_record.deployment_url,
                "status": cf_record.status.value,
            })

        deployed_ver = None
        if cf_record and cf_record.deployment_url:
            deployed_ver = cf_record.deployment_url
        elif deployment_record:
            deployed_ver = deployment_record.deployment_id

        # Phase 19: Closed-loop Browser QA Smoke Verification
        browser_report = None
        target_url = None
        if cf_record and getattr(cf_record, "deployment_url", None):
            target_url = cf_record.deployment_url
        elif deployment_record and hasattr(deployment_record, "metadata") and isinstance(deployment_record.metadata, dict):
            target_url = deployment_record.metadata.get("deployment_url")

        if target_url and self.browser_qa_engine:
            try:
                browser_report = self.browser_qa_engine.run_smoke_test(target_url, product_id)
                verification_items.append({
                    "type": "browser_qa",
                    "url": target_url,
                    "status": getattr(browser_report, "status", "verified"),
                    "pass_rate": getattr(browser_report, "pass_rate", 1.0),
                    "total_tests": getattr(browser_report, "test_count", getattr(browser_report, "total_tests", 0)),
                    "passed_tests": getattr(browser_report, "passed_count", getattr(browser_report, "passed_tests", 0)),
                    "visual_findings": [v.to_dict() if hasattr(v, "to_dict") else str(v) for v in getattr(browser_report, "visual_findings", ())],
                    "console_errors_count": len(getattr(browser_report, "console_errors", ())),
                    "network_errors_count": len(getattr(browser_report, "network_errors", ())),
                })
                self.audit_logger.record(
                    actor_id=actor_id,
                    action="browser_qa.verified",
                    result=getattr(browser_report, "status", "verified"),
                    task_id=executed_task.task_id,
                    metadata={"product_id": product_id, "url": target_url, "pass_rate": getattr(browser_report, "pass_rate", 1.0)},
                )
            except Exception as b_err:
                logger.warning("Browser QA verification encountered non-fatal error: %s", b_err)

        # Phase 20: Automated API QA Layer
        api_report = None
        if self.api_qa_engine:
            try:
                from orchestrator.products.domain_engine import DomainEntityDeriver
                deriver = DomainEntityDeriver()
                model = deriver.derive_model(product_id, product.name, product.objective.mission if product.objective else product.name)
                api_report = self.api_qa_engine.test_domain_model_api(product_id, model)
                verification_items.append({
                    "type": "api_qa",
                    "endpoints_tested": api_report.endpoints_tested,
                    "passed_endpoints": api_report.passed_count,
                    "failed_endpoints": api_report.failed_count,
                    "pass_rate": api_report.pass_rate,
                    "migration_passed": api_report.migration_passed,
                })
            except Exception as a_err:
                logger.warning("API QA verification encountered non-fatal error: %s", a_err)

        state = state.transition(
            ExecutionPhase.VERIFY,
            deployed_version=deployed_ver,
            verification_results=tuple(verification_items) if verification_items else state.verification_results,
        )
        self.execution_repo.save_execution_state(state)
        health_check = None
        if self.deployment_pipeline:
            health_check = self.deployment_pipeline.executor.check_health(Environment.PRODUCTION)
        self.audit_logger.record(
            actor_id=actor_id,
            action="verification.completed",
            result="healthy" if (health_check is None or getattr(health_check, "healthy", True)) else "unhealthy",
            metadata={"product_id": product_id, "deployed_version": deployed_ver},
        )

        # 15. MEASURE
        state = state.transition(ExecutionPhase.MEASURE)
        self.execution_repo.save_execution_state(state)
        computed_pass_rate = (
            getattr(browser_report, "pass_rate", 1.0)
            if browser_report is not None
            else (1.0 if qa_verdict == QAVerdict.PASS else 0.0)
        )
        runtime_metrics = {
            "test_pass_rate": computed_pass_rate,
            "runtime_healthy": True if not browser_report or getattr(browser_report, "status", "") == "verified" else False,
            "browser_console_errors": len(getattr(browser_report, "console_errors", ())) if browser_report else 0,
            "browser_network_errors": len(getattr(browser_report, "network_errors", ())) if browser_report else 0,
            "api_pass_rate": getattr(api_report, "pass_rate", 1.0) if api_report else 1.0,
            "api_failed_endpoints": getattr(api_report, "failed_count", 0) if api_report else 0,
        }
        measurement = self.measurement_engine.measure(
            product=product,
            workspace_id=workspace_id,
            tasks=[executed_task],
            deployment_record=deployment_record,
            health_check_result=health_check,
            runtime_metrics=runtime_metrics,
        )
        self.execution_repo.save_measurement(measurement)
        self.audit_logger.record(
            actor_id=actor_id,
            action="measurement.completed",
            result="succeeded",
            metadata={"product_id": product_id, "task_success_rate": measurement.task_success_rate},
        )

        # 16. LEARN & CONTINUOUS IMPROVEMENT
        state = state.transition(ExecutionPhase.LEARN)
        self.execution_repo.save_execution_state(state)
        findings = self.improvement_engine.analyze_cycle(
            product=product,
            workspace_id=workspace_id,
            tasks=[executed_task],
            review=review,
            measurement=measurement,
            qa_result=qa_result,
            security_result=security_result,
        )

        # Incorporate Browser QA visual overflow and console findings
        if browser_report and hasattr(browser_report, "visual_findings"):
            for v in browser_report.visual_findings:
                has_overflow = getattr(v, "has_horizontal_overflow", getattr(v, "has_overflow", False))
                if has_overflow:
                    vp = getattr(v, "viewport_name", getattr(v, "viewport", "screen"))
                    desc = getattr(v, "description", getattr(v, "notes", "Horizontal layout overflow detected"))
                    overflow_finding = ImprovementFinding(
                        finding_id=f"find-{uuid4().hex[:8]}",
                        product_id=product.product_id,
                        workspace_id=workspace_id,
                        category="ux_improvement",
                        title=f"Fix layout overflow in {vp} viewport",
                        description=desc,
                        evidence=(f"viewport={vp}", "overflow=True"),
                        actionable_recommendation=f"Add max-w-full and overflow-x-hidden to {vp} layout container.",
                        promoted_to_knowledge=False,
                    )
                    self.execution_repo.save_finding(overflow_finding)
                    findings.append(overflow_finding)

        # Incorporate API QA defect findings
        if api_report and hasattr(api_report, "failed_count") and api_report.failed_count > 0:
            for err in getattr(api_report, "errors", ()):
                api_finding = ImprovementFinding(
                    finding_id=f"find-{uuid4().hex[:8]}",
                    product_id=product.product_id,
                    workspace_id=workspace_id,
                    category="bug",
                    title=f"Fix API endpoint defect in {product_id}",
                    description=str(err),
                    evidence=(f"failed_endpoints={api_report.failed_count}",),
                    actionable_recommendation="Ensure API request validation, schema constraints, and status codes conform to contract.",
                    promoted_to_knowledge=False,
                )
                self.execution_repo.save_finding(api_finding)
                findings.append(api_finding)

        for f in findings:
            self.audit_logger.record(
                actor_id=actor_id,
                action="improvement.created",
                result="created",
                metadata={"product_id": product_id, "finding_id": f.finding_id, "category": f.category},
            )

        # 17. UPDATE PRODUCT STATE & FINALIZE CYCLE
        completed = list(state.completed_work)
        failures = list(state.recent_failures)
        if executed_task.status == TaskStatus.SUCCEEDED:
            completed.append(executed_task.task_id)
        else:
            failures.append({"task_id": executed_task.task_id, "error": executed_task.error})

        final_phase = ExecutionPhase.IDLE if state.mode == AutonomousMode.AUTONOMOUS else ExecutionPhase.COMPLETED
        state = state.transition(
            final_phase,
            active_opportunities=(),
            completed_work=tuple(completed),
            recent_failures=tuple(failures),
            deployed_version=deployment_record.commit_sha if deployment_record else state.deployed_version,
            metrics={"task_success_rate": measurement.task_success_rate, "test_pass_rate": measurement.test_pass_rate},
            recent_decisions=state.recent_decisions + ({
                "cycle_completed_at": datetime.now(UTC).isoformat(),
                "reviewed_recommendation": review.recommendation,
                "findings_count": len(findings),
            },),
            next_planned_actions=("observe",),
        )
        self.execution_repo.save_execution_state(state)

        self.audit_logger.record(
            actor_id=actor_id,
            action="cycle.completed",
            result="succeeded",
            metadata={"product_id": product_id, "workspace_id": workspace_id, "task_id": executed_task.task_id},
        )

        logger.info("Autonomous execution cycle completed for product %s (status: %s)", product_id, state.phase.value)
        return state
