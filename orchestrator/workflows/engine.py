"""Workflow compilation engine mapping WorkflowDefinition to DAG Task Plans."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.task import Task
from orchestrator.planning.models import Objective, Plan, TaskDependency
from orchestrator.planning.planner import PlanExecutor
from .models import WorkflowDefinition, WorkflowRun


class WorkflowEngine:
    """Compiles generic WorkflowDefinitions into DAG execution plans on the Orchestrator."""

    def __init__(self, orchestrator: Orchestrator) -> None:
        self.orchestrator = orchestrator

    def compile_to_plan(
        self,
        workflow: WorkflowDefinition,
        *,
        workspace_id: str | None = None,
        context_override: dict[str, Any] | None = None,
    ) -> Plan:
        plan_id = f"plan-wf-{uuid4().hex[:8]}"
        tasks: list[Task] = []
        step_task_map: dict[str, str] = {}

        for step in workflow.steps:
            step_task_map[step.step_id] = f"task-{uuid4().hex[:8]}"

        for step in workflow.steps:
            t_id = step_task_map[step.step_id]
            dep_task_ids = tuple(step_task_map[dep] for dep in step.depends_on if dep in step_task_map)
            payload = dict(step.inputs)
            if context_override:
                payload.update(context_override)

            cap_val = step.capability.value if hasattr(step.capability, "value") else str(step.capability)
            task = Task.create(
                task_id=t_id,
                title=step.name,
                role=step.agent_role,
                requested_capabilities=frozenset({cap_val}),
                payload=payload,
                dependencies=frozenset(dep_task_ids),
                plan_id=plan_id,
                product_id=workflow.product_id,
                workspace_id=workspace_id,
            )
            tasks.append(task)

        plan_deps: list[TaskDependency] = []
        for step in workflow.steps:
            t_id = step_task_map[step.step_id]
            for dep in step.depends_on:
                if dep in step_task_map:
                    plan_deps.append(TaskDependency(t_id, step_task_map[dep]))

        objective = Objective.create(
            title=workflow.name,
            description=workflow.description or f"Execute workflow: {workflow.name}",
            context={"workflow_id": workflow.workflow_id, "product_id": workflow.product_id},
        )

        return Plan(
            plan_id=plan_id,
            objective=objective,
            tasks=tuple(tasks),
            dependencies=tuple(plan_deps),
        )

    def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        *,
        workspace_id: str | None = None,
        context_override: dict[str, Any] | None = None,
    ) -> WorkflowRun:
        plan = self.compile_to_plan(workflow, workspace_id=workspace_id, context_override=context_override)
        executor = PlanExecutor(self.orchestrator)
        plan_res = executor.execute(plan)
        run_id = f"run-{uuid4().hex[:8]}"
        status = "completed" if plan_res.success else "failed"
        return WorkflowRun(
            run_id=run_id,
            workflow_id=workflow.workflow_id,
            product_id=workflow.product_id,
            status=status,
            plan_id=plan.plan_id,
        )
