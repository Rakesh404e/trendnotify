"""Coordinator with centralized authorization, approvals, credentials, and audit."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Mapping

from orchestrator.agents.registry import AgentRegistry
from orchestrator.events.event_bus import Event, InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore, MemoryRecord
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import AuditLogger, InMemoryAuditLogger
from orchestrator.security.credentials import (
    CredentialBroker,
    CredentialGrant,
    CredentialRequest,
    InMemoryCredentialBroker,
)
from orchestrator.security.redaction import redact_value
from orchestrator.tools.tool_registry import ToolDefinition, ToolRegistry

from .agent import AgentDescriptor, AgentHandler, AgentStatus
from .policy import ApprovalStore, InMemoryApprovalStore, PolicyEngine
from .task import Task, TaskResult, TaskStatus

logger = logging.getLogger(__name__)


class ApprovalRequired(PermissionError):
    """Raised when a policy-permitted high-risk action lacks approval."""


class Orchestrator:
    """Coordinates tasks and enforces capability authorization before actions."""

    def __init__(
        self,
        *,
        policy: PolicyEngine,
        agents: AgentRegistry | None = None,
        queue: InMemoryTaskQueue | None = None,
        events: InMemoryEventBus | None = None,
        memory: InMemoryMemoryStore | None = None,
        tools: ToolRegistry | None = None,
        approvals: ApprovalStore | None = None,
        audit: AuditLogger | None = None,
        credentials: CredentialBroker | None = None,
    ) -> None:
        self.policy = policy
        self.agents = agents or AgentRegistry()
        self.queue = queue or InMemoryTaskQueue()
        self.events = events or InMemoryEventBus()
        self.memory = memory or InMemoryMemoryStore()
        self.tools = tools or ToolRegistry()
        self.approvals = approvals or InMemoryApprovalStore()
        self.audit = audit or InMemoryAuditLogger()
        self.credentials = credentials or InMemoryCredentialBroker()
        self._tasks: dict[str, Task] = {}

    def register_agent(
        self, descriptor: AgentDescriptor, handler: AgentHandler | None = None
    ) -> None:
        self.agents.register(descriptor, handler)
        self._publish("agent.registered", {"agent_id": descriptor.agent_id, "role": descriptor.role})

    def set_agent_status(self, agent_id: str, status: AgentStatus) -> None:
        self.agents.set_status(agent_id, status)
        self._publish("agent.status_changed", {"agent_id": agent_id, "status": status.value})

    def register_tool(self, tool: ToolDefinition) -> None:
        self.tools.register(tool)
        self._publish("tool.registered", {"tool": tool.name})

    def submit(self, task: Task) -> Task:
        queued = task.transition(TaskStatus.QUEUED)
        self._tasks[queued.task_id] = queued
        self.queue.enqueue(queued)
        self._record_task_status(queued)
        self._publish("task.queued", {"task_id": queued.task_id, "title": queued.title})
        logger.info("task queued: %s", queued.task_id)
        return queued

    def get_task(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def get_task_status(self, task_id: str) -> TaskStatus | None:
        task = self.get_task(task_id)
        return task.status if task else None

    def get_task_result(self, task_id: str) -> Mapping[str, object] | None:
        record = self.memory.get("task-results", task_id)
        return record.value if record else None

    def cancel_task(self, task_id: str, reason: str = "cancelled") -> Task:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"task not found: {task_id}")
        cancelled = task.transition(TaskStatus.CANCELLED, error=reason)
        self._tasks[task_id] = cancelled
        self._record_task_status(cancelled)
        self.memory.put(
            MemoryRecord(
                "task-results",
                cancelled.task_id,
                {"status": cancelled.status, "summary": f"Task cancelled: {reason}", "output": {"reason": reason}},
            )
        )
        self._publish("task.cancelled", {"task_id": task_id, "reason": reason})
        return cancelled

    def cancel_plan(self, plan_id: str, reason: str = "Plan cancelled") -> list[Task]:
        cancelled: list[Task] = []
        for task in self._tasks.values():
            if task.plan_id == plan_id and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RETRYING):
                c = self.cancel_task(task.task_id, reason=reason)
                cancelled.append(c)
        self._publish("plan.cancelled", {"plan_id": plan_id, "reason": reason, "cancelled_count": len(cancelled)})
        return cancelled

    def request_approval(
        self,
        agent_id: str,
        capability: str,
        *,
        reason: str = "",
        context: Mapping[str, object] | None = None,
        expires_at: datetime | None = None,
        task_id: str | None = None,
    ) -> str:
        agent = self.agents.get(agent_id).descriptor
        try:
            decision = self.policy.require(agent, capability, scope=context)
        except PermissionError:
            self._audit(agent_id, "authorization", "denied", capability, task_id=task_id)
            raise PermissionError("authorization denied") from None
        self._audit(agent_id, "authorization", "allowed", capability, task_id=task_id)
        if not decision.approval_required:
            raise ValueError("capability does not require approval")
        request = self.approvals.create(
            agent_id, capability, reason=reason, context=context, expires_at=expires_at
        )
        self._audit(
            agent_id,
            "approval.requested",
            "pending",
            capability,
            request_id=request.approval_id,
            task_id=task_id,
            metadata={"reason": reason, "context": context or {}},
        )
        self._publish(
            "approval.requested",
            {"approval_id": request.approval_id, "capability": capability},
        )
        return request.approval_id

    def approve_request(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> None:
        request = self.approvals.approve(approval_id, approver, reason=reason)
        self._audit(
            approver, "approval.granted", "approved", request.capability,
            request_id=request.approval_id, metadata={"reason": reason},
        )

    def reject_request(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> None:
        request = self.approvals.reject(approval_id, approver, reason=reason)
        self._audit(
            approver, "approval.rejected", "rejected", request.capability,
            request_id=request.approval_id, metadata={"reason": reason},
        )

    def authorize_tool(
        self,
        agent_id: str,
        tool_name: str,
        approval_id: str | None = None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> ToolDefinition:
        tool = self.tools.get(tool_name)
        self._authorize(
            agent_id, tool.capability, approval_id, scope=scope, task_id=task_id
        )
        return tool

    def request_credential(
        self,
        agent_id: str,
        request: CredentialRequest,
        approval_id: str | None = None,
    ) -> CredentialGrant:
        if request.agent_id != agent_id:
            self._audit(agent_id, "credential.requested", "denied", request.capability)
            raise PermissionError("credential requester does not match agent")
        self._authorize(
            agent_id,
            request.capability,
            approval_id,
            scope=request.scope,
            task_id=request.task_id,
        )
        self._audit(
            agent_id, "credential.requested", "allowed", request.capability,
            request_id=request.request_id, task_id=request.task_id,
            metadata={"purpose": request.purpose, "scope": request.scope},
        )
        grant = self.credentials.grant(request)
        self._audit(
            agent_id, "credential.granted", "granted", request.capability,
            request_id=request.request_id, task_id=request.task_id,
            metadata={"provider": grant.reference.provider, "expires_at": str(grant.expires_at)},
        )
        return grant

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
        approval_id: str | None = None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> Mapping[str, object]:
        self._audit(agent_id, "tool.execution_attempt", "attempted", task_id=task_id)
        try:
            tool = self.authorize_tool(
                agent_id, tool_name, approval_id, scope=scope, task_id=task_id
            )
        except PermissionError:
            self._audit(agent_id, "tool.execution_result", "denied", task_id=task_id)
            raise
        if tool.handler is None:
            self._audit(agent_id, "tool.execution_result", "unavailable", tool.capability)
            raise NotImplementedError("tool is not integrated")
        try:
            result = redact_value(tool.handler(arguments))
        except Exception:
            self._audit(agent_id, "tool.execution_result", "failed", tool.capability)
            raise RuntimeError("tool execution failed") from None
        self._audit(
            agent_id,
            "tool.execution_result",
            "succeeded",
            tool.capability,
            task_id=task_id,
            metadata={"output_keys": sorted(result)},
        )
        return result

    def dispatch_next(self) -> Task | None:
        task = self.queue.dequeue()
        if task is None:
            return None

        # Select agent matching capabilities and requested role (if any)
        registered = self.agents.select(task.requested_capabilities, role=task.role)
        if registered is None:
            self.queue.enqueue(task)
            self._publish("task.waiting_for_agent", {"task_id": task.task_id})
            return task

        running = task.transition(
            TaskStatus.RUNNING, assigned_agent_id=registered.descriptor.agent_id
        )
        self._tasks[running.task_id] = running
        self._record_task_status(running)
        self._publish("task.started", {"task_id": running.task_id, "agent_id": registered.descriptor.agent_id})

        try:
            result = registered.handler.handle(running)  # type: ignore[union-attr]
        except Exception as error:
            error_msg = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
            result = TaskResult.failed("agent execution failed", error=error_msg)

        if result.success:
            completed = running.transition(TaskStatus.SUCCEEDED)
            self._tasks[completed.task_id] = completed
            self._record_task_status(completed)
            self.memory.put(
                MemoryRecord(
                    "task-results",
                    completed.task_id,
                    {"status": completed.status, "summary": result.summary, "output": dict(result.output)},
                )
            )
            self._publish(
                "task.completed",
                {"task_id": completed.task_id, "status": completed.status},
            )
            logger.info("task completed: %s (%s)", completed.task_id, completed.status)
            return completed
        else:
            error_detail = str(result.output.get("error", result.summary))
            if running.can_retry():
                next_retry = running.retry_count + 1
                retrying = running.transition(
                    TaskStatus.RETRYING,
                    retry_count=next_retry,
                    error=error_detail,
                )
                self._tasks[retrying.task_id] = retrying
                self._record_task_status(retrying)
                self._publish(
                    "task.retrying",
                    {
                        "task_id": retrying.task_id,
                        "retry_count": next_retry,
                        "max_retries": retrying.max_retries,
                        "error": error_detail,
                    },
                )
                requeued = retrying.transition(TaskStatus.QUEUED)
                self._tasks[requeued.task_id] = requeued
                self.queue.enqueue(requeued)
                self._record_task_status(requeued)
                logger.info("task retrying (%d/%d): %s", next_retry, retrying.max_retries, retrying.task_id)
                return retrying
            else:
                failed = running.transition(
                    TaskStatus.FAILED,
                    error=error_detail,
                )
                self._tasks[failed.task_id] = failed
                self._record_task_status(failed)
                self.memory.put(
                    MemoryRecord(
                        "task-results",
                        failed.task_id,
                        {"status": failed.status, "summary": result.summary, "output": dict(result.output)},
                    )
                )
                self._publish(
                    "task.failed",
                    {"task_id": failed.task_id, "status": failed.status, "error": error_detail},
                )
                self._publish(
                    "task.completed",
                    {"task_id": failed.task_id, "status": failed.status},
                )
                logger.info("task failed: %s", failed.task_id)
                return failed

    def dispatch_all(self, max_steps: int = 100) -> list[Task]:
        processed: list[Task] = []
        steps = 0
        while self.queue.size() > 0 and steps < max_steps:
            task = self.dispatch_next()
            if task is None:
                break
            processed.append(task)
            steps += 1
        return processed

    def _record_task_status(self, task: Task) -> None:
        self.memory.put(
            MemoryRecord(
                "task-status",
                task.task_id,
                {
                    "status": task.status,
                    "title": task.title,
                    "assigned_agent_id": task.assigned_agent_id,
                    "retry_count": task.retry_count,
                    "max_retries": task.max_retries,
                    "error": task.error,
                    "role": task.role.value if task.role else None,
                    "plan_id": task.plan_id,
                },
            )
        )

    def _authorize(
        self,
        agent_id: str,
        capability: str,
        approval_id: str | None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> None:
        agent = self.agents.get(agent_id).descriptor
        try:
            decision = self.policy.require(agent, capability, scope=scope)
        except PermissionError:
            self._audit(agent_id, "authorization", "denied", capability, task_id=task_id)
            raise PermissionError("authorization denied") from None
        if decision.approval_required and not self.approvals.is_approved(
            approval_id, agent_id, capability
        ):
            self._audit(agent_id, "authorization", "denied", capability, task_id=task_id)
            raise ApprovalRequired("explicit approval is required")
        self._audit(agent_id, "authorization", "allowed", capability, task_id=task_id)

    def _audit(
        self,
        actor_id: str,
        action: str,
        result: str,
        capability: str | None = None,
        *,
        request_id: str | None = None,
        task_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        self.audit.record(
            actor_id=actor_id, action=action, result=result, capability=capability,
            request_id=request_id, task_id=task_id, metadata=metadata,
        )

    def _publish(self, topic: str, payload: Mapping[str, object]) -> None:
        self.events.publish(Event(topic, redact_value(payload)))
