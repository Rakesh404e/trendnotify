"""Data models for Autonomous Product Operator: opportunities, observations, cycle results."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping
from uuid import uuid4


class OpportunityType(StrEnum):
    BUG = "bug"
    SECURITY_ISSUE = "security_issue"
    PERFORMANCE = "performance"
    UX_IMPROVEMENT = "ux_improvement"
    FEATURE = "feature"
    TECHNICAL_DEBT = "technical_debt"
    RESEARCH = "research"
    GROWTH_OPPORTUNITY = "growth_opportunity"
    MAINTENANCE = "maintenance"


class OpportunityStatus(StrEnum):
    DETECTED = "detected"
    QUALIFIED = "qualified"
    REJECTED = "rejected"
    CONVERTED_TO_TASK = "converted_to_task"
    DISMISSED = "dismissed"


@dataclass(frozen=True, slots=True)
class Opportunity:
    """Discovered candidate work item for autonomous product improvement."""

    opportunity_id: str
    product_id: str
    workspace_id: str
    type: OpportunityType
    title: str
    description: str
    evidence: tuple[str, ...] = ()
    source: str = "observation"
    confidence: float = 0.5  # 0.0 to 1.0
    impact: float = 0.5      # 0.0 to 1.0
    urgency: float = 0.5     # 0.0 to 1.0
    effort_estimate: str = "medium"  # "low", "medium", "high"
    risk: float = 0.2        # 0.0 to 1.0
    status: OpportunityStatus = OpportunityStatus.DETECTED
    priority_score: float = 0.0
    rejection_reason: str | None = None
    converted_task_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    @classmethod
    def create(
        cls,
        product_id: str,
        workspace_id: str,
        type: OpportunityType,
        title: str,
        description: str,
        evidence: tuple[str, ...] = (),
        source: str = "observation",
        confidence: float = 0.5,
        impact: float = 0.5,
        urgency: float = 0.5,
        effort_estimate: str = "medium",
        risk: float = 0.2,
        metadata: Mapping[str, Any] | None = None,
        opportunity_id: str | None = None,
    ) -> Opportunity:
        return cls(
            opportunity_id=opportunity_id or f"opp-{uuid4().hex[:8]}",
            product_id=product_id,
            workspace_id=workspace_id,
            type=type,
            title=title,
            description=description,
            evidence=evidence,
            source=source,
            confidence=max(0.0, min(1.0, confidence)),
            impact=max(0.0, min(1.0, impact)),
            urgency=max(0.0, min(1.0, urgency)),
            effort_estimate=effort_estimate,
            risk=max(0.0, min(1.0, risk)),
            metadata=metadata or {},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "type": self.type.value,
            "title": self.title,
            "description": self.description,
            "evidence": list(self.evidence),
            "source": self.source,
            "confidence": self.confidence,
            "impact": self.impact,
            "urgency": self.urgency,
            "effort_estimate": self.effort_estimate,
            "risk": self.risk,
            "status": self.status.value,
            "priority_score": self.priority_score,
            "rejection_reason": self.rejection_reason,
            "converted_task_id": self.converted_task_id,
            "metadata": dict(self.metadata),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Opportunity:
        return cls(
            opportunity_id=str(data["opportunity_id"]),
            product_id=str(data["product_id"]),
            workspace_id=str(data.get("workspace_id", "default")),
            type=OpportunityType(data.get("type", OpportunityType.MAINTENANCE.value)),
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            evidence=tuple(data.get("evidence") or ()),
            source=str(data.get("source", "observation")),
            confidence=float(data.get("confidence", 0.5)),
            impact=float(data.get("impact", 0.5)),
            urgency=float(data.get("urgency", 0.5)),
            effort_estimate=str(data.get("effort_estimate", "medium")),
            risk=float(data.get("risk", 0.2)),
            status=OpportunityStatus(data.get("status", OpportunityStatus.DETECTED.value)),
            priority_score=float(data.get("priority_score", 0.0)),
            rejection_reason=data.get("rejection_reason"),
            converted_task_id=data.get("converted_task_id"),
            metadata=data.get("metadata") or {},
            created_at=datetime.fromisoformat(data["created_at"]) if "created_at" in data else datetime.now(UTC),
            updated_at=datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class ProductObservation:
    """Snapshot of a product's current operational and developmental state."""

    product_id: str
    workspace_id: str
    health_status: str = "healthy"  # healthy, degraded, failing
    recent_errors: tuple[str, ...] = ()
    test_status: str = "passing"    # passing, failing, unknown
    deployment_status: str = "deployed"  # deployed, rollback, pending, unknown
    backlog_depth: int = 0
    recent_changes: tuple[str, ...] = ()
    metrics: Mapping[str, Any] = field(default_factory=dict)
    signals: tuple[str, ...] = ()
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "health_status": self.health_status,
            "recent_errors": list(self.recent_errors),
            "test_status": self.test_status,
            "deployment_status": self.deployment_status,
            "backlog_depth": self.backlog_depth,
            "recent_changes": list(self.recent_changes),
            "metrics": dict(self.metrics),
            "signals": list(self.signals),
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class OperatorCycleResult:
    """Result of an autonomous product operator execution cycle."""

    cycle_id: str
    product_id: str
    workspace_id: str
    status: str  # "succeeded", "paused", "cooldown", "budget_exceeded", "failed"
    observation: ProductObservation | None = None
    opportunities_detected: int = 0
    opportunities_qualified: int = 0
    tasks_generated: tuple[str, ...] = ()
    summary: str = ""
    error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "status": self.status,
            "observation": self.observation.to_dict() if self.observation else None,
            "opportunities_detected": self.opportunities_detected,
            "opportunities_qualified": self.opportunities_qualified,
            "tasks_generated": list(self.tasks_generated),
            "summary": self.summary,
            "error": self.error,
            "metadata": dict(self.metadata),
            "timestamp": self.timestamp.isoformat(),
        }
