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
from orchestrator.core.task import Task, TaskStatus
from orchestrator.persistence.interfaces import (
    ConfigVersionRepository,
    ControlStateRepository,
    NotificationRepository,
    SourceControlRepository,
    TaskRepository,
    TopicFilterRepository,
    TrendSignalRepository,
)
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
        product_repo: Any = None,
        workspace_repo: Any = None,
        product_registry: Any = None,
        operator_service: Any = None,
        opportunity_repo: Any = None,
        cycle_repo: Any = None,
        execution_manager: Any = None,
    ) -> None:
        self.product_repo = product_repo
        self.workspace_repo = workspace_repo
        self.product_registry = product_registry
        self.operator_service = operator_service
        self.opportunity_repo = opportunity_repo
        self.cycle_repo = cycle_repo
        self.execution_manager = execution_manager
        if self.product_repo and not self.product_repo.get_product("trend_intelligence"):
            from orchestrator.products.trend_intelligence import TrendIntelligenceProduct
            self.product_repo.save_product(TrendIntelligenceProduct().to_product())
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

    def _authorize(self, actor_id: str, actor_role: str | AgentRole, capability: Capability | str) -> None:
        role_enum = actor_role if isinstance(actor_role, AgentRole) else AgentRole(actor_role)
        cap_val = capability if isinstance(capability, Capability) else Capability(capability)
        desc = AgentDescriptor(
            agent_id=actor_id,
            role=role_enum,
            capabilities=frozenset({cap_val}),
        )
        decision = self.policy_engine.evaluate(desc, cap_val)
        if not decision.permitted:
            self.audit_logger.record(
                actor_id=actor_id,
                action="control.denied",
                result="denied",
                capability=str(cap_val),
                metadata={"reason": decision.reason, "role": str(role_enum)},
            )
            raise PermissionError(f"Action denied: {decision.reason}")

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

    def list_tasks(
        self,
        status: str | None = None,
        limit: int = 20,
        actor_id: str = "cli-admin",
        actor_role: str | AgentRole = AgentRole.ADMIN,
        **kwargs: Any,
    ) -> dict[str, Any]:
        # Handle if called positionally as list_tasks(actor_id, actor_role)
        if isinstance(limit, (AgentRole, str)):
            actual_actor = status if isinstance(status, str) else actor_id
            actual_role = limit
            actual_status = kwargs.get("status")
            actual_limit = int(kwargs.get("limit", 20))
        else:
            actual_actor = actor_id
            actual_role = actor_role
            actual_status = status
            actual_limit = int(limit)

        self._authorize(actual_actor, actual_role, Capability.TASK_READ)
        tasks: list[dict[str, Any]] = []
        if hasattr(self.task_repo, "db"):
            query = "SELECT task_id, title, role, status, created_at FROM tasks"
            params: list[Any] = []
            if actual_status:
                query += " WHERE status = ?"
                params.append(actual_status)
            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(actual_limit)
            rows = self.task_repo.db._conn.execute(query, tuple(params)).fetchall()
            for r in rows:
                tasks.append({"task_id": r[0], "title": r[1], "role": r[2], "status": r[3], "created_at": r[4]})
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

    # Compatibility
    def get_status(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        return self.view_config(actor_id, actor_role)

    def get_runtime_status(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        return self.view_config(actor_id, actor_role)

    # Products & Workspaces
    def list_products(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_READ)
        if not getattr(self, "product_repo", None):
            return []
        products = self.product_repo.list_products()
        return [p.to_dict() for p in products]

    def get_product(self, product_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any] | None:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_READ)
        if not getattr(self, "product_repo", None):
            return None
        p = self.product_repo.get_product(product_id)
        return p.to_dict() if p else None

    def pause_product(self, product_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_MANAGE)
        if getattr(self, "product_repo", None):
            from orchestrator.products.base import ProductStatus
            self.product_repo.update_status(product_id, ProductStatus.PAUSED)
        self.audit_logger.record(actor_id=actor_id, action="product.paused", result="succeeded", capability=Capability.PRODUCT_MANAGE, metadata={"product_id": product_id, "reason": reason})
        return {"status": "succeeded", "product_id": product_id, "product_status": "paused"}

    def resume_product(self, product_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, reason: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.PRODUCT_MANAGE)
        if getattr(self, "product_repo", None):
            from orchestrator.products.base import ProductStatus
            self.product_repo.update_status(product_id, ProductStatus.ACTIVE)
        self.audit_logger.record(actor_id=actor_id, action="product.resumed", result="succeeded", capability=Capability.PRODUCT_MANAGE, metadata={"product_id": product_id, "reason": reason})
        return {"status": "succeeded", "product_id": product_id, "product_status": "active"}

    def list_workspaces(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.WORKSPACE_READ)
        if not getattr(self, "workspace_repo", None):
            return []
        workspaces = self.workspace_repo.list_workspaces(product_id=product_id)
        return [w.to_dict() for w in workspaces]

    def create_workspace(self, workspace_id: str, name: str, product_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.WORKSPACE_CREATE)
        from orchestrator.products.workspace import Workspace
        ws = Workspace(workspace_id=workspace_id, name=name, product_id=product_id)
        if getattr(self, "workspace_repo", None):
            self.workspace_repo.save_workspace(ws)
        self.audit_logger.record(actor_id=actor_id, action="workspace.created", result="succeeded", capability=Capability.WORKSPACE_CREATE, metadata={"workspace_id": workspace_id, "product_id": product_id})
        return {"status": "succeeded", "workspace": ws.to_dict()}

    # Operator & Opportunities
    def list_opportunities(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.OPPORTUNITY_READ)
        if not getattr(self, "opportunity_repo", None):
            return []
        from orchestrator.operator.models import OpportunityStatus
        stat_enum = OpportunityStatus(status) if status else None
        opps = self.opportunity_repo.list_opportunities(product_id=product_id, status=stat_enum)
        return [o.to_dict() for o in opps]

    def get_opportunity(self, opportunity_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any] | None:
        self._authorize(actor_id, actor_role, Capability.OPPORTUNITY_READ)
        if not getattr(self, "opportunity_repo", None):
            return None
        opp = self.opportunity_repo.get_opportunity(opportunity_id)
        return opp.to_dict() if opp else None

    def trigger_operator_cycle(self, product_id: str, workspace_id: str = "default", actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_TRIGGER)
        if not getattr(self, "operator_service", None):
            raise RuntimeError("AutonomousProductOperator is not initialized on this control plane")
        role_enum = actor_role if isinstance(actor_role, AgentRole) else AgentRole(actor_role)
        result = self.operator_service.run_cycle(
            product_id=product_id,
            workspace_id=workspace_id,
            actor_id=actor_id,
            actor_role=role_enum,
        )
        return result.to_dict()

    def get_operator_status(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_READ)
        cycles = self.cycle_repo.list_cycles(product_id=product_id, limit=5) if getattr(self, "cycle_repo", None) else ()
        opps = self.opportunity_repo.list_opportunities(product_id=product_id) if getattr(self, "opportunity_repo", None) else ()
        return {
            "status": "succeeded",
            "product_id": product_id or "all",
            "total_opportunities": len(opps),
            "recent_cycles": [c.to_dict() for c in cycles],
        }

    # Observability Layer
    def get_agent_status(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_agent_status()

    def get_active_tasks(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.TASK_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_active_tasks()

    def get_task_details(self, task_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any] | None:
        self._authorize(actor_id, actor_role, Capability.TASK_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_task_details(task_id)

    def get_recent_events(self, limit: int = 25, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_recent_events(limit)

    def get_operator_history(self, product_id: str | None = None, limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_operator_summary(product_id=product_id)

    def get_deployment_status(self, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        if not getattr(self, "observability_service", None):
            from orchestrator.telemetry.observability import OperatorObservabilityService
            self.observability_service = OperatorObservabilityService(self.task_repo.db)
        return self.observability_service.get_deployment_status()

    # Phase 14: Skill + MCP + Knowledge Acquisition Methods
    def _get_skills_service(self) -> Any:
        if not getattr(self, "_acquisition_service", None):
            from orchestrator.skills.discovery_service import AutonomousAcquisitionService
            from orchestrator.skills.sqlite import (
                SQLiteSkillRepository,
                SQLiteMCPRepository,
                SQLiteKnowledgeRepository,
                SQLiteAcquisitionRepository,
            )
            db = self.task_repo.db
            self._skill_repo = SQLiteSkillRepository(db)
            self._mcp_repo = SQLiteMCPRepository(db)
            self._knowledge_repo = SQLiteKnowledgeRepository(db)
            self._acquisition_repo = SQLiteAcquisitionRepository(db)
            self._acquisition_service = AutonomousAcquisitionService(
                skill_repo=self._skill_repo,
                mcp_repo=self._mcp_repo,
                knowledge_repo=self._knowledge_repo,
                acquisition_repo=self._acquisition_repo,
                policy_engine=self.policy_engine,
                credential_broker=getattr(self, "credential_broker", None),
                audit_logger=self.audit_logger,
            )
        return self._acquisition_service

    def list_skills(self, domain: str | None = None, status: str | None = None, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_READ)
        svc = self._get_skills_service()
        items = svc.skill_repo.list_skills(domain=domain, status=status, limit=limit, product_id=product_id)
        return {"status": "succeeded", "skills": [s.to_dict() for s in items]}

    def search_skills(self, query: str, limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_READ)
        svc = self._get_skills_service()
        items = svc.skill_repo.search_skills(query=query, limit=limit, product_id=product_id)
        return {"status": "succeeded", "skills": [s.to_dict() for s in items]}

    def get_skill(self, skill_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_READ)
        svc = self._get_skills_service()
        item = svc.skill_repo.get_skill(skill_id)
        if not item:
            return {"status": "not_found", "message": f"Skill {skill_id} not found"}
        return {"status": "succeeded", "skill": item.to_dict()}

    def discover_skill(self, query: str, domain: str | None = None, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_DISCOVER)
        svc = self._get_skills_service()
        return svc.acquire_skill(query, domain=domain, actor_id=actor_id, product_id=product_id)

    def quarantine_skill(self, skill_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_MANAGE)
        from orchestrator.skills.models import LifecycleStatus
        svc = self._get_skills_service()
        ok = svc.skill_repo.update_status(skill_id, LifecycleStatus.QUARANTINED)
        return {"status": "succeeded" if ok else "failed", "skill_id": skill_id, "lifecycle_status": "quarantined"}

    def deactivate_skill(self, skill_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.SKILL_MANAGE)
        from orchestrator.skills.models import LifecycleStatus
        svc = self._get_skills_service()
        ok = svc.skill_repo.update_status(skill_id, LifecycleStatus.DEACTIVATED)
        return {"status": "succeeded" if ok else "failed", "skill_id": skill_id, "lifecycle_status": "deactivated"}

    def list_mcps(self, activation_state: str | None = None, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_READ)
        svc = self._get_skills_service()
        items = svc.mcp_repo.list_mcps(activation_state=activation_state, limit=limit, product_id=product_id)
        return {"status": "succeeded", "mcps": [m.to_dict() for m in items]}

    def search_mcps(self, query: str, limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_READ)
        svc = self._get_skills_service()
        items = svc.mcp_repo.search_mcps(query=query, limit=limit, product_id=product_id)
        return {"status": "succeeded", "mcps": [m.to_dict() for m in items]}

    def get_mcp(self, mcp_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_READ)
        svc = self._get_skills_service()
        item = svc.mcp_repo.get_mcp(mcp_id)
        if not item:
            return {"status": "not_found", "message": f"MCP {mcp_id} not found"}
        return {"status": "succeeded", "mcp": item.to_dict()}

    def discover_mcp(self, query: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_DISCOVER)
        svc = self._get_skills_service()
        return svc.acquire_mcp(query, actor_id=actor_id, product_id=product_id)

    def quarantine_mcp(self, mcp_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_MANAGE)
        svc = self._get_skills_service()
        ok = svc.mcp_repo.update_state(mcp_id, "quarantined")
        return {"status": "succeeded" if ok else "failed", "mcp_id": mcp_id, "activation_state": "quarantined"}

    def deactivate_mcp(self, mcp_id: str, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.MCP_MANAGE)
        svc = self._get_skills_service()
        ok = svc.mcp_repo.update_state(mcp_id, "inactive")
        return {"status": "succeeded" if ok else "failed", "mcp_id": mcp_id, "activation_state": "inactive"}

    def list_knowledge(self, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN, product_id: str | None = None) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.KNOWLEDGE_READ)
        svc = self._get_skills_service()
        items = svc.knowledge_repo.list_knowledge(limit=limit, product_id=product_id)
        return {"status": "succeeded", "knowledge_items": [k.to_dict() for k in items]}

    def search_knowledge(self, query: str, limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.KNOWLEDGE_READ)
        svc = self._get_skills_service()
        items = svc.knowledge_repo.search_knowledge(query=query, limit=limit)
        return {"status": "succeeded", "knowledge_items": [k.to_dict() for k in items]}

    def discover_knowledge(self, query: str, limit: int = 3, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.KNOWLEDGE_DISCOVER)
        svc = self._get_skills_service()
        return svc.acquire_knowledge(query, limit=limit, actor_id=actor_id)

    def list_capability_gaps(self, status: str | None = None, limit: int = 20, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.TASK_READ)
        svc = self._get_skills_service()
        items = svc.acquisition_repo.list_gaps(status=status, limit=limit)
        return {"status": "succeeded", "capability_gaps": [{"gap_id": g.gap_id, "task_id": g.task_id, "role": g.role, "missing": list(g.missing_capabilities), "description": g.description, "status": g.status} for g in items]}

    def list_acquisition_history(self, limit: int = 25, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.RUNTIME_READ)
        svc = self._get_skills_service()
        events = svc.acquisition_repo.list_events(limit=limit)
        return {"status": "succeeded", "acquisition_events": [{"event_id": e.event_id, "task_id": e.task_id, "agent_id": e.agent_id, "resource_type": e.resource_type, "resource_id": e.resource_id, "action": e.action, "result": e.result, "reason": e.reason, "timestamp": e.timestamp.isoformat(), "metadata": dict(e.metadata)} for e in events]}

    def pause_objective(self, product_id: str, workspace_id: str = "default", actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_TRIGGER)
        if not getattr(self, "execution_manager", None):
            raise RuntimeError("AutonomousExecutionManager is not initialized on this control plane")
        state = self.execution_manager.pause_objective(product_id, workspace_id, reason=f"Paused by {actor_id}")
        return state.to_dict()

    def resume_objective(self, product_id: str, workspace_id: str = "default", actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_TRIGGER)
        if not getattr(self, "execution_manager", None):
            raise RuntimeError("AutonomousExecutionManager is not initialized on this control plane")
        state = self.execution_manager.resume_objective(product_id, workspace_id)
        return state.to_dict()

    def get_execution_state(self, product_id: str, workspace_id: str = "default", actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> dict[str, Any] | None:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_READ)
        if not getattr(self, "execution_manager", None):
            return None
        state = self.execution_manager.get_state(product_id, workspace_id)
        return state.to_dict() if state else None

    def list_product_measurements(self, product_id: str, workspace_id: str = "default", limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_READ)
        if not getattr(self, "execution_manager", None):
            return []
        meas = self.execution_manager.execution_repo.list_measurements(product_id, workspace_id, limit=limit)
        return [m.to_dict() for m in meas]

    def list_improvement_findings(self, product_id: str, workspace_id: str = "default", limit: int = 10, actor_id: str = "cli-admin", actor_role: str | AgentRole = AgentRole.ADMIN) -> list[dict[str, Any]]:
        self._authorize(actor_id, actor_role, Capability.OPERATOR_READ)
        if not getattr(self, "execution_manager", None):
            return []
        findings = self.execution_manager.execution_repo.list_findings(product_id, workspace_id, limit=limit)
        return [f.to_dict() for f in findings]
