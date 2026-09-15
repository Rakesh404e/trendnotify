"""Task lifecycle models."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4


class TaskStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Task:
    task_id: str
    title: str
    requested_capabilities: frozenset[str] = field(default_factory=frozenset)
    payload: Mapping[str, object] = field(default_factory=dict)
    assigned_agent_id: str | None = None
    status: TaskStatus = TaskStatus.PENDING
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls, title: str, *, requested_capabilities: frozenset[str] | None = None,
        payload: Mapping[str, object] | None = None,
    ) -> "Task":
        if not title.strip():
            raise ValueError("task title must not be empty")
        return cls(
            task_id=str(uuid4()), title=title,
            requested_capabilities=requested_capabilities or frozenset(),
            payload=MappingProxyType(dict(payload or {})),
        )

    def transition(
        self, status: TaskStatus, *, assigned_agent_id: str | None = None
    ) -> "Task":
        return replace(
            self, status=status,
            assigned_agent_id=assigned_agent_id
            if assigned_agent_id is not None else self.assigned_agent_id,
        )


@dataclass(frozen=True, slots=True)
class TaskResult:
    success: bool
    summary: str
    output: Mapping[str, object] = field(default_factory=dict)

    @classmethod
    def succeeded(cls, summary: str, **output: object) -> "TaskResult":
        return cls(True, summary, MappingProxyType(output))

    @classmethod
    def failed(cls, summary: str, **output: object) -> "TaskResult":
        return cls(False, summary, MappingProxyType(output))
