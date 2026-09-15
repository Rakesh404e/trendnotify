"""Task lifecycle models with secret-safe payload and output handling."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4

from orchestrator.security.redaction import redact_text, redact_value


class TaskStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_retries: int = 0
    backoff_factor: float = 0.0

    def should_retry(self, retry_count: int) -> bool:
        return retry_count < self.max_retries


@dataclass(frozen=True, slots=True)
class Task:
    task_id: str
    title: str
    requested_capabilities: frozenset[str] = field(default_factory=frozenset)
    payload: Mapping[str, object] = field(default_factory=dict)
    assigned_agent_id: str | None = None
    status: TaskStatus = TaskStatus.PENDING
    retry_count: int = 0
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "payload", MappingProxyType(dict(redact_value(self.payload))))

    @property
    def max_retries(self) -> int:
        return self.retry_policy.max_retries

    def can_retry(self) -> bool:
        return self.retry_policy.should_retry(self.retry_count)

    @classmethod
    def create(
        cls,
        title: str,
        *,
        requested_capabilities: frozenset[str] | None = None,
        payload: Mapping[str, object] | None = None,
        max_retries: int = 0,
        retry_policy: RetryPolicy | None = None,
    ) -> "Task":
        if not title.strip():
            raise ValueError("task title must not be empty")
        effective_retry_policy = retry_policy or RetryPolicy(max_retries=max(0, max_retries))
        return cls(
            task_id=str(uuid4()),
            title=title,
            requested_capabilities=requested_capabilities or frozenset(),
            payload=payload or {},
            retry_policy=effective_retry_policy,
        )

    def transition(
        self,
        status: TaskStatus,
        *,
        assigned_agent_id: str | None = None,
        retry_count: int | None = None,
        error: str | None = None,
    ) -> "Task":
        return replace(
            self,
            status=status,
            assigned_agent_id=assigned_agent_id
            if assigned_agent_id is not None
            else self.assigned_agent_id,
            retry_count=retry_count if retry_count is not None else self.retry_count,
            error=error if error is not None else self.error,
            updated_at=datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class TaskResult:
    success: bool
    summary: str
    output: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "summary", redact_text(self.summary))
        object.__setattr__(self, "output", MappingProxyType(dict(redact_value(self.output))))

    @classmethod
    def succeeded(cls, summary: str, **output: object) -> "TaskResult":
        return cls(True, summary, output)

    @classmethod
    def failed(cls, summary: str, **output: object) -> "TaskResult":
        return cls(False, summary, output)
