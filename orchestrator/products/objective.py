"""Product objective model defining mission, criteria, operational boundaries, and policies."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class ProductObjective:
    """Explicit autonomous operating objective for a platform product."""

    mission: str
    success_criteria: tuple[str, ...] = ()
    allowed_improvement_areas: tuple[str, ...] = ()
    excluded_areas: tuple[str, ...] = ()
    operating_constraints: tuple[str, ...] = ()
    product_id: str | None = None
    workspace_id: str | None = None
    risk_limits: Mapping[str, Any] = field(default_factory=dict)
    resource_budgets: Mapping[str, Any] = field(default_factory=dict)
    deployment_policy: str = "gated"
    research_policy: str = "bounded"
    acquisition_policy: str = "policy_governed"
    desired_operating_state: str = "active"

    def __post_init__(self) -> None:
        object.__setattr__(self, "risk_limits", MappingProxyType(dict(self.risk_limits)))
        object.__setattr__(self, "resource_budgets", MappingProxyType(dict(self.resource_budgets)))

    @property
    def title(self) -> str:
        """Alias returning product_id or truncated mission."""
        return self.product_id or self.mission[:30]

    @property
    def constraints(self) -> tuple[str, ...]:
        """Convenience alias for operating_constraints."""
        return self.operating_constraints

    @property
    def budget(self) -> Any:
        """Convenience property exposing execution budget."""
        from orchestrator.execution.models import ExecutionBudget
        if isinstance(self.resource_budgets, ExecutionBudget):
            return self.resource_budgets
        return ExecutionBudget(
            max_tasks_per_cycle=int(self.resource_budgets.get("max_tasks_per_cycle", 3)),
            max_concurrent_tasks=int(self.resource_budgets.get("max_concurrent_tasks", 3)),
        )

    @property
    def operating_mode(self) -> Any:
        """Convenience property exposing operating mode."""
        from orchestrator.execution.models import AutonomousMode
        mode_val = self.risk_limits.get("operating_mode", "supervised")
        if isinstance(mode_val, AutonomousMode):
            return mode_val
        return AutonomousMode(str(mode_val))

    def is_area_allowed(self, area: str) -> bool:
        norm = area.strip().lower()
        for exc in self.excluded_areas:
            if exc.lower() in norm or norm in exc.lower():
                return False
        if not self.allowed_improvement_areas:
            return True
        for allowed in self.allowed_improvement_areas:
            if allowed.lower() in norm or norm in allowed.lower():
                return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "mission": self.mission,
            "success_criteria": list(self.success_criteria),
            "allowed_improvement_areas": list(self.allowed_improvement_areas),
            "excluded_areas": list(self.excluded_areas),
            "operating_constraints": list(self.operating_constraints),
            "risk_limits": dict(self.risk_limits),
            "resource_budgets": dict(self.resource_budgets),
            "deployment_policy": self.deployment_policy,
            "research_policy": self.research_policy,
            "acquisition_policy": self.acquisition_policy,
            "desired_operating_state": self.desired_operating_state,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProductObjective:
        return cls(
            mission=str(data.get("mission", "")),
            success_criteria=tuple(data.get("success_criteria") or ()),
            allowed_improvement_areas=tuple(data.get("allowed_improvement_areas") or ()),
            excluded_areas=tuple(data.get("excluded_areas") or ()),
            operating_constraints=tuple(data.get("operating_constraints") or ()),
            product_id=data.get("product_id"),
            workspace_id=data.get("workspace_id"),
            risk_limits=data.get("risk_limits") or {},
            resource_budgets=data.get("resource_budgets") or {},
            deployment_policy=str(data.get("deployment_policy", "gated")),
            research_policy=str(data.get("research_policy", "bounded")),
            acquisition_policy=str(data.get("acquisition_policy", "policy_governed")),
            desired_operating_state=str(data.get("desired_operating_state", "active")),
        )
