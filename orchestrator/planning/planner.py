"""Planner and multi-agent plan execution engine."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any, Mapping, Protocol
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.security.capabilities import Capability
from orchestrator.planning.models import (
    Objective,
    Plan,
    PlanResult,
    PlanStatus,
    TaskDependency,
)

logger = logging.getLogger(__name__)


class CoordinatorProtocol(Protocol):
    def submit(self, task: Task) -> Task: ...
    def dispatch_next(self) -> Task | None: ...
    def get_task(self, task_id: str) -> Task | None: ...
    def get_task_result(self, task_id: str) -> Mapping[str, object] | None: ...
    def cancel_task(self, task_id: str, reason: str = "") -> Task: ...
    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
        approval_id: str | None = None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> Mapping[str, object]: ...


class Planner:
    """Decomposes high-level objectives into machine-readable task graphs using llm.route."""

    def __init__(
        self,
        coordinator: CoordinatorProtocol,
        *,
        agent_id: str = "orchestrator-planner",
        model: str = "openrouter/auto",
    ) -> None:
        self.coordinator = coordinator
        self.agent_id = agent_id
        self.model = model

    def create_plan(self, objective: Objective) -> Plan:
        plan_id = str(uuid4())
        prompt = (
            f"You are the TrendNotify Orchestrator Planner. Decompose the following high-level objective into "
            f"a structured, machine-readable JSON task graph.\n\n"
            f"Objective: {objective.title}\n"
            f"Description: {objective.description}\n\n"
            f"Return ONLY valid JSON matching this schema:\n"
            f'{{\n'
            f'  "tasks": [\n'
            f'    {{\n'
            f'      "id": "task_1",\n'
            f'      "title": "...",\n'
            f'      "role": "research",\n'
            f'      "capabilities": ["llm.route"],\n'
            f'      "dependencies": [],\n'
            f'      "payload": {{"topic": "..."}}\n'
            f'    }}\n'
            f'  ]\n'
            f'}}\n'
        )

        tool_args = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You produce machine-readable task decomposition JSON."},
                {"role": "user", "content": prompt},
            ],
        }

        try:
            res = self.coordinator.execute_tool(
                agent_id=self.agent_id,
                tool_name="llm_router",
                arguments=tool_args,
                scope={"endpoint": "omniroute-local"},
            )
            choices = res.get("choices", [])
            content = choices[0]["message"]["content"] if choices else "{}"
            plan_data = self._parse_json(content)
            if not plan_data or not plan_data.get("tasks"):
                plan_data = self._fallback_plan(objective)
        except Exception as error:
            logger.warning("Planner LLM router failed (%s), using deterministic fallback", error)
            plan_data = self._fallback_plan(objective)

        tasks: list[Task] = []
        dependencies: list[TaskDependency] = []
        task_id_map: dict[str, str] = {}

        for item in plan_data.get("tasks", []):
            raw_id = item.get("id", str(uuid4()))
            actual_id = str(uuid4())
            task_id_map[raw_id] = actual_id

            role_str = item.get("role", "research")
            try:
                role = AgentRole(role_str)
            except ValueError:
                role = AgentRole.RESEARCH

            caps = frozenset(item.get("capabilities", ["llm.route"]))
            task = Task.create(
                title=item.get("title", f"Subtask for {objective.title}"),
                requested_capabilities=caps,
                payload=item.get("payload", {"topic": objective.title}),
                role=role,
                plan_id=plan_id,
                task_id=actual_id,
            )
            tasks.append(task)

        for item in plan_data.get("tasks", []):
            raw_id = item.get("id")
            actual_id = task_id_map.get(raw_id)
            if not actual_id:
                continue
            deps = item.get("dependencies", [])
            task_dep_set: set[str] = set()
            for parent_raw in deps:
                parent_actual = task_id_map.get(parent_raw)
                if parent_actual:
                    task_dep_set.add(parent_actual)
                    dependencies.append(TaskDependency(task_id=actual_id, depends_on_task_id=parent_actual))
            idx = next(i for i, t in enumerate(tasks) if t.task_id == actual_id)
            tasks[idx] = Task(
                task_id=tasks[idx].task_id,
                title=tasks[idx].title,
                requested_capabilities=tasks[idx].requested_capabilities,
                payload=tasks[idx].payload,
                assigned_agent_id=tasks[idx].assigned_agent_id,
                status=tasks[idx].status,
                retry_count=tasks[idx].retry_count,
                retry_policy=tasks[idx].retry_policy,
                error=tasks[idx].error,
                parent_task_id=tasks[idx].parent_task_id,
                plan_id=plan_id,
                dependencies=frozenset(task_dep_set),
                role=tasks[idx].role,
                created_at=tasks[idx].created_at,
                updated_at=tasks[idx].updated_at,
            )

        return Plan(
            plan_id=plan_id,
            objective=objective,
            tasks=tuple(tasks),
            dependencies=tuple(dependencies),
            status=PlanStatus.READY,
        )

    def _parse_json(self, text: str) -> dict[str, Any]:
        text = text.strip()
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()
        try:
            data = json.loads(text)
            if isinstance(data, dict) and "tasks" in data:
                return data
        except Exception:
            pass
        return {}

    def _fallback_plan(self, objective: Objective) -> dict[str, Any]:
        """Deterministic 3-stage plan: Research -> Analyze -> Synthesize."""
        return {
            "tasks": [
                {
                    "id": "task_1",
                    "title": f"Market Research: {objective.title}",
                    "role": "research",
                    "capabilities": ["llm.route"],
                    "dependencies": [],
                    "payload": {"topic": f"Comprehensive market research on {objective.description}"},
                },
                {
                    "id": "task_2",
                    "title": f"Data Analysis: {objective.title}",
                    "role": "research",
                    "capabilities": ["llm.route"],
                    "dependencies": ["task_1"],
                    "payload": {"topic": f"Extract trend signals and risks for {objective.description}"},
                },
                {
                    "id": "task_3",
                    "title": f"Strategic Synthesis: {objective.title}",
                    "role": "research",
                    "capabilities": ["llm.route"],
                    "dependencies": ["task_2"],
                    "payload": {"topic": f"Strategic opportunities and recommendations for {objective.description}"},
                },
            ]
        }


class PlanExecutor:
    """Executes a structured Plan with dependency ordering, failure propagation, and cancellation."""

    def __init__(self, coordinator: CoordinatorProtocol) -> None:
        self.coordinator = coordinator

    def execute(self, plan: Plan, max_steps: int = 100) -> PlanResult:
        task_map: dict[str, Task] = {t.task_id: t for t in plan.tasks}
        task_results: dict[str, TaskResult] = {}
        history: list[dict[str, Any]] = []

        step = 0
        while step < max_steps:
            step += 1
            # 1. Evaluate task readiness and propagate dependencies
            ready_tasks: list[Task] = []
            for task in list(task_map.values()):
                if task.status != TaskStatus.PENDING:
                    continue

                deps_satisfied = True
                dep_failed = False
                for dep_id in task.dependencies:
                    dep_task = task_map.get(dep_id)
                    if dep_task is None or dep_task.status != TaskStatus.SUCCEEDED:
                        deps_satisfied = False
                        if dep_task and dep_task.status in (TaskStatus.FAILED, TaskStatus.CANCELLED):
                            dep_failed = True
                        break

                if dep_failed:
                    failed_task = task.transition(
                        TaskStatus.FAILED,
                        error="prerequisite dependency failed",
                    )
                    task_map[task.task_id] = failed_task
                    task_results[task.task_id] = TaskResult.failed(
                        f"Task '{task.title}' failed because a dependency failed",
                        error="dependency_failed",
                    )
                    history.append({
                        "step": step,
                        "task_id": task.task_id,
                        "status": TaskStatus.FAILED,
                        "reason": "dependency_failed",
                    })
                elif deps_satisfied:
                    ready_tasks.append(task)

            # Check termination
            all_terminal = all(
                t.status in (TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED)
                for t in task_map.values()
            )
            if all_terminal:
                break

            if not ready_tasks:
                # No tasks are ready; check if there are running/queued tasks in coordinator
                dispatched = self.coordinator.dispatch_next()
                if dispatched is None:
                    # Deadlock or unfulfillable dependencies
                    break
                task_map[dispatched.task_id] = dispatched
                self._record_dispatched_result(dispatched, task_results, history, step)
                continue

            # 2. Submit ready tasks to coordinator queue
            for ready in ready_tasks:
                queued = self.coordinator.submit(ready)
                task_map[ready.task_id] = queued
                history.append({
                    "step": step,
                    "task_id": ready.task_id,
                    "status": TaskStatus.QUEUED,
                })

            # 3. Dispatch next task
            dispatched = self.coordinator.dispatch_next()
            if dispatched:
                task_map[dispatched.task_id] = dispatched
                self._record_dispatched_result(dispatched, task_results, history, step)

        succeeded_count = sum(1 for t in task_map.values() if t.status == TaskStatus.SUCCEEDED)
        failed_count = sum(1 for t in task_map.values() if t.status == TaskStatus.FAILED)
        cancelled_count = sum(1 for t in task_map.values() if t.status == TaskStatus.CANCELLED)
        total_count = len(task_map)

        overall_success = total_count > 0 and succeeded_count == total_count

        synthesis_parts = []
        for tid, res in task_results.items():
            t_obj = task_map.get(tid)
            title = t_obj.title if t_obj else tid
            if res.success:
                findings = res.output.get("findings") or res.summary
                synthesis_parts.append(f"### {title}\n{findings}")
        synthesis = "\n\n".join(synthesis_parts) if synthesis_parts else None

        summary = (
            f"Plan '{plan.objective.title}' completed successfully ({succeeded_count}/{total_count} tasks succeeded)"
            if overall_success
            else f"Plan '{plan.objective.title}' finished with issues: {succeeded_count} succeeded, {failed_count} failed, {cancelled_count} cancelled"
        )

        return PlanResult(
            plan_id=plan.plan_id,
            objective_id=plan.objective.objective_id,
            success=overall_success,
            summary=summary,
            task_results=task_results,
            synthesis=synthesis,
            execution_history=tuple(history),
        )

    def _record_dispatched_result(
        self,
        dispatched: Task,
        task_results: dict[str, TaskResult],
        history: list[dict[str, Any]],
        step: int,
    ) -> None:
        result_dict = self.coordinator.get_task_result(dispatched.task_id)
        if result_dict:
            if result_dict.get("status") == TaskStatus.SUCCEEDED:
                task_results[dispatched.task_id] = TaskResult.succeeded(
                    summary=str(result_dict.get("summary", "")),
                    **result_dict.get("output", {}),
                )
            elif result_dict.get("status") == TaskStatus.CANCELLED:
                task_results[dispatched.task_id] = TaskResult.cancelled(
                    summary=str(result_dict.get("summary", "Task cancelled")),
                    **result_dict.get("output", {}),
                )
            else:
                task_results[dispatched.task_id] = TaskResult.failed(
                    summary=str(result_dict.get("summary", "")),
                    **result_dict.get("output", {}),
                )
        elif dispatched.error:
            task_results[dispatched.task_id] = TaskResult.failed(
                dispatched.error, error=dispatched.error
            )

        history.append({
            "step": step,
            "task_id": dispatched.task_id,
            "status": dispatched.status,
            "agent_id": dispatched.assigned_agent_id,
            "error": dispatched.error,
        })
