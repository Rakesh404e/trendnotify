"""Engineering review workflow and bounded remediation loops."""

from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentRole
from orchestrator.core.engineering import (
    EngineeringReview,
    ImplementationResult,
    QAResult,
    QAVerdict,
    RemediationRequest,
    SecurityResult,
    SecuritySeverity,
)
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class EngineeringReviewWorkflow:
    """Coordinates Developer -> QA -> Security -> Review loop with bounded remediation."""

    def __init__(
        self,
        orchestrator: Any,
        *,
        max_remediation_rounds: int = 3,
    ) -> None:
        self.orchestrator = orchestrator
        self.max_remediation_rounds = max_remediation_rounds

    def execute_engineering_loop(
        self,
        *,
        task_id: str,
        title: str,
        file_modifications: Mapping[str, str],
        branch_name: str | None = None,
        test_target: str | None = None,
    ) -> EngineeringReview:
        branch = branch_name or f"feat/{task_id[:8]}"
        remediation_round = 0
        current_modifications = dict(file_modifications)

        while remediation_round <= self.max_remediation_rounds:
            logger.info("Engineering loop task %s: Round %d/%d", task_id, remediation_round, self.max_remediation_rounds)

            dev_task = Task.create(
                title=f"Implement {title}",
                role=AgentRole.DEVELOPER,
                requested_capabilities=frozenset({
                    Capability.GITHUB_READ,
                    Capability.GITHUB_CREATE_BRANCH,
                    Capability.GITHUB_COMMIT,
                }),
                payload={
                    "branch_name": branch,
                    "commit_message": f"feat: {title} (round {remediation_round})",
                    "file_modifications": current_modifications,
                    "test_target": test_target,
                },
                parent_task_id=task_id,
            )
            self.orchestrator.submit(dev_task)
            self.orchestrator.dispatch_next()
            dev_result_task = self.orchestrator.get_task(dev_task.task_id)

            if not dev_result_task or dev_result_task.status != TaskStatus.SUCCEEDED:
                return EngineeringReview(
                    review_id=str(uuid4()),
                    task_id=task_id,
                    branch_name=branch,
                    approved=False,
                    status="terminal_failure",
                    summary="Developer agent execution failed to apply changes",
                    remediation_rounds=remediation_round,
                )

            qa_task = Task.create(
                title=f"QA Verification for {title}",
                role=AgentRole.QA,
                requested_capabilities=frozenset({Capability.GITHUB_READ}),
                payload={"test_target": test_target},
                parent_task_id=task_id,
            )
            self.orchestrator.submit(qa_task)
            self.orchestrator.dispatch_next()
            qa_result_task = self.orchestrator.get_task(qa_task.task_id)

            sec_task = Task.create(
                title=f"Security Review for {title}",
                role=AgentRole.SECURITY,
                requested_capabilities=frozenset({Capability.GITHUB_READ}),
                payload={"files": list(current_modifications.keys())},
                parent_task_id=task_id,
            )
            self.orchestrator.submit(sec_task)
            self.orchestrator.dispatch_next()
            sec_result_task = self.orchestrator.get_task(sec_task.task_id)

            qa_passed = (qa_result_task is not None and qa_result_task.status == TaskStatus.SUCCEEDED)
            sec_passed = (sec_result_task is not None and sec_result_task.status == TaskStatus.SUCCEEDED)

            if qa_passed and sec_passed:
                return EngineeringReview(
                    review_id=str(uuid4()),
                    task_id=task_id,
                    branch_name=branch,
                    approved=True,
                    status="approved",
                    summary="All QA and Security checks passed cleanly. Ready for approval.",
                    remediation_rounds=remediation_round,
                )

            remediation_round += 1
            if remediation_round > self.max_remediation_rounds:
                return EngineeringReview(
                    review_id=str(uuid4()),
                    task_id=task_id,
                    branch_name=branch,
                    approved=False,
                    status="terminal_failure",
                    summary=f"Terminal failure: Maximum remediation rounds ({self.max_remediation_rounds}) exceeded without passing QA/Security.",
                    remediation_rounds=remediation_round - 1,
                )

            rem_request = RemediationRequest(
                remediation_id=str(uuid4()),
                task_id=task_id,
                round_number=remediation_round,
                max_rounds=self.max_remediation_rounds,
                qa_issues=(qa_result_task.error,) if (qa_result_task and qa_result_task.error) else (),
                security_issues=(sec_result_task.error,) if (sec_result_task and sec_result_task.error) else (),
                target_agent="developer",
                instructions="Address QA test failures and security findings in the feature branch.",
            )
            logger.info("Remediation request generated: %s", rem_request.remediation_id)

        return EngineeringReview(
            review_id=str(uuid4()),
            task_id=task_id,
            branch_name=branch,
            approved=False,
            status="terminal_failure",
            summary="Review loop terminated without approval",
            remediation_rounds=remediation_round,
        )
