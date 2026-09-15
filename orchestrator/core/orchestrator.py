"""Coordinator for the pluggable TrendNotify orchestration components."""

from __future__ import annotations

import logging
from typing import Mapping

from orchestrator.agents.registry import AgentRegistry
from orchestrator.events.event_bus import Event, InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore, MemoryRecord
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.tools.tool_registry import ToolDefinition, ToolRegistry

from .agent import AgentDescriptor, AgentHandler
from .policy import ApprovalStore, InMemoryApprovalStore, PolicyEngine
from .task import Task, TaskResult, TaskStatus

logger = logging.getLogger(__name__)


class ApprovalRequired(PermissionError):
    """Raised when a policy-permitted high-risk action lacks approval."""


class Orchestrator:
    """Coordinates tasks, agents, policy, memory, events, and tools."""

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
    ) -> None:
        self.policy = policy
        self.agents = agents or AgentRegistry()
        self.queue = queue or InMemoryTaskQueue()
        self.events = events or InMemoryEventBus()
        self.memory = memory or InMemoryMemoryStore()
        self.tools = tools or ToolRegistry()
        self.approvals = approvals or InMemoryApprovalStore()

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

    def request_approval(self, agent_id: str, capability: str) -> str:
        agent = self.agents.get(agent_id).descriptor
        decision = self.policy.require(agent, capability)
        if not decision.approval_required:
            raise ValueError(f"{capability} does not require approval")
        request = self.approvals.create(agent_id, capability)
        self._publish(
            "approval.requested",
            {"approval_id": request.approval_id, "capability": capability},
        )
        return request.approval_id

    def authorize_tool(
        self, agent_id: str, tool_name: str, approval_id: str | None = None
    ) -> ToolDefinition:
        agent = self.agents.get(agent_id).descriptor
        tool = self.tools.get(tool_name)
        decision = self.policy.require(agent, tool.capability)
        if decision.approval_required and not self.approvals.is_approved(
            approval_id, agent_id, tool.capability
        ):
            raise ApprovalRequired(f"{tool.capability} requires explicit approval")
        return tool

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
        approval_id: str | None = None,
    ) -> Mapping[str, object]:
        tool = self.authorize_tool(agent_id, tool_name, approval_id)
        if tool.handler is None:
            raise NotImplementedError(f"tool is not integrated: {tool_name}")
        self._publish("tool.requested", {"agent_id": agent_id, "tool": tool_name})
        return tool.handler(arguments)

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

    def _publish(self, topic: str, payload: Mapping[str, object]) -> None:
        self.events.publish(Event(topic, payload))
