"""Pluggable persistence interfaces for tasks, plans, execution history, memory, and deployments."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Mapping, Protocol

from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.memory.scoped import MemoryCategory, MemoryItem, MemoryScope
from orchestrator.planning.models import Plan, PlanStatus

if TYPE_CHECKING:
    from orchestrator.delivery.models import DeploymentRecord


class TaskRepository(Protocol):
    def save_task(self, task: Task, result: TaskResult | None = None) -> None: ...
    def get_task(self, task_id: str) -> Task | None: ...
    def list_tasks(
        self,
        *,
        status: TaskStatus | None = None,
        plan_id: str | None = None,
    ) -> tuple[Task, ...]: ...
    def get_unfinished_tasks(self) -> tuple[Task, ...]: ...
    def acquire_task_lock(self, task_id: str, worker_id: str, timeout_seconds: float = 300.0) -> bool: ...
    def release_task_lock(self, task_id: str, worker_id: str) -> bool: ...


class PlanRepository(Protocol):
    def save_plan(self, plan: Plan, summary: str | None = None, synthesis: str | None = None) -> None: ...
    def get_plan(self, plan_id: str) -> Plan | None: ...
    def list_plans(self, *, status: PlanStatus | None = None) -> tuple[Plan, ...]: ...


class ExecutionHistoryRepository(Protocol):
    def record_execution(
        self,
        *,
        agent_id: str,
        task_id: str,
        status: str,
        retry_count: int = 0,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        result_summary: str | None = None,
        error: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> None: ...
    def get_task_history(self, task_id: str) -> tuple[Mapping[str, object], ...]: ...
    def get_agent_history(self, agent_id: str) -> tuple[Mapping[str, object], ...]: ...


class ScopedMemoryRepository(Protocol):
    def save_memory(self, item: MemoryItem) -> None: ...
    def get_memory(self, memory_id: str) -> MemoryItem | None: ...
    def search_memory(
        self,
        query: str,
        *,
        category: MemoryCategory | None = None,
        scope: MemoryScope | None = None,
        scope_id: str | None = None,
    ) -> tuple[MemoryItem, ...]: ...
    def delete_memory(self, memory_id: str) -> bool: ...


class DeploymentRepository(Protocol):
    def save_deployment(self, record: DeploymentRecord) -> None: ...
    def get_deployment(self, deployment_id: str) -> DeploymentRecord | None: ...
    def list_deployments(
        self,
        *,
        environment: str | None = None,
        status: str | None = None,
    ) -> tuple[DeploymentRecord, ...]: ...
    def get_latest_deployment(self, environment: str) -> DeploymentRecord | None: ...
