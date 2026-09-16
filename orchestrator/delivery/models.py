"""Domain models and value objects for CI/CD, PRs, deployment, and health verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Mapping


class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class DeploymentStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


@dataclass(frozen=True, slots=True)
class HealthCheckResult:
    healthy: bool
    endpoint: str | None = None
    status_code: int | None = None
    latency_ms: float = 0.0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "healthy": self.healthy,
            "endpoint": self.endpoint,
            "status_code": self.status_code,
            "latency_ms": self.latency_ms,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class DeploymentRecord:
    deployment_id: str
    commit_sha: str
    environment: Environment
    status: DeploymentStatus
    previous_commit_sha: str | None = None
    health_check_result: HealthCheckResult | None = None
    error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "deployment_id": self.deployment_id,
            "commit_sha": self.commit_sha,
            "environment": self.environment.value,
            "status": self.status.value,
            "previous_commit_sha": self.previous_commit_sha,
            "health_check_result": self.health_check_result.to_dict() if self.health_check_result else None,
            "error": self.error,
            "metadata": dict(self.metadata),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class DeploymentConfig:
    environment: Environment
    allowed_branches: tuple[str, ...]
    approval_required: bool
    health_check_timeout_seconds: float = 10.0
    health_check_retries: int = 3
    auto_rollback: bool = True


@dataclass(frozen=True, slots=True)
class PRDetails:
    pr_id: str
    branch_name: str
    target_branch: str
    title: str
    body: str
    author_role: str
    status: str = "open"
    html_url: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr_id": self.pr_id,
            "branch_name": self.branch_name,
            "target_branch": self.target_branch,
            "title": self.title,
            "body": self.body,
            "author_role": self.author_role,
            "status": self.status,
            "html_url": self.html_url,
            "created_at": self.created_at.isoformat(),
        }
