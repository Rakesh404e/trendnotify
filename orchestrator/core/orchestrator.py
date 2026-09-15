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

from .agent import AgentDescriptor, AgentHandler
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

    def register_agent(
        self, descriptor: AgentDescriptor, handler: AgentHandler | None = None
    ) -> None:
        self.agents.register(descriptor, handler)
        self._publish("agent.registered", {"agent_id": descriptor.agent_id})

    def register_tool(self, tool: ToolDefinition) -> None:
        self.tools.register(tool)
        self._publish("tool.registered", {"tool": tool.name})

    def submit(self, task: Task) -> Task:
        queued = task.transition(TaskStatus.QUEUED)
        self.queue.enqueue(queued)
        self._publish("task.queued", {"task_id": queued.task_id})
        logger.info("task queued: %s", queued.task_id)
        return queued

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
        registered = self.agents.select(task.requested_capabilities)
        if registered is None:
            self.queue.enqueue(task)
            self._publish("task.waiting_for_agent", {"task_id": task.task_id})
            return task
        running = task.transition(
            TaskStatus.RUNNING, assigned_agent_id=registered.descriptor.agent_id
        )
        self._publish("task.started", {"task_id": running.task_id})
        try:
            result = registered.handler.handle(running)  # type: ignore[union-attr]
        except Exception as error:
            result = TaskResult.failed("agent execution failed", error=type(error).__name__)
        completed = running.transition(
            TaskStatus.SUCCEEDED if result.success else TaskStatus.FAILED
        )
        self.memory.put(
            MemoryRecord(
                "task-results",
                completed.task_id,
                {"status": completed.status, "summary": result.summary},
            )
        )
        self._publish(
            "task.completed",
            {"task_id": completed.task_id, "status": completed.status},
        )
        logger.info("task completed: %s (%s)", completed.task_id, completed.status)
        return completed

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
