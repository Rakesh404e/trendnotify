"""Domain models for Phase 16: CTO / Main Executor Interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.execution.models import AutonomousMode, ExecutionBudget, ExecutionState
from orchestrator.products.objective import ProductObjective


class CTOOperatingMode(str, Enum):
    """Supported operating modes for CTO-driven execution."""
    MANUAL = "manual"
    SUPERVISED = "supervised"
    AUTONOMOUS = "autonomous"


@dataclass(frozen=True, slots=True)
class ClarificationRequest:
    """Represents a targeted inquiry when critical objective information is missing."""

    missing_field: str
    question: str
    suggestions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "missing_field": self.missing_field,
            "missing_fields": [self.missing_field],
            "question": self.question,
            "suggestions": list(self.suggestions),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ClarificationRequest:
        return cls(
            missing_field=str(data.get("missing_field", "")),
            question=str(data.get("question", "")),
            suggestions=tuple(str(s) for s in data.get("suggestions", ())),
        )


@dataclass(frozen=True, slots=True)
class ApprovalRequestView:
    """Presents a transparent decision point requiring explicit human sign-off."""

    action: str
    product_id: str
    workspace_id: str
    reason: str
    risk_level: str
    approval_id: str = field(default_factory=lambda: f"appr-{uuid4().hex[:8]}")
    evidence: Mapping[str, Any] = field(default_factory=dict)
    available_actions: tuple[str, ...] = ("approve", "reject", "inspect")

    def __post_init__(self) -> None:
        object.__setattr__(self, "evidence", MappingProxyType(dict(self.evidence)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "action": self.action,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "reason": self.reason,
            "risk_level": self.risk_level,
            "evidence": dict(self.evidence),
            "available_actions": list(self.available_actions),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ApprovalRequestView:
        return cls(
            action=str(data.get("action", "")),
            product_id=str(data.get("product_id", "")),
            workspace_id=str(data.get("workspace_id", "default")),
            reason=str(data.get("reason", "")),
            risk_level=str(data.get("risk_level", "high")),
            approval_id=str(data.get("approval_id", f"appr-{uuid4().hex[:8]}")),
            evidence=data.get("evidence", {}),
            available_actions=tuple(data.get("available_actions", ("approve", "reject", "inspect"))),
        )


@dataclass(frozen=True, slots=True)
class CTORequest:
    """Executive representation of human intent translated into bounded product parameters."""

    user_request: str
    request_id: str = field(default_factory=lambda: f"ctor-{uuid4().hex[:8]}")
    product_id: str = "product-default"
    product_name: str = "Default Product"
    mission: str = ""
    workspace_id: str = "default"
    objective: str = ""
    success_criteria: tuple[str, ...] = ()
    allowed_areas: tuple[str, ...] = ()
    excluded_areas: tuple[str, ...] = (
        "iam_changes",
        "credential_exfiltration",
        "unrestricted_shell",
        "unapproved_production_deploy",
        "destructive_filesystem_commands",
        "financial_transactions",
        "crypto_trading",
        "arbitrary_code_execution",
    )
    constraints: tuple[str, ...] = ()
    risk_limits: Mapping[str, Any] = field(default_factory=dict)
    resource_budgets: Any = field(default_factory=dict)
    deployment_policy: str = "staging"
    operating_mode: CTOOperatingMode | AutonomousMode = CTOOperatingMode.SUPERVISED
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    decomposition_plan: Any | None = None

    def __post_init__(self) -> None:
        if not self.mission:
            object.__setattr__(self, "mission", self.objective or self.user_request)
        if not self.objective:
            object.__setattr__(self, "objective", self.mission)
        object.__setattr__(self, "risk_limits", MappingProxyType(dict(self.risk_limits)))
        if isinstance(self.resource_budgets, ExecutionBudget):
            pass
        elif isinstance(self.resource_budgets, dict):
            object.__setattr__(self, "resource_budgets", MappingProxyType(dict(self.resource_budgets)))

    def to_product_objective(self) -> ProductObjective:
        """Converts CTO request into structured ProductObjective for autonomous execution."""
        budgets_dict = self.resource_budgets.to_dict() if hasattr(self.resource_budgets, "to_dict") else dict(self.resource_budgets)
        limits_dict = dict(self.risk_limits)
        mode_str = self.operating_mode.value if hasattr(self.operating_mode, "value") else str(self.operating_mode)
        limits_dict["operating_mode"] = mode_str

        return ProductObjective(
            product_id=self.product_id,
            workspace_id=self.workspace_id,
            mission=self.mission or self.user_request,
            success_criteria=self.success_criteria,
            allowed_improvement_areas=self.allowed_areas,
            excluded_areas=self.excluded_areas,
            operating_constraints=self.constraints,
            risk_limits=limits_dict,
            resource_budgets=budgets_dict if budgets_dict else self.resource_budgets,
            deployment_policy=self.deployment_policy,
            desired_operating_state="active",
        )

    def to_dict(self) -> dict[str, Any]:
        mode_val = self.operating_mode.value if hasattr(self.operating_mode, "value") else str(self.operating_mode)
        budgets_val = self.resource_budgets.to_dict() if hasattr(self.resource_budgets, "to_dict") else dict(self.resource_budgets)
        return {
            "request_id": self.request_id,
            "user_request": self.user_request,
            "product_id": self.product_id,
            "product_name": self.product_name,
            "workspace_id": self.workspace_id,
            "mission": self.mission,
            "objective": self.objective,
            "success_criteria": list(self.success_criteria),
            "allowed_areas": list(self.allowed_areas),
            "excluded_areas": list(self.excluded_areas),
            "constraints": list(self.constraints),
            "risk_limits": dict(self.risk_limits),
            "resource_budgets": budgets_val,
            "deployment_policy": self.deployment_policy,
            "operating_mode": mode_val,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CTORequest:
        created_raw = data.get("created_at")
        created_at = datetime.fromisoformat(created_raw) if created_raw else datetime.now(UTC)
        raw_mode = data.get("operating_mode", "supervised")
        mode = CTOOperatingMode(raw_mode) if raw_mode in CTOOperatingMode._value2member_map_ else CTOOperatingMode.SUPERVISED
        return cls(
            request_id=str(data.get("request_id", f"ctor-{uuid4().hex[:8]}")),
            user_request=str(data.get("user_request", "")),
            product_id=str(data.get("product_id", "product-default")),
            product_name=str(data.get("product_name", "Default Product")),
            workspace_id=str(data.get("workspace_id", "default")),
            mission=str(data.get("mission", "")),
            objective=str(data.get("objective", "")),
            success_criteria=tuple(data.get("success_criteria") or ()),
            allowed_areas=tuple(data.get("allowed_areas") or ()),
            excluded_areas=tuple(data.get("excluded_areas") or ()),
            constraints=tuple(data.get("constraints") or ()),
            risk_limits=data.get("risk_limits") or {},
            resource_budgets=data.get("resource_budgets") or {},
            deployment_policy=str(data.get("deployment_policy", "staging")),
            operating_mode=mode,
            created_at=created_at,
        )


@dataclass(frozen=True, slots=True)
class CTOResponse:
    """Standardized response provided back to the human operator by the CTO."""

    request_id: str
    status: str
    product_id: str
    workspace_id: str = "default"
    objective_id: str | None = None
    objective: ProductObjective | None = None
    execution_state: ExecutionState | None = None
    state: dict[str, Any] | None = None
    message: str = ""
    approval_request: ApprovalRequestView | None = None
    clarification_needed: tuple[ClarificationRequest, ...] = ()
    decisions: tuple[Mapping[str, Any], ...] = ()
    decision_transparency: tuple[Mapping[str, Any], ...] = ()
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "status": self.status,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "objective_id": self.objective_id,
            "message": self.message,
            "execution_phase": self.execution_state.phase.value if self.execution_state else None,
            "operating_mode": self.execution_state.mode.value if self.execution_state else None,
            "state": self.state if self.state is not None else (self.execution_state.to_dict() if self.execution_state else None),
            "approval_request": self.approval_request.to_dict() if self.approval_request else None,
            "clarification_needed": [c.to_dict() for c in self.clarification_needed],
            "decisions": [dict(d) for d in self.decisions],
            "decision_transparency": [dict(d) for d in (self.decision_transparency or self.decisions)],
            "warnings": list(self.warnings),
        }
