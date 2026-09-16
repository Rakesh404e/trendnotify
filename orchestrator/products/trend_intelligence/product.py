"""Trend Intelligence Product module implementation for the TrendNotify platform."""

from __future__ import annotations

from typing import Any, Mapping

from orchestrator.products.base import Product, ProductDescriptor, ProductStatus
from orchestrator.security.capabilities import Capability

TREND_INTELLIGENCE_DESCRIPTOR = ProductDescriptor(
    product_id="trend_intelligence",
    name="Trend Intelligence",
    description="Autonomous external source ingestion, deterministic topic filtering, trend detection, and alerts.",
    version="1.0.0",
    allowed_capabilities=frozenset({
        Capability.INGESTION_TRIGGER,
        Capability.TREND_READ,
        Capability.NOTIFICATION_READ,
        Capability.NOTIFICATION_SEND,
        Capability.TOPIC_FILTER_CONFIGURE,
        Capability.NOTIFICATION_RULE_CONFIGURE,
        Capability.RESEARCH_TRIGGER,
        Capability.SOURCE_CONFIGURE,
        Capability.SOURCE_PAUSE,
        Capability.SOURCE_RESUME,
    }),
    default_config={
        "min_score": 1.5,
        "notification_threshold": 2.0,
        "cooldown_seconds": 1800,
    },
)


class TrendIntelligenceProduct:
    """Encapsulates the Trend Intelligence product module."""

    descriptor = TREND_INTELLIGENCE_DESCRIPTOR

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or self.descriptor.default_config)
        self.status = ProductStatus.ACTIVE

    def to_product(self) -> Product:
        return Product(
            product_id=self.descriptor.product_id,
            name=self.descriptor.name,
            description=self.descriptor.description,
            version=self.descriptor.version,
            status=self.status,
            capabilities=self.descriptor.allowed_capabilities,
            configuration=self.config,
            workspaces=("default",),
        )
