"""Workspace scoping for multi-project isolation on the TrendNotify platform."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class Workspace:
    """Logical boundary isolating tasks, memory, and data for a product instance."""

    workspace_id: str
    name: str
    product_id: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "name": self.name,
            "product_id": self.product_id,
            "metadata": dict(self.metadata),
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Workspace:
        raw_dt = data.get("created_at")
        dt = datetime.fromisoformat(raw_dt) if raw_dt else datetime.now(UTC)
        return cls(
            workspace_id=str(data["workspace_id"]),
            name=str(data.get("name", "")),
            product_id=str(data.get("product_id", "")),
            metadata=data.get("metadata") or {},
            created_at=dt,
        )


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Execution context carrying workspace and product bindings."""

    workspace_id: str
    product_id: str

    def matches(self, target_workspace_id: str | None, target_product_id: str | None) -> bool:
        if target_workspace_id and target_workspace_id != self.workspace_id:
            return False
        if target_product_id and target_product_id != self.product_id:
            return False
        return True
