"""Safe deployment pipeline with pre-checks, health verification, and bounded rollback."""

from __future__ import annotations

import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import QAResult, QAVerdict, SecurityResult, SecuritySeverity
from orchestrator.core.policy import ApprovalStore, PolicyEngine
from orchestrator.delivery.models import (
    DeploymentConfig,
    DeploymentRecord,
    DeploymentStatus,
    Environment,
    HealthCheckResult,
)
from orchestrator.persistence.interfaces import DeploymentRepository
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.security.redaction import redact_value

logger = logging.getLogger(__name__)


class DeploymentExecutor(Protocol):
    """Protocol for executing deployment operations against a target environment."""
    def deploy_version(self, commit_sha: str, environment: Environment) -> bool: ...
    def rollback_version(self, commit_sha: str, environment: Environment) -> bool: ...
    def check_health(self, environment: Environment) -> HealthCheckResult: ...


class LocalGitDeploymentExecutor:
    """Default deployment executor for local repository or EC2 instance."""

    def __init__(
        self,
        repo_dir: Path | str,
        *,
        health_checker: Callable[[Environment], HealthCheckResult] | None = None,
    ) -> None:
        self.repo_dir = Path(repo_dir).resolve()
        self.health_checker = health_checker or self._default_health_check

    def _default_health_check(self, environment: Environment) -> HealthCheckResult:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        healthy = (res.returncode == 0)
        return HealthCheckResult(
            healthy=healthy,
            endpoint="local_git_head",
            status_code=200 if healthy else 500,
            message="Git repo readable" if healthy else f"Git error: {res.stderr}",
        )

    def deploy_version(self, commit_sha: str, environment: Environment) -> bool:
        res = subprocess.run(
            ["git", "cat-file", "-t", commit_sha],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == "commit"

    def rollback_version(self, commit_sha: str, environment: Environment) -> bool:
        res = subprocess.run(
            ["git", "cat-file", "-t", commit_sha],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == "commit"

    def check_health(self, environment: Environment) -> HealthCheckResult:
        return self.health_checker(environment)


class SafeDeploymentPipeline:
    """Coordinates deployment authorization, pre-flight verification, execution, health-checks, and rollback."""

    def __init__(
        self,
        *,
        executor: DeploymentExecutor,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        deployment_repo: DeploymentRepository,
        approval_store: ApprovalStore | None = None,
        config: DeploymentConfig | None = None,
    ) -> None:
        self.executor = executor
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.deployment_repo = deployment_repo
        self.approval_store = approval_store
        self.config = config or DeploymentConfig(
            environment=Environment.PRODUCTION,
            allowed_branches=("main",),
            approval_required=True,
        )

    def deploy(
        self,
        *,
        commit_sha: str,
        actor_id: str,
        actor_role: str | AgentRole,
        environment: Environment | str = Environment.PRODUCTION,
        qa_result: QAResult | None = None,
        security_result: SecurityResult | None = None,
        previous_commit_sha: str | None = None,
        approval_id: str | None = None,
        task_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> DeploymentRecord:
        env = Environment(environment) if isinstance(environment, str) else environment
        meta = dict(redact_value(metadata or {}))
        meta["commit_sha"] = commit_sha
        meta["environment"] = env.value

        deployment_id = f"deploy-{uuid4().hex[:12]}"

        # 1. Audit: deployment.requested
        self.audit_logger.record(
            actor_id=actor_id,
            action="deployment.requested",
            result="requested",
            capability=Capability.DEPLOYMENT_EXECUTE,
            task_id=task_id,
            metadata={**meta, "deployment_id": deployment_id},
        )

        # 2. Authorization and Approval Check
        role_enum = AgentRole(actor_role) if isinstance(actor_role, str) else actor_role
        agent_descriptor = AgentDescriptor(
            agent_id=actor_id,
            role=role_enum,
            capabilities=frozenset({Capability.DEPLOYMENT_EXECUTE, Capability.DEPLOYMENT_ROLLBACK}),
        )

        scope_constraints = {"environment": env.value}
        decision = self.policy_engine.evaluate(
            agent=agent_descriptor,
            capability=Capability.DEPLOYMENT_EXECUTE,
            scope=scope_constraints,
        )

        if not decision.permitted:
            err = f"Deployment forbidden for role '{role_enum.value}': {decision.reason}"
            self._record_failure(deployment_id, commit_sha, env, actor_id, task_id, err, meta)
            raise PermissionError(err)

        if decision.approval_required:
            if not self.approval_store or not self.approval_store.is_approved(
                approval_id, actor_id, Capability.DEPLOYMENT_EXECUTE
            ):
                err = f"Deployment to {env.value} requires explicit approval"
                self._record_failure(deployment_id, commit_sha, env, actor_id, task_id, err, meta)
                raise PermissionError(err)

            self.audit_logger.record(
                actor_id=actor_id,
                action="deployment.approved",
                result="approved",
                capability=Capability.DEPLOYMENT_EXECUTE,
                task_id=task_id,
                metadata={**meta, "deployment_id": deployment_id, "approval_id": approval_id},
            )

        # 3. Pre-flight Verification: QA & Security passed
        if qa_result is not None and qa_result.verdict != QAVerdict.PASS:
            err = f"Pre-deployment check failed: QA tests did not pass (verdict={qa_result.verdict.value})"
            self._record_failure(deployment_id, commit_sha, env, actor_id, task_id, err, meta)
            raise ValueError(err)

        if security_result is not None and not security_result.passed:
            err = f"Pre-deployment check failed: Security review failed (verdict={security_result.verdict.value})"
            self._record_failure(deployment_id, commit_sha, env, actor_id, task_id, err, meta)
            raise ValueError(err)

        if not commit_sha:
            err = "Pre-deployment check failed: commit_sha is required"
            self._record_failure(deployment_id, commit_sha, env, actor_id, task_id, err, meta)
            raise ValueError(err)

        # 4. Audit: deployment.started & state persistence
        self.audit_logger.record(
            actor_id=actor_id,
            action="deployment.started",
            result="started",
            capability=Capability.DEPLOYMENT_EXECUTE,
            task_id=task_id,
            metadata={**meta, "deployment_id": deployment_id},
        )

        record = DeploymentRecord(
            deployment_id=deployment_id,
            commit_sha=commit_sha,
            environment=env,
            status=DeploymentStatus.IN_PROGRESS,
            previous_commit_sha=previous_commit_sha,
            metadata=meta,
        )
        self.deployment_repo.save_deployment(record)

        # 5. Execute Deployment
        deploy_ok = self.executor.deploy_version(commit_sha, env)
        if not deploy_ok:
            return self._handle_failure(
                record=record,
                actor_id=actor_id,
                task_id=task_id,
                error_msg=f"Deployment executor failed to deploy commit {commit_sha}",
                meta=meta,
            )

        # 6. Post-deployment Health Check
        health = self.executor.check_health(env)
        if not health.healthy:
            return self._handle_failure(
                record=record,
                actor_id=actor_id,
                task_id=task_id,
                error_msg=f"Health check failed post-deployment: {health.message}",
                health_result=health,
                meta=meta,
            )

        # 7. Success
        success_record = DeploymentRecord(
            deployment_id=record.deployment_id,
            commit_sha=commit_sha,
            environment=env,
            status=DeploymentStatus.SUCCEEDED,
            previous_commit_sha=previous_commit_sha,
            health_check_result=health,
            metadata=meta,
            updated_at=datetime.now(UTC),
        )
        self.deployment_repo.save_deployment(success_record)

        self.audit_logger.record(
            actor_id=actor_id,
            action="deployment.succeeded",
            result="succeeded",
            capability=Capability.DEPLOYMENT_EXECUTE,
            task_id=task_id,
            metadata={**meta, "deployment_id": deployment_id, "health": health.to_dict()},
        )

        return success_record

    def _handle_failure(
        self,
        *,
        record: DeploymentRecord,
        actor_id: str,
        task_id: str | None,
        error_msg: str,
        health_result: HealthCheckResult | None = None,
        meta: dict[str, Any],
    ) -> DeploymentRecord:
        self.audit_logger.record(
            actor_id=actor_id,
            action="deployment.failed",
            result="failed",
            capability=Capability.DEPLOYMENT_EXECUTE,
            task_id=task_id,
            metadata={**meta, "deployment_id": record.deployment_id, "error": error_msg},
        )

        prev_sha = record.previous_commit_sha
        if prev_sha and self.config.auto_rollback:
            logger.warning("Deploy %s failed; executing bounded rollback to %s", record.deployment_id, prev_sha)
            rb_ok = self.executor.rollback_version(prev_sha, record.environment)
            rb_health = self.executor.check_health(record.environment)

            self.audit_logger.record(
                actor_id=actor_id,
                action="deployment.rollback",
                result="rolled_back" if rb_ok else "rollback_failed",
                capability=Capability.DEPLOYMENT_ROLLBACK,
                task_id=task_id,
                metadata={
                    **meta,
                    "deployment_id": record.deployment_id,
                    "rollback_to": prev_sha,
                    "rollback_success": rb_ok,
                    "health": rb_health.to_dict(),
                },
            )

            rolled_back_record = DeploymentRecord(
                deployment_id=record.deployment_id,
                commit_sha=record.commit_sha,
                environment=record.environment,
                status=DeploymentStatus.ROLLED_BACK,
                previous_commit_sha=prev_sha,
                health_check_result=rb_health,
                error=error_msg,
                metadata=meta,
                updated_at=datetime.now(UTC),
            )
            self.deployment_repo.save_deployment(rolled_back_record)
            return rolled_back_record

        failed_record = DeploymentRecord(
            deployment_id=record.deployment_id,
            commit_sha=record.commit_sha,
            environment=record.environment,
            status=DeploymentStatus.FAILED,
            previous_commit_sha=prev_sha,
            health_check_result=health_result,
            error=error_msg,
            metadata=meta,
            updated_at=datetime.now(UTC),
        )
        self.deployment_repo.save_deployment(failed_record)
        return failed_record

    def _record_failure(
        self,
        deployment_id: str,
        commit_sha: str,
        env: Environment,
        actor_id: str,
        task_id: str | None,
        error_msg: str,
        meta: dict[str, Any],
    ) -> None:
        self.audit_logger.record(
            actor_id=actor_id,
            action="deployment.failed",
            result="denied",
            capability=Capability.DEPLOYMENT_EXECUTE,
            task_id=task_id,
            metadata={**meta, "deployment_id": deployment_id, "error": error_msg},
        )
