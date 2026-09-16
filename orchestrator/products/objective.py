"""Product objective model defining mission, criteria, and operational boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ProductObjective:
    """Explicit autonomous operating objective for a platform product."""

    mission: str
    success_criteria: tuple[str, ...] = ()
    allowed_improvement_areas: tuple[str, ...] = ()
    excluded_areas: tuple[str, ...] = ()
    operating_constraints: tuple[str, ...] = ()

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
            "mission": self.mission,
            "success_criteria": list(self.success_criteria),
            "allowed_improvement_areas": list(self.allowed_improvement_areas),
            "excluded_areas": list(self.excluded_areas),
            "operating_constraints": list(self.operating_constraints),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProductObjective:
        return cls(
            mission=str(data.get("mission", "")),
            success_criteria=tuple(data.get("success_criteria") or ()),
            allowed_improvement_areas=tuple(data.get("allowed_improvement_areas") or ()),
            excluded_areas=tuple(data.get("excluded_areas") or ()),
            operating_constraints=tuple(data.get("operating_constraints") or ()),
        )
