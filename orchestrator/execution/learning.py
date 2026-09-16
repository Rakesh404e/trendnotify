"""Continuous Improvement and Learning Engine for autonomous procedure promotion and failure avoidance."""

from __future__ import annotations

import logging
from typing import Any, Sequence
from uuid import uuid4

from orchestrator.core.engineering import QAResult, SecurityResult
from orchestrator.core.task import Task, TaskStatus
from orchestrator.execution.models import FailedStrategyRecord, ImprovementFinding, ProductMeasurement, ReviewEvaluation
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.products.base import Product
from orchestrator.security.audit import AuditLogger
from orchestrator.skills.models import KnowledgeItem, KnowledgeSourceType, SkillTrustLevel

logger = logging.getLogger(__name__)


class ContinuousImprovementEngine:
    """Analyzes execution outcomes, records failure lessons, and promotes proven procedures to internal knowledge."""

    def __init__(
        self,
        *,
        execution_repo: SQLiteExecutionStateRepository,
        knowledge_repo: Any | None = None,
        skill_repo: Any | None = None,
        audit_logger: AuditLogger | None = None,
        min_evidence_threshold: int = 2,
    ) -> None:
        self.execution_repo = execution_repo
        self.knowledge_repo = knowledge_repo
        self.skill_repo = skill_repo
        self.audit_logger = audit_logger
        self.min_evidence_threshold = min_evidence_threshold
        # In-memory tracking of successful procedure runs per (product_id, approach)
        self._procedure_success_counts: dict[tuple[str, str], int] = {}

    def is_strategy_blacklisted(self, product_id: str, approach: str) -> bool:
        """Returns True if the given approach has been recorded as a known-failed strategy."""
        return self.execution_repo.is_failed_strategy(product_id, approach)

    def analyze_cycle(
        self,
        *,
        product: Product,
        workspace_id: str = "default",
        tasks: Sequence[Task] = (),
        review: ReviewEvaluation | None = None,
        measurement: ProductMeasurement | None = None,
        qa_result: QAResult | None = None,
        security_result: SecurityResult | None = None,
    ) -> list[ImprovementFinding]:
        findings: list[ImprovementFinding] = []

        # 1. Analyze Task Failures and Record Failed Strategies
        for task in tasks:
            if task.status in (TaskStatus.FAILED, TaskStatus.CANCELLED):
                failure_reason = task.error or (task.result.summary if task.result else "task_failed")
                approach = task.title

                # Record failure strategy to prevent repeated attempts
                fail_record = FailedStrategyRecord(
                    strategy_id=f"fail-{uuid4().hex[:8]}",
                    product_id=product.product_id,
                    task_type=task.role.value if task.role else "general",
                    approach=approach,
                    failure_reason=failure_reason,
                    stage="execution",
                    error_class="ExecutionFailure",
                    remediation_attempted=None,
                )
                self.execution_repo.record_failed_strategy(fail_record)

                finding = ImprovementFinding(
                    finding_id=f"find-{uuid4().hex[:8]}",
                    product_id=product.product_id,
                    workspace_id=workspace_id,
                    category="failed_approach",
                    title=f"Failed Execution: {task.title}",
                    description=f"Task {task.task_id} failed with error: {failure_reason}",
                    evidence=(f"error={failure_reason}", f"status={task.status.value}"),
                    actionable_recommendation=f"Avoid identical approach for '{approach}'. Consider alternative decomposition.",
                    promoted_to_knowledge=False,
                )
                self.execution_repo.save_finding(finding)
                findings.append(finding)

                if self.audit_logger:
                    self.audit_logger.record(
                        actor_id="improvement-engine",
                        action="learning.failed_strategy_recorded",
                        result="recorded",
                        task_id=task.task_id,
                        metadata={"product_id": product.product_id, "approach": approach, "error": failure_reason},
                    )

            elif task.status == TaskStatus.SUCCEEDED:
                # 2. Analyze Successful Procedures & Evaluate Learned Promotion
                approach = task.title
                key = (product.product_id, approach)
                self._procedure_success_counts[key] = self._procedure_success_counts.get(key, 0) + 1
                success_count = self._procedure_success_counts[key]

                promoted = False
                # Promote to internal knowledge if threshold reached and knowledge repo is available
                if success_count >= self.min_evidence_threshold and self.knowledge_repo:
                    knowledge_id = f"know-{uuid4().hex[:8]}"
                    knowledge_item = KnowledgeItem(
                        knowledge_id=knowledge_id,
                        title=f"Validated Procedure: {approach}",
                        publisher="TrendNotify Continuous Improvement Engine",
                        source_url=f"internal://procedures/{product.product_id}/{task.task_id}",
                        source_type=KnowledgeSourceType.OFFICIAL_DOCS,
                        relevant_section=task.title,
                        summary=f"Automated procedure validated across {success_count} successful executions.",
                        provenance="learned_procedure",
                        trust_level=SkillTrustLevel.INTERNAL,
                        tags=["learned_procedure", "automated_improvement", product.product_id],
                        product_id=product.product_id,
                        workspace_id=workspace_id,
                    )
                    try:
                        self.knowledge_repo.save_knowledge(knowledge_item)
                        promoted = True
                        logger.info("Promoted procedure '%s' to internal knowledge %s", approach, knowledge_id)
                        if self.audit_logger:
                            self.audit_logger.record(
                                actor_id="improvement-engine",
                                action="learning.procedure_promoted",
                                result="promoted",
                                task_id=task.task_id,
                                metadata={"product_id": product.product_id, "knowledge_id": knowledge_id, "evidence_count": success_count},
                            )
                    except Exception as err:
                        logger.warning("Failed to promote knowledge item: %s", err)

                finding = ImprovementFinding(
                    finding_id=f"find-{uuid4().hex[:8]}",
                    product_id=product.product_id,
                    workspace_id=workspace_id,
                    category="successful_procedure",
                    title=f"Validated Procedure: {approach}",
                    description=f"Procedure successfully executed (count={success_count}, threshold={self.min_evidence_threshold}).",
                    evidence=(f"success_count={success_count}", f"task_id={task.task_id}"),
                    actionable_recommendation="Adopt as standardized workflow pattern.",
                    promoted_to_knowledge=promoted,
                )
                self.execution_repo.save_finding(finding)
                findings.append(finding)

        # 3. Analyze Review & Measurement Gaps
        if review and not review.deployment_ready:
            finding = ImprovementFinding(
                finding_id=f"find-{uuid4().hex[:8]}",
                product_id=product.product_id,
                workspace_id=workspace_id,
                category="reliability",
                title="Review Gate Blocked Deployment",
                description=f"Review recommendation was '{review.recommendation}' due to: {', '.join(review.findings)}",
                evidence=tuple(review.findings),
                actionable_recommendation="Address review findings before re-submitting for deployment.",
                promoted_to_knowledge=False,
            )
            self.execution_repo.save_finding(finding)
            findings.append(finding)

        if measurement and measurement.task_success_rate < 0.8:
            finding = ImprovementFinding(
                finding_id=f"find-{uuid4().hex[:8]}",
                product_id=product.product_id,
                workspace_id=workspace_id,
                category="performance",
                title="Low Task Success Rate Detected",
                description=f"Cycle task success rate was {measurement.task_success_rate:.2%}, below operational threshold 80%.",
                evidence=(f"rate={measurement.task_success_rate}",),
                actionable_recommendation="Inspect recent task failures and review agent capability bindings.",
                promoted_to_knowledge=False,
            )
            self.execution_repo.save_finding(finding)
            findings.append(finding)

        return findings
