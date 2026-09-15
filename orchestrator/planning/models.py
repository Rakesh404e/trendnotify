"""Structured domain models for planning, task graphs, and multi-agent coordination."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentRole
from orchestrator.core.task import Task, TaskResult
from orchestrator.security.redaction import redact_value


class PlanStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class Objective:
    objective_id: str
    title: str
    description: str
    context: Mapping[str, object] = field(default_factory=dict)
    constraints: Mapping[str, object] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "context", MappingProxyType(dict(redact_value(self.context))))
        object.__setattr__(self, "constraints", MappingProxyType(dict(redact_value(self.constraints))))

    @classmethod
    def create(
        cls,
        title: str,
        description: str,
        *,
        context: Mapping[str, object] | None = None,
        constraints: Mapping[str, object] | None = None,
        objective_id: str | None = None,
    ) -> "Objective":
        if not title.strip():
            raise ValueError("objective title must not be empty")
        if not description.strip():
            raise ValueError("objective description must not be empty")
        return cls(
            objective_id=objective_id or str(uuid4()),
            title=title,
            description=description,
            context=context or {},
            constraints=constraints or {},
        )


@dataclass(frozen=True, slots=True)
class TaskDependency:
    task_id: str
    depends_on_task_id: str
    condition: str = "success"


@dataclass(frozen=True, slots=True)
class AgentAssignment:
    task_id: str
    agent_id: str
    role: AgentRole
    assigned_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class Plan:
    plan_id: str
    objective: Objective
    tasks: tuple[Task, ...] = field(default_factory=tuple)
    dependencies: tuple[TaskDependency, ...] = field(default_factory=tuple)
    status: PlanStatus = PlanStatus.READY
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def get_task(self, task_id: str) -> Task | None:
        for task in self.tasks:
            if task.task_id == task_id:
                return task
        return None

    def get_dependencies_for(self, task_id: str) -> tuple[str, ...]:
        return tuple(dep.depends_on_task_id for dep in self.dependencies if dep.task_id == task_id)

    def is_terminal(self) -> bool:
        return self.status in (PlanStatus.SUCCEEDED, PlanStatus.FAILED, PlanStatus.CANCELLED)


@dataclass(frozen=True, slots=True)
class PlanResult:
    plan_id: str
    objective_id: str
    success: bool
    summary: str
    task_results: Mapping[str, TaskResult] = field(default_factory=dict)
    synthesis: str | None = None
    execution_history: tuple[Mapping[str, object], ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "task_results", MappingProxyType(dict(self.task_results)))
        object.__setattr__(self, "execution_history", tuple(redact_value(item) for item in self.execution_history))
