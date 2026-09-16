"""Coordinator with centralized authorization, approvals, credentials, audit, and durable state."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import logging
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.agents.registry import AgentRegistry, RegisteredAgent
from orchestrator.agents.resolver import EffectiveCapabilityResolver
from orchestrator.events.event_bus import Event, InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore, MemoryRecord
from orchestrator.memory.scoped import (
    MemoryCategory,
    MemoryItem,
    MemoryScope,
    can_access_memory,
)
from orchestrator.persistence.interfaces import (
    ExecutionHistoryRepository,
    PlanRepository,
    ScopedMemoryRepository,
    TaskRepository,
)
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import AuditLogger, InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import (
    CredentialBroker,
    CredentialGrant,
    CredentialRequest,
    InMemoryCredentialBroker,
)
from orchestrator.security.redaction import redact_value
from orchestrator.skills.models import CapabilityGap
from orchestrator.tools.tool_registry import ToolDefinition, ToolRegistry

from .agent import AgentDescriptor, AgentHandler, AgentRole, AgentStatus
from .policy import ApprovalStore, CapabilityRule, InMemoryApprovalStore, PolicyEngine
from .task import Task, TaskResult, TaskStatus

logger = logging.getLogger(__name__)


class ApprovalRequired(PermissionError):
    """Raised when a policy-permitted high-risk action lacks approval."""


class Orchestrator:
    """Coordinates tasks, plans, memory, and enforces capability authorization."""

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
        task_repo: TaskRepository | None = None,
        plan_repo: PlanRepository | None = None,
        history_repo: ExecutionHistoryRepository | None = None,
        scoped_memory: ScopedMemoryRepository | None = None,
        acquisition_service: Any | None = None,
        skill_repo: Any | None = None,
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

        self.task_repo = task_repo
        self.plan_repo = plan_repo
        self.history_repo = history_repo
        self.scoped_memory = scoped_memory

        self.acquisition_service = acquisition_service
        self.skill_repo = skill_repo

        # Initialize EffectiveCapabilityResolver if not already attached to agents
        if getattr(self.agents, "_resolver", None) is None:
            effective_skill_repo = self.skill_repo
            if effective_skill_repo is None and self.task_repo and hasattr(self.task_repo, "db"):
                try:
                    from orchestrator.skills.sqlite import SQLiteSkillRepository
                    effective_skill_repo = SQLiteSkillRepository(self.task_repo.db)
                    self.skill_repo = effective_skill_repo
                except Exception:
                    pass

            if effective_skill_repo is not None:
                self.resolver = EffectiveCapabilityResolver(
                    skill_repo=effective_skill_repo,
                    policy_engine=self.policy,
                    audit_logger=self.audit,
                )
                self.agents.set_resolver(self.resolver)
            else:
                self.resolver = None
        else:
            self.resolver = getattr(self.agents, "_resolver", None)

        # Auto-initialize acquisition service if db is available
        if self.acquisition_service is None and self.task_repo and hasattr(self.task_repo, "db"):
            try:
                from orchestrator.skills.discovery_service import AutonomousAcquisitionService
                from orchestrator.skills.sqlite import (
                    SQLiteAcquisitionRepository,
                    SQLiteKnowledgeRepository,
                    SQLiteMCPRepository,
                    SQLiteSkillRepository,
                )
                db = self.task_repo.db
                sk_repo = self.skill_repo or SQLiteSkillRepository(db)
                self.skill_repo = sk_repo
                mcp_repo = SQLiteMCPRepository(db)
                kn_repo = SQLiteKnowledgeRepository(db)
                acq_repo = SQLiteAcquisitionRepository(db)
                self.acquisition_service = AutonomousAcquisitionService(
                    skill_repo=sk_repo,
                    mcp_repo=mcp_repo,
                    knowledge_repo=kn_repo,
                    acquisition_repo=acq_repo,
                    policy_engine=self.policy,
                    credential_broker=self.credentials,
                    audit_logger=self.audit,
                )
            except Exception:
                pass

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
        if self.task_repo:
            self.task_repo.save_task(queued)
        self._publish("task.queued", {"task_id": queued.task_id, "title": queued.title})
        logger.info("task queued: %s", queued.task_id)
        return queued

    def get_task(self, task_id: str) -> Task | None:
        if task_id in self._tasks:
            return self._tasks[task_id]
        if self.task_repo:
            task = self.task_repo.get_task(task_id)
            if task:
                self._tasks[task_id] = task
                return task
        return None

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
        res = TaskResult.cancelled(summary=f"Task cancelled: {reason}", reason=reason)
        self.memory.put(
            MemoryRecord(
                "task-results",
                cancelled.task_id,
                {"status": cancelled.status, "summary": res.summary, "output": dict(res.output)},
            )
        )
        if self.task_repo:
            self.task_repo.save_task(cancelled, res)
        if self.history_repo:
            self.history_repo.record_execution(
                agent_id=cancelled.assigned_agent_id or "system",
                task_id=task_id,
                status=TaskStatus.CANCELLED.value,
                error=reason,
            )
        self._publish("task.cancelled", {"task_id": task_id, "reason": reason})
        return cancelled

    def cancel_plan(self, plan_id: str, reason: str = "Plan cancelled") -> list[Task]:
        cancelled: list[Task] = []
        for task in list(self._tasks.values()):
            if task.plan_id == plan_id and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RETRYING):
                c = self.cancel_task(task.task_id, reason=reason)
                cancelled.append(c)
        self._publish("plan.cancelled", {"plan_id": plan_id, "reason": reason, "cancelled_count": len(cancelled)})
        return cancelled

    def resume_task(self, task_id: str) -> Task:
        """Safely resumes a waiting or blocked task into the QUEUED state."""
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"task not found: {task_id}")
        if task.status not in (TaskStatus.WAITING_FOR_CAPABILITY, TaskStatus.WAITING_FOR_AUTHORIZATION, TaskStatus.BLOCKED):
            raise ValueError(f"task {task_id} is not in a waiting/blocked status (current: {task.status.value})")

        resumed = task.transition(TaskStatus.QUEUED, error=None)
        self._tasks[resumed.task_id] = resumed
        self.queue.enqueue(resumed)
        self._record_task_status(resumed)
        if self.task_repo:
            self.task_repo.save_task(resumed)

        self._audit(
            actor_id="orchestrator",
            action="task.resumed",
            result="resumed",
            task_id=task_id,
            metadata={"previous_status": task.status.value},
        )
        self._publish("task.resumed", {"task_id": task_id})
        logger.info("Task %s resumed into QUEUED state", task_id)
        return resumed

    def recover_state(self) -> tuple[Task, ...]:
        """Recover unfinished tasks after restart and re-enqueue them safely."""
        if not self.task_repo:
            return tuple()

        unfinished = self.task_repo.get_unfinished_tasks()
        recovered: list[Task] = []

        for task in unfinished:
            if task.status == TaskStatus.RUNNING:
                if task.can_retry():
                    recovered_task = task.transition(TaskStatus.RETRYING, retry_count=task.retry_count + 1)
                else:
                    recovered_task = task.transition(TaskStatus.QUEUED)
            else:
                recovered_task = task

            self._tasks[recovered_task.task_id] = recovered_task
            self.task_repo.save_task(recovered_task)
            self.queue.enqueue(recovered_task)
            self._record_task_status(recovered_task)
            recovered.append(recovered_task)

        self._audit(
            actor_id="system",
            action="runtime.recovered",
            result="succeeded",
            metadata={"recovered_count": len(recovered)},
        )
        self._publish("runtime.recovered", {"recovered_count": len(recovered)})
        logger.info("Runtime recovered %d unfinished tasks from persistence", len(recovered))
        return tuple(recovered)

    def store_memory(
        self,
        actor_id: str,
        category: MemoryCategory,
        scope: MemoryScope,
        key: str,
        content: str,
        *,
        scope_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> MemoryItem:
        """Create and store a scoped, secret-redacted memory item with audit logging."""
        item = MemoryItem.create(
            category=category,
            scope=scope,
            key=key,
            content=content,
            scope_id=scope_id,
            metadata=metadata,
            created_by=actor_id,
        )

        if self.scoped_memory:
            self.scoped_memory.save_memory(item)

        self.memory.put(
            MemoryRecord(
                f"scoped:{category.value}:{scope.value}",
                f"{scope_id or 'global'}:{key}",
                {"memory_id": item.memory_id, "content": item.content, "metadata": dict(item.metadata)},
            )
        )

        self._audit(
            actor_id=actor_id,
            action="memory.store",
            result="allowed",
            metadata={"memory_id": item.memory_id, "scope": scope.value, "category": category.value, "key": key},
        )
        return item

    def search_memory(
        self,
        actor_id: str,
        query: str,
        *,
        category: MemoryCategory | None = None,
        scope: MemoryScope | None = None,
        scope_id: str | None = None,
    ) -> tuple[MemoryItem, ...]:
        """Search memory with scope-based authorization checks and audit logging."""
        actor = self.agents.get(actor_id).descriptor

        if scope == MemoryScope.AGENT and scope_id != actor.agent_id and actor.role != AgentRole.ORCHESTRATOR:
            self._audit(
                actor_id=actor_id,
                action="memory.search",
                result="denied",
                metadata={"reason": "unauthorized_agent_scope", "target_scope_id": scope_id},
            )
            raise PermissionError("unauthorized to access private memory of another agent")

        if not self.scoped_memory:
            return tuple()

        results = self.scoped_memory.search_memory(
            query,
            category=category,
            scope=scope,
            scope_id=scope_id,
        )

        authorized_items = tuple(item for item in results if can_access_memory(actor, item))

        self._audit(
            actor_id=actor_id,
            action="memory.search",
            result="allowed",
            metadata={"query": query, "found_count": len(authorized_items)},
        )
        return authorized_items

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
        agent = self._get_agent_descriptor_for_auth(agent_id, context)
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
        """Pulls the next queued task and dispatches it, invoking autonomous acquisition if needed."""
        task = self.queue.dequeue()
        if task is None:
            return None

        # 1. Attempt agent selection with effective capabilities
        registered = self.agents.select(
            task.requested_capabilities,
            role=task.role,
            product_id=task.product_id,
            workspace_id=task.workspace_id,
        )

        # 2. If no agent matched:
        if registered is None:
            if not task.requested_capabilities or self.acquisition_service is None:
                # No capabilities requested or no acquisition service configured; task waits for compatible agent
                self.queue.enqueue(task)
                self._publish("task.waiting_for_agent", {"task_id": task.task_id})
                return task

            # Capabilities are missing: invoke Closed-Loop Autonomous Acquisition Hook
            return self._handle_capability_gap_and_acquire(task)

        # 3. Agent found: execute task
        return self._execute_task_with_agent(task, registered)

    def _handle_capability_gap_and_acquire(self, task: Task) -> Task:
        """Identifies missing capabilities, queries AutonomousAcquisitionService, refreshes, and retries."""
        # 1. Bounded retry limit check
        attempts = int(task.payload.get("_acquisition_attempts", 0)) if task.payload else 0
        max_attempts = 2

        if attempts >= max_attempts:
            blocked_task = task.transition(
                TaskStatus.WAITING_FOR_CAPABILITY,
                error=f"Exceeded max acquisition attempts ({max_attempts}) for capabilities: {sorted(task.requested_capabilities)}",
            )
            self._tasks[blocked_task.task_id] = blocked_task
            self._record_task_status(blocked_task)
            if self.task_repo:
                self.task_repo.save_task(blocked_task)

            self._audit(
                actor_id="orchestrator",
                action="acquisition.failed",
                result="failed",
                task_id=task.task_id,
                metadata={
                    "reason": "max_attempts_exceeded",
                    "capabilities": sorted(task.requested_capabilities),
                    "product_id": task.product_id,
                    "workspace_id": task.workspace_id,
                },
            )
            self._publish(
                "task.waiting_for_capability",
                {
                    "task_id": task.task_id,
                    "reason": "max_attempts_exceeded",
                    "capabilities": sorted(task.requested_capabilities),
                },
            )
            return blocked_task

        # 2. Identify missing capabilities and persist CapabilityGap
        missing_caps = sorted(list(task.requested_capabilities))
        gap_id = f"gap-{uuid4().hex[:8]}"
        gap = CapabilityGap(
            gap_id=gap_id,
            task_id=task.task_id,
            role=task.role.value if task.role else "general",
            missing_capabilities=tuple(missing_caps),
            description=task.title,
        )

        if self.acquisition_service and hasattr(self.acquisition_service, "acquisition_repo"):
            if hasattr(self.acquisition_service.acquisition_repo, "save_gap"):
                self.acquisition_service.acquisition_repo.save_gap(gap)

        self._audit(
            actor_id="orchestrator",
            action="capability_gap.detected",
            result="detected",
            task_id=task.task_id,
            metadata={
                "gap_id": gap_id,
                "missing_capabilities": missing_caps,
                "role": task.role.value if task.role else "general",
                "product_id": task.product_id,
                "workspace_id": task.workspace_id,
            },
        )

        # 3. PolicyEngine authorization check: orchestrator must be permitted to discover & register skills
        orchestrator_desc = AgentDescriptor(
            agent_id="orchestrator-acquirer",
            role=AgentRole.ORCHESTRATOR,
            capabilities=frozenset({Capability.SKILL_DISCOVER, Capability.SKILL_REGISTER}),
        )
        try:
            self.policy.require(orchestrator_desc, Capability.SKILL_DISCOVER)
            self.policy.require(orchestrator_desc, Capability.SKILL_REGISTER)
        except PermissionError as pe:
            denied_task = task.transition(TaskStatus.BLOCKED, error=f"Policy denied skill acquisition: {pe}")
            self._tasks[denied_task.task_id] = denied_task
            self._record_task_status(denied_task)
            if self.task_repo:
                self.task_repo.save_task(denied_task)

            self._audit(
                actor_id="orchestrator",
                action="acquisition.denied",
                result="denied",
                task_id=task.task_id,
                metadata={"reason": str(pe)},
            )
            return denied_task

        if not self.acquisition_service:
            no_svc_task = task.transition(
                TaskStatus.WAITING_FOR_CAPABILITY,
                error="AutonomousAcquisitionService is not configured",
            )
            self._tasks[no_svc_task.task_id] = no_svc_task
            self._record_task_status(no_svc_task)
            if self.task_repo:
                self.task_repo.save_task(no_svc_task)
            return no_svc_task

        # 4. Audit acquisition started
        self._audit(
            actor_id="orchestrator",
            action="acquisition.started",
            result="started",
            task_id=task.task_id,
            metadata={
                "missing_capabilities": missing_caps,
                "product_id": task.product_id,
                "workspace_id": task.workspace_id,
            },
        )

        # 5. Execute acquisition for missing capabilities
        acquired_any = False
        requires_cred = False
        cred_message = ""

        for cap in missing_caps:
            acq_res = self.acquisition_service.acquire_skill(
                query=cap,
                task_id=task.task_id,
                actor_id="orchestrator-acquirer",
                product_id=task.product_id,
                workspace_id=task.workspace_id,
            )
            if acq_res.get("status") == "succeeded":
                acquired_any = True
                self._ensure_capability_policy_rule(cap, task.role)
            elif acq_res.get("status") == "pending_authorization":
                requires_cred = True
                cred_message = acq_res.get("message", f"Capability '{cap}' requires credential authorization")
            else:
                mcp_res = self.acquisition_service.acquire_mcp(
                    query=cap,
                    task_id=task.task_id,
                    actor_id="orchestrator-acquirer",
                    product_id=task.product_id,
                    workspace_id=task.workspace_id,
                )
                if mcp_res.get("status") == "succeeded":
                    acquired_any = True
                    self._ensure_capability_policy_rule(cap, task.role)
                elif mcp_res.get("status") == "pending_authorization":
                    requires_cred = True
                    cred_message = mcp_res.get("message", f"MCP server for '{cap}' requires credential authorization")

        # Increment attempt counter
        new_payload = dict(task.payload)
        new_payload["_acquisition_attempts"] = attempts + 1
        task_with_attempts = replace(task, payload=new_payload)

        # 6. Dynamic Capability Refresh & Retry Dispatch
        if acquired_any:
            if self.resolver:
                self.resolver.invalidate_cache()
            elif hasattr(self.agents, "_resolver") and self.agents._resolver:
                self.agents._resolver.invalidate_cache()

            self._audit(
                actor_id="orchestrator",
                action="capability.refresh",
                result="refreshed",
                task_id=task.task_id,
                metadata={
                    "product_id": task.product_id,
                    "workspace_id": task.workspace_id,
                },
            )
            self._audit(
                actor_id="orchestrator",
                action="task.dispatch.retry",
                result="retrying",
                task_id=task.task_id,
                metadata={"capabilities": sorted(task.requested_capabilities)},
            )

            # Retry agent selection
            retry_agent = self.agents.select(
                task.requested_capabilities,
                role=task.role,
                product_id=task.product_id,
                workspace_id=task.workspace_id,
            )
            if retry_agent is not None:
                return self._execute_task_with_agent(task_with_attempts, retry_agent)

        # 7. Safe fallback: Credential required
        if requires_cred:
            waiting_task = task_with_attempts.transition(
                TaskStatus.WAITING_FOR_AUTHORIZATION,
                error=cred_message,
            )
            self._tasks[waiting_task.task_id] = waiting_task
            self._record_task_status(waiting_task)
            if self.task_repo:
                self.task_repo.save_task(waiting_task)

            self._audit(
                actor_id="orchestrator",
                action="task.waiting_for_authorization",
                result="waiting",
                task_id=task.task_id,
                metadata={"reason": cred_message},
            )
            return waiting_task

        # 8. Safe fallback: Capability could not be acquired or validated
        failed_task = task_with_attempts.transition(
            TaskStatus.WAITING_FOR_CAPABILITY,
            error=f"No approved skill/MCP available for capabilities: {missing_caps}",
        )
        self._tasks[failed_task.task_id] = failed_task
        self._record_task_status(failed_task)
        if self.task_repo:
            self.task_repo.save_task(failed_task)

        self._audit(
            actor_id="orchestrator",
            action="task.waiting_for_capability",
            result="waiting",
            task_id=task.task_id,
            metadata={"missing_capabilities": missing_caps},
        )
        self._publish(
            "task.waiting_for_capability",
            {"task_id": task.task_id, "missing_capabilities": missing_caps},
        )
        return failed_task

    def _execute_task_with_agent(self, task: Task, registered: RegisteredAgent) -> Task:
        """Executes a dispatched task with the selected agent handler."""
        running = task.transition(
            TaskStatus.RUNNING, assigned_agent_id=registered.descriptor.agent_id
        )
        self._tasks[running.task_id] = running
        self._record_task_status(running)
        if self.task_repo:
            self.task_repo.save_task(running)

        self._publish("task.started", {"task_id": running.task_id, "agent_id": registered.descriptor.agent_id})

        start_time = datetime.now()
        try:
            result = registered.handler.handle(running)  # type: ignore[union-attr]
        except Exception as error:
            error_msg = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
            result = TaskResult.failed("agent execution failed", error=error_msg)
        end_time = datetime.now()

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
            if self.task_repo:
                self.task_repo.save_task(completed, result)
            if self.history_repo:
                self.history_repo.record_execution(
                    agent_id=registered.descriptor.agent_id,
                    task_id=completed.task_id,
                    status=completed.status.value,
                    retry_count=completed.retry_count,
                    start_time=start_time,
                    end_time=end_time,
                    result_summary=result.summary,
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
                if self.task_repo:
                    self.task_repo.save_task(retrying)
                if self.history_repo:
                    self.history_repo.record_execution(
                        agent_id=registered.descriptor.agent_id,
                        task_id=retrying.task_id,
                        status=TaskStatus.RETRYING.value,
                        retry_count=next_retry,
                        start_time=start_time,
                        end_time=end_time,
                        error=error_detail,
                    )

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
                if self.task_repo:
                    self.task_repo.save_task(requeued)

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
                if self.task_repo:
                    self.task_repo.save_task(failed, result)
                if self.history_repo:
                    self.history_repo.record_execution(
                        agent_id=registered.descriptor.agent_id,
                        task_id=failed.task_id,
                        status=TaskStatus.FAILED.value,
                        retry_count=failed.retry_count,
                        start_time=start_time,
                        end_time=end_time,
                        error=error_detail,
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

    def _ensure_capability_policy_rule(self, capability: str, role: AgentRole | None = None) -> None:
        """Ensure policy engine allows execution of this dynamically acquired capability."""
        if hasattr(self.policy, "has_rule") and not self.policy.has_rule(capability):
            allowed = {
                AgentRole.DEVELOPER.value,
                AgentRole.RESEARCH.value,
                AgentRole.QA.value,
                AgentRole.SECURITY.value,
                AgentRole.ORCHESTRATOR.value,
                AgentRole.OPERATOR.value,
                AgentRole.ADMIN.value,
            }
            if role:
                allowed.add(role.value if isinstance(role, AgentRole) else str(role))
            self.policy.add_rule(CapabilityRule(capability=capability, allowed_roles=frozenset(allowed)))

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

    def _get_agent_descriptor_for_auth(
        self, agent_id: str, scope: Mapping[str, object] | None = None
    ) -> AgentDescriptor:
        if hasattr(self.agents, "get_effective_descriptor"):
            p_id = str(scope.get("product_id")) if scope and "product_id" in scope else None
            w_id = str(scope.get("workspace_id")) if scope and "workspace_id" in scope else None
            return self.agents.get_effective_descriptor(agent_id, product_id=p_id, workspace_id=w_id)
        return self.agents.get(agent_id).descriptor

    def _authorize(
        self,
        agent_id: str,
        capability: str,
        approval_id: str | None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> None:
        agent = self._get_agent_descriptor_for_auth(agent_id, scope)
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
