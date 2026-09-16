"""Autonomous evidence-based Reviewer assessing objective alignment, QA, security, and scope."""

from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.core.engineering import QAResult, QAVerdict, SecurityResult, SecuritySeverity
from orchestrator.core.task import Task
from orchestrator.execution.models import ReviewEvaluation
from orchestrator.products.base import Product

logger = logging.getLogger(__name__)


class AutonomousReviewer:
    """Evidence-based evaluation stage verifying that work is compliant and deployment-ready."""

    def evaluate(
        self,
        *,
        task: Task,
        product: Product,
        workspace_id: str = "default",
        qa_result: QAResult | None = None,
        security_result: SecurityResult | None = None,
        implementation_evidence: Mapping[str, Any] | None = None,
    ) -> ReviewEvaluation:
        review_id = f"rev-{uuid4().hex[:8]}"
        findings: list[str] = []

        # 1. Objective Alignment Check
        objective_aligned = True
        if product.objective:
            # Check excluded areas
            desc = getattr(task, "description", "") or (task.payload.get("description", "") if hasattr(task, "payload") and isinstance(task.payload, (dict, Mapping)) else "")
            for exc in product.objective.excluded_areas:
                if exc.lower() in task.title.lower() or (desc and exc.lower() in str(desc).lower()):
                    objective_aligned = False
                    findings.append(f"Task overlaps with excluded area '{exc}'")
                    break

        # 2. Scope Compliance Check
        scope_compliant = True
        if task.product_id and task.product_id != product.product_id:
            scope_compliant = False
            findings.append(f"Task product_id '{task.product_id}' mismatches product '{product.product_id}'")
        if task.workspace_id and task.workspace_id != workspace_id:
            scope_compliant = False
            findings.append(f"Task workspace_id '{task.workspace_id}' mismatches workspace '{workspace_id}'")

        # 3. Implementation Evidence Check
        implementation_verified = False
        evidence = dict(implementation_evidence or {})
        if task.status.value in ("succeeded", "completed") or evidence.get("commit_sha") or evidence.get("diff") or evidence.get("output") or evidence.get("summary"):
            implementation_verified = True
        else:
            findings.append("No verifiable implementation evidence produced")

        # 4. QA Verification Check
        qa_passed = True
        if qa_result is not None:
            if hasattr(qa_result, "verdict") and qa_result.verdict != QAVerdict.PASS:
                qa_passed = False
                findings.append(f"QA failed with verdict: {qa_result.verdict.value}")
            elif hasattr(qa_result, "failed_tests") and len(qa_result.failed_tests) > 0:
                qa_passed = False
                findings.append(f"QA reported {len(qa_result.failed_tests)} failing test(s)")
            elif hasattr(qa_result, "passed") and not qa_result.passed:
                qa_passed = False
                findings.append("QA evaluation reported not passed")

        # 5. Security Verification Check
        security_passed = True
        if security_result is not None:
            if hasattr(security_result, "findings") and security_result.findings:
                critical_or_high = [
                    f for f in security_result.findings
                    if getattr(f, "severity", None) in (SecuritySeverity.CRITICAL, SecuritySeverity.HIGH)
                ]
                if critical_or_high:
                    security_passed = False
                    findings.append(f"Security reported {len(critical_or_high)} critical/high vulnerability(ies)")
            elif hasattr(security_result, "passed") and not security_result.passed:
                security_passed = False
                findings.append("Security analysis reported not passed")

        # 6. Recommendation & Deployment Readiness
        deployment_ready = (
            objective_aligned and
            scope_compliant and
            implementation_verified and
            qa_passed and
            security_passed
        )

        if deployment_ready:
            recommendation = "approve"
        elif not qa_passed or not implementation_verified:
            recommendation = "remediate"
        else:
            recommendation = "reject"

        review = ReviewEvaluation(
            review_id=review_id,
            product_id=product.product_id,
            workspace_id=workspace_id,
            objective_aligned=objective_aligned,
            implementation_verified=implementation_verified,
            qa_passed=qa_passed,
            security_passed=security_passed,
            scope_compliant=scope_compliant,
            deployment_ready=deployment_ready,
            findings=tuple(findings),
            recommendation=recommendation,
        )

        logger.info(
            "Review evaluated for task %s (product=%s): recommendation=%s, ready=%s",
            task.task_id, product.product_id, recommendation, deployment_ready
        )
        return review
