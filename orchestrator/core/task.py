"""Task lifecycle models with secret-safe payload and output handling."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping, TYPE_CHECKING
from uuid import uuid4

from orchestrator.security.redaction import redact_text, redact_value

if TYPE_CHECKING:
    from orchestrator.core.agent import AgentRole


class TaskStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    WAITING_FOR_CAPABILITY = "waiting_for_capability"
    WAITING_FOR_AUTHORIZATION = "waiting_for_authorization"
    BLOCKED = "blocked"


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
    parent_task_id: str | None = None
    plan_id: str | None = None
    dependencies: frozenset[str] = field(default_factory=frozenset)
    role: AgentRole | None = None
    locked_by: str | None = None
    locked_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    product_id: str | None = None
    workspace_id: str | None = None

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
        parent_task_id: str | None = None,
        plan_id: str | None = None,
        dependencies: frozenset[str] | None = None,
        role: AgentRole | None = None,
        task_id: str | None = None,
        locked_by: str | None = None,
        locked_at: datetime | None = None,
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> "Task":
        if not title.strip():
            raise ValueError("task title must not be empty")
        effective_retry_policy = retry_policy or RetryPolicy(max_retries=max(0, max_retries))
        p_id = product_id or (payload.get("product_id") if payload else None)
        w_id = workspace_id or (payload.get("workspace_id") if payload else None)
        payload_dict = dict(payload or {})
        if p_id:
            payload_dict["product_id"] = p_id
        if w_id:
            payload_dict["workspace_id"] = w_id

        return cls(
            task_id=task_id or str(uuid4()),
            title=title,
            requested_capabilities=requested_capabilities or frozenset(),
            payload=payload_dict,
            retry_policy=effective_retry_policy,
            parent_task_id=parent_task_id,
            plan_id=plan_id,
            dependencies=dependencies or frozenset(),
            role=role,
            locked_by=locked_by,
            locked_at=locked_at,
            product_id=p_id,
            workspace_id=w_id,
        )

    def transition(
        self,
        status: TaskStatus,
        *,
        assigned_agent_id: str | None = None,
        retry_count: int | None = None,
        error: str | None = None,
        locked_by: str | None = None,
        locked_at: datetime | None = None,
    ) -> "Task":
        return replace(
            self,
            status=status,
            assigned_agent_id=assigned_agent_id
            if assigned_agent_id is not None
            else self.assigned_agent_id,
            retry_count=retry_count if retry_count is not None else self.retry_count,
            error=error if error is not None else self.error,
            locked_by=locked_by if locked_by is not None else self.locked_by,
            locked_at=locked_at if locked_at is not None else self.locked_at,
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

    @classmethod
    def cancelled(cls, summary: str = "Task was cancelled", **output: object) -> "TaskResult":
        return cls(False, summary, output)

    @classmethod
    def waiting(cls, summary: str = "Task is waiting", **output: object) -> "TaskResult":
        return cls(False, summary, output)
