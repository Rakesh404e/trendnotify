"""Secure, policy-governed control plane service for TrendNotify."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import Task
from orchestrator.persistence.interfaces import (
    ConfigVersionRepository,
    ControlStateRepository,
    NotificationRepository,
    SourceControlRepository,
    TaskRepository,
    TopicFilterRepository,
    TrendSignalRepository,
)
from orchestrator.products.base import Product, ProductRegistry, ProductStatus
from orchestrator.products.interfaces import ProductRepository, WorkspaceRepository
from orchestrator.products.trend_intelligence import TREND_INTELLIGENCE_DESCRIPTOR, TrendIntelligenceProduct
from orchestrator.products.workspace import Workspace
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.trends.filter import TopicFilterCriteria

logger = logging.getLogger(__name__)
UTC = timezone.utc


class ControlPlane:
    """Provider-agnostic, policy-enforced control service."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        control_repo: ControlStateRepository,
        source_repo: SourceControlRepository,
        filter_repo: TopicFilterRepository,
        version_repo: ConfigVersionRepository,
        signal_repo: TrendSignalRepository,
        task_repo: TaskRepository,
        notification_repo: NotificationRepository,
        scheduler: Any = None,
        delivery_loop: Any = None,
        orchestrator: Any = None,
        product_repo: ProductRepository | None = None,
        workspace_repo: WorkspaceRepository | None = None,
        product_registry: ProductRegistry | None = None,
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.control_repo = control_repo
        self.source_repo = source_repo
        self.filter_repo = filter_repo
        self.version_repo = version_repo
        self.signal_repo = signal_repo
        self.task_repo = task_repo
        self.notification_repo = notification_repo
        self.scheduler = scheduler
        self.delivery_loop = delivery_loop
        self.orchestrator = orchestrator

        self.product_repo = product_repo
        self.workspace_repo = workspace_repo
        self.product_registry = product_registry or ProductRegistry()
        self.product_registry.register(TREND_INTELLIGENCE_DESCRIPTOR)

        if self.product_repo and not self.product_repo.get_product("trend_intelligence"):
            try:
                self.product_repo.save_product(TrendIntelligenceProduct().to_product())
            except Exception:
                pass

    def _authorize(self, actor_id: str, actor_role: str | AgentRole, capability: Capability | str) -> None:
        role_enum = actor_role if isinstance(actor_role, AgentRole) else AgentRole(actor_role)
        cap_val = capability.value if hasattr(capability, "value") else str(capability)
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role_enum,
            capabilities=frozenset({cap_val}),
        )
        decision = self.policy_engine.evaluate(agent=agent_desc, capability=cap_val)
        if not decision.permitted:
            self.audit_logger.record(
                actor_id=actor_id,
                action="control.denied",
                result="denied",
                capability=str(cap_val),
                metadata={"reason": decision.reason, "role": str(role_enum)},
            )
            raise PermissionError(f"Action denied: {decision.reason}")

    # --- Platform Product Controls ---
    def list_products(self, *, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_READ)
        products = []
        if self.product_repo:
            for p in self.product_repo.list_products():
                products.append(p.to_dict())
        else:
            for desc in self.product_registry.list_descriptors():
                products.append(desc.to_dict())
        return products

    def get_product(self, product_id: str, *, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any] | None:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_READ)
        if self.product_repo:
            p = self.product_repo.get_product(product_id)
            if p:
                return p.to_dict()
        desc = self.product_registry.get_descriptor(product_id)
        return desc.to_dict() if desc else None

    def pause_product(self, product_id: str, *, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_MANAGE)
        if not self.product_repo:
            raise RuntimeError("Product repository not configured")
        prod = self.product_repo.get_product(product_id)
        if not prod:
            raise ValueError(f"Unknown product: {product_id}")
        self.product_repo.set_product_status(product_id, ProductStatus.PAUSED)
        self.version_repo.record_change(
            config_type=f"product:{product_id}",
            previous_value={"status": prod.status.value},
            new_value={"status": ProductStatus.PAUSED.value},
            changed_by=actor_id,
            reason=reason or "Product paused via Control Plane",
        )
        self.audit_logger.record(
            actor_id=actor_id,
            action="product.paused",
            result="paused",
            capability=Capability.PRODUCT_MANAGE,
            metadata={"product_id": product_id, "reason": reason},
        )
        return {"status": "succeeded", "product_id": product_id, "product_status": "paused"}

    def resume_product(self, product_id: str, *, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_MANAGE)
        if not self.product_repo:
            raise RuntimeError("Product repository not configured")
        prod = self.product_repo.get_product(product_id)
        if not prod:
            raise ValueError(f"Unknown product: {product_id}")
        self.product_repo.set_product_status(product_id, ProductStatus.ACTIVE)
        self.version_repo.record_change(
            config_type=f"product:{product_id}",
            previous_value={"status": prod.status.value},
            new_value={"status": ProductStatus.ACTIVE.value},
            changed_by=actor_id,
            reason=reason or "Product resumed via Control Plane",
        )
        self.audit_logger.record(
            actor_id=actor_id,
            action="product.resumed",
            result="active",
            capability=Capability.PRODUCT_MANAGE,
            metadata={"product_id": product_id, "reason": reason},
        )
        return {"status": "succeeded", "product_id": product_id, "product_status": "active"}

    # --- Workspace Controls ---
    def list_workspaces(self, *, product_id: str | None = None, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.WORKSPACE_READ)
        if not self.workspace_repo:
            return []
        return [w.to_dict() for w in self.workspace_repo.list_workspaces(product_id=product_id)]

    def create_workspace(self, workspace_id: str, name: str, product_id: str, *, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.WORKSPACE_CREATE)
        if not re.match(r"^[a-zA-Z0-9_\-]{2,64}$", workspace_id):
            raise ValueError(f"Invalid workspace_id: {workspace_id}")
        if not self.workspace_repo:
            raise RuntimeError("Workspace repository not configured")
        ws = Workspace(workspace_id=workspace_id, name=name, product_id=product_id)
        self.workspace_repo.save_workspace(ws)
        self.audit_logger.record(
            actor_id=actor_id,
            action="workspace.created",
            result="created",
            capability=Capability.WORKSPACE_CREATE,
            metadata={"workspace_id": workspace_id, "name": name, "product_id": product_id},
        )
        return {"status": "succeeded", "workspace": ws.to_dict()}

    def pause_runtime(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_PAUSE)
        prev = self.control_repo.get_runtime_state()
        self.control_repo.set_runtime_state("paused", actor_id)
        ver_id = self.version_repo.record_change("runtime_state", {"runtime_status": prev}, {"runtime_status": "paused"}, actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="runtime.paused", result="succeeded", capability=Capability.RUNTIME_PAUSE, metadata={"reason": reason, "version_id": ver_id})
        return {"status": "succeeded", "runtime_state": "paused", "reason": reason}

    def resume_runtime(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_RESUME)
        prev = self.control_repo.get_runtime_state()
        self.control_repo.set_runtime_state("active", actor_id)
        ver_id = self.version_repo.record_change("runtime_state", {"runtime_status": prev}, {"runtime_status": "active"}, actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="runtime.resumed", result="succeeded", capability=Capability.RUNTIME_RESUME, metadata={"reason": reason, "version_id": ver_id})
        return {"status": "succeeded", "runtime_state": "active", "reason": reason}

    def pause_source(self, source_name: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SOURCE_PAUSE)
        if not re.match(r"^[a-zA-Z0-9_\-]{2,32}$", source_name):
            raise ValueError(f"Invalid source name: {source_name}")

        ctrl = self.source_repo.get_source_control(source_name)
        interval = ctrl["configured_interval"] if ctrl else 300.0
        self.source_repo.set_source_control(source_name, enabled=True, is_paused=True, interval=interval, updated_by=actor_id)
        ver_id = self.version_repo.record_change(f"source:{source_name}", {"is_paused": False}, {"is_paused": True}, actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="source.paused", result="succeeded", capability=Capability.SOURCE_PAUSE, metadata={"source": source_name, "reason": reason, "version_id": ver_id})
        return {"status": "succeeded", "source": source_name, "is_paused": True}

    def resume_source(self, source_name: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SOURCE_RESUME)
        if not re.match(r"^[a-zA-Z0-9_\-]{2,32}$", source_name):
            raise ValueError(f"Invalid source name: {source_name}")

        ctrl = self.source_repo.get_source_control(source_name)
        interval = ctrl["configured_interval"] if ctrl else 300.0
        self.source_repo.set_source_control(source_name, enabled=True, is_paused=False, interval=interval, updated_by=actor_id)
        ver_id = self.version_repo.record_change(f"source:{source_name}", {"is_paused": True}, {"is_paused": False}, actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="source.resumed", result="succeeded", capability=Capability.SOURCE_RESUME, metadata={"source": source_name, "reason": reason, "version_id": ver_id})
        return {"status": "succeeded", "source": source_name, "is_paused": False}

    def configure_source(self, source_name: str, interval: float, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SOURCE_CONFIGURE)
        if not re.match(r"^[a-zA-Z0-9_\-]{2,32}$", source_name):
            raise ValueError(f"Invalid source name: {source_name}")
        if interval < 30.0 or interval > 86400.0:
            raise ValueError(f"Polling interval must be between 30 and 86400 seconds (got {interval})")

        ctrl = self.source_repo.get_source_control(source_name)
        prev_interval = ctrl["configured_interval"] if ctrl else 300.0
        is_paused = ctrl["is_paused"] if ctrl else False
        self.source_repo.set_source_control(source_name, enabled=True, is_paused=is_paused, interval=interval, updated_by=actor_id)
        if self.scheduler:
            self.scheduler.register_source(source_name, configured_interval=interval)
        ver_id = self.version_repo.record_change(f"source:{source_name}", {"configured_interval": prev_interval}, {"configured_interval": interval}, actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="source.configured", result="succeeded", capability=Capability.SOURCE_CONFIGURE, metadata={"source": source_name, "interval": interval, "version_id": ver_id})
        return {"status": "succeeded", "source": source_name, "configured_interval": interval}

    def reset_source_backoff(self, source_name: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SOURCE_CONFIGURE)
        if self.scheduler:
            state = self.scheduler.get_state(source_name)
            if state:
                state.current_interval = state.configured_interval
                state.consecutive_empty = 0
                state.consecutive_errors = 0
                state.last_error = None
                state.status = "active"
        self.audit_logger.record(actor_id=actor_id, action="source.backoff_reset", result="succeeded", capability=Capability.SOURCE_CONFIGURE, metadata={"source": source_name})
        return {"status": "succeeded", "source": source_name, "message": "Backoff reset to configured interval"}

    def configure_topic_filter(self, criteria: TopicFilterCriteria, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.TOPIC_FILTER_CONFIGURE)
        if criteria.min_score < 0.1:
            raise ValueError("min_score must be >= 0.1")
        if criteria.min_source_diversity < 1:
            raise ValueError("min_source_diversity must be >= 1")

        prev = self.filter_repo.get_filter().to_dict()
        self.filter_repo.save_filter(criteria, actor_id)
        ver_id = self.version_repo.record_change("topic_filter", prev, criteria.to_dict(), actor_id, reason)
        self.audit_logger.record(actor_id=actor_id, action="topic.filter.changed", result="succeeded", capability=Capability.TOPIC_FILTER_CONFIGURE, metadata={"criteria": criteria.to_dict(), "version_id": ver_id})
        return {"status": "succeeded", "criteria": criteria.to_dict()}

    def get_topic_filter(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        return self.filter_repo.get_filter().to_dict()

    def list_sources(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        persisted = self.source_repo.list_source_controls()
        sched_states = self.scheduler.get_all_states() if self.scheduler else {}
        sources: dict[str, Any] = {}
        all_names = set(persisted.keys()) | set(sched_states.keys())
        for name in all_names:
            p = persisted.get(name, {})
            s = sched_states.get(name, {})
            sources[name] = {
                "source_name": name,
                "is_paused": p.get("is_paused", False),
                "configured_interval": p.get("configured_interval", s.get("configured_interval", 300.0)),
                "current_interval": s.get("current_interval", p.get("configured_interval", 300.0)),
                "status": "paused" if p.get("is_paused") else s.get("status", "active"),
                "consecutive_empty": s.get("consecutive_empty", 0),
                "consecutive_errors": s.get("consecutive_errors", 0),
                "last_error": s.get("last_error"),
            }
        return {"status": "succeeded", "sources": sources}

    def list_tasks(self, status: str | None = None, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.TASK_READ)
        tasks: list[dict[str, Any]] = []
        if hasattr(self.task_repo, "db"):
            query = "SELECT task_id, title, role, status, priority, created_at FROM tasks"
            params: list[Any] = []
            if status:
                query += " WHERE status = ?"
                params.append(status)
            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(limit)
            rows = self.task_repo.db._conn.execute(query, tuple(params)).fetchall()
            for r in rows:
                tasks.append({"task_id": r[0], "title": r[1], "role": r[2], "status": r[3], "priority": r[4], "created_at": r[5]})
        return {"status": "succeeded", "tasks": tasks}

    def list_trends(self, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.TREND_READ)
        signals = self.signal_repo.list_signals(limit=limit)
        return {"status": "succeeded", "trends": [s.to_dict() for s in signals]}

    def list_notifications(self, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.NOTIFICATION_READ)
        items = self.notification_repo.list_recent(limit=limit)
        return {"status": "succeeded", "notifications": list(items)}

    def trigger_ingestion(self, source_name: str | None = None, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.INGESTION_TRIGGER)
        if self.delivery_loop:
            res = self.delivery_loop.run_cycle(actor_id=actor_id, actor_role=actor_role)
            self.audit_logger.record(actor_id=actor_id, action="ingestion.triggered", result="succeeded", capability=Capability.INGESTION_TRIGGER, metadata={"items_ingested": res.items_ingested})
            return {"status": "succeeded", "items_ingested": res.items_ingested, "signals_detected": len(res.signals_detected), "notifications_sent": len(res.notifications_sent)}
        return {"status": "failed", "message": "Delivery loop not attached to control plane"}

    def trigger_research(self, topic: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RESEARCH_TRIGGER)
        if not topic or not topic.strip():
            raise ValueError("Topic must not be empty")

        task = Task.create(
            title=f"Manual Research: {topic.strip()}",
            role=AgentRole.RESEARCH,
            payload={"topic": topic.strip(), "instructions": "Synthesize market drivers and operational takeaways."},
        )
        self.task_repo.save_task(task)
        self.audit_logger.record(actor_id=actor_id, action="research.triggered", result="succeeded", capability=Capability.RESEARCH_TRIGGER, task_id=task.task_id, metadata={"topic": topic})
        return {"status": "succeeded", "task_id": task.task_id, "topic": topic}

    def view_config(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        return {
            "status": "succeeded",
            "runtime_state": self.control_repo.get_runtime_state(),
            "sources": self.source_repo.list_source_controls(),
            "topic_filter": self.filter_repo.get_filter().to_dict(),
            "recent_versions": list(self.version_repo.list_versions(limit=10)),
        }

    get_status = view_config
