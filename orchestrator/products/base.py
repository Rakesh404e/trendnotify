"""Product model and registry for the TrendNotify autonomous AI platform."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.products.objective import ProductObjective
from orchestrator.security.capabilities import Capability


class ProductStatus(str, Enum):
    """Lifecycle status of a platform product."""

    ACTIVE = "active"
    PAUSED = "paused"
    DISABLED = "disabled"
    ARCHIVED = "archived"


@dataclass(frozen=True, slots=True)
class ProductDescriptor:
    """Static metadata, boundaries, and default objective for a product."""

    product_id: str
    name: str
    description: str
    version: str = "1.0.0"
    allowed_capabilities: frozenset[Capability] = field(default_factory=frozenset)
    default_config: Mapping[str, Any] = field(default_factory=dict)
    objective: ProductObjective | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "allowed_capabilities": [c.value if hasattr(c, "value") else str(c) for c in self.allowed_capabilities],
            "default_config": dict(self.default_config),
            "objective": self.objective.to_dict() if self.objective else None,
        }


@dataclass(frozen=True, slots=True)
class Product:
    """Instantiated platform product with runtime status, configuration, and objective."""

    product_id: str
    name: str
    description: str
    version: str = "1.0.0"
    status: ProductStatus = ProductStatus.ACTIVE
    capabilities: frozenset[Capability] = field(default_factory=frozenset)
    configuration: Mapping[str, Any] = field(default_factory=dict)
    workspaces: tuple[str, ...] = ()
    objective: ProductObjective | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "configuration", MappingProxyType(dict(self.configuration)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "status": self.status.value,
            "capabilities": [c.value if hasattr(c, "value") else str(c) for c in self.capabilities],
            "configuration": dict(self.configuration),
            "workspaces": list(self.workspaces),
            "objective": self.objective.to_dict() if self.objective else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Product:
        raw_caps = data.get("capabilities") or []
        caps = frozenset(
            Capability(c) if isinstance(c, str) and c in Capability._value2member_map_ else c for c in raw_caps
        )
        created_raw = data.get("created_at")
        updated_raw = data.get("updated_at")
        created_at = datetime.fromisoformat(created_raw) if created_raw else datetime.now(UTC)
        updated_at = datetime.fromisoformat(updated_raw) if updated_raw else datetime.now(UTC)
        raw_obj = data.get("objective")
        obj = ProductObjective.from_dict(raw_obj) if raw_obj else None
        return cls(
            product_id=str(data["product_id"]),
            name=str(data.get("name", "")),
            description=str(data.get("description", "")),
            version=str(data.get("version", "1.0.0")),
            status=ProductStatus(data.get("status", ProductStatus.ACTIVE.value)),
            capabilities=caps,
            configuration=data.get("configuration") or {},
            workspaces=tuple(data.get("workspaces") or ()),
            objective=obj,
            created_at=created_at,
            updated_at=updated_at,
        )


class ProductRegistry:
    """Catalog of registered platform products."""

    def __init__(self) -> None:
        self._descriptors: dict[str, ProductDescriptor] = {}

    def register(self, descriptor: ProductDescriptor) -> None:
        self._descriptors[descriptor.product_id] = descriptor

    def get_descriptor(self, product_id: str) -> ProductDescriptor | None:
        return self._descriptors.get(product_id)

    def list_descriptors(self) -> tuple[ProductDescriptor, ...]:
        return tuple(self._descriptors.values())

    def is_registered(self, product_id: str) -> bool:
        return product_id in self._descriptors
