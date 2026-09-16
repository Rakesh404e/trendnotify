"""Trend Intelligence Product module implementation for the TrendNotify platform."""

from __future__ import annotations

from orchestrator.products.base import Product, ProductDescriptor, ProductStatus
from orchestrator.products.objective import ProductObjective
from orchestrator.security.capabilities import Capability

TREND_INTELLIGENCE_OBJECTIVE = ProductObjective(
    mission="Continuously monitor and filter external signals to deliver high-quality, actionable intelligence alerts without noise.",
    success_criteria=("Low false-positive rate", "Explainable signal scores", "Zero secret leakage"),
    allowed_improvement_areas=("ingestion_sources", "topic_filtering", "relevance_scoring", "notification_delivery", "noise_reduction", "general_improvements"),
    excluded_areas=("direct_database_mutation", "social_media_posting", "payment_processing"),
    operating_constraints=("cooldown_respected", "untrusted_content_sanitized", "rate_limits_enforced"),
)

TREND_INTELLIGENCE_DESCRIPTOR = ProductDescriptor(
    product_id="trend_intelligence",
    name="Trend Intelligence",
    description="Autonomous external source ingestion, deterministic topic filtering, trend detection, and alerts.",
    version="1.0.0",
    allowed_capabilities=frozenset({
        Capability.INGESTION_TRIGGER,
        Capability.TREND_READ,
        Capability.TOPIC_FILTER_CONFIGURE,
        Capability.NOTIFICATION_READ,
        Capability.NOTIFICATION_SEND,
        Capability.NOTIFICATION_RULE_CONFIGURE,
        Capability.SOURCE_CONFIGURE,
        Capability.SOURCE_PAUSE,
        Capability.SOURCE_RESUME,
        Capability.RESEARCH_TRIGGER,
    }),
    default_config={
        "min_score": 1.5,
        "notification_threshold": 2.0,
        "cooldown_seconds": 1800,
    },
    objective=TREND_INTELLIGENCE_OBJECTIVE,
)


class TrendIntelligenceProduct:
    """Trend Intelligence product module instance."""

    def __init__(self, descriptor: ProductDescriptor = TREND_INTELLIGENCE_DESCRIPTOR) -> None:
        self.descriptor = descriptor

    def to_product(self, status: ProductStatus = ProductStatus.ACTIVE) -> Product:
        return Product(
            product_id=self.descriptor.product_id,
            name=self.descriptor.name,
            description=self.descriptor.description,
            version=self.descriptor.version,
            status=status,
            capabilities=self.descriptor.allowed_capabilities,
            configuration=self.descriptor.default_config,
            workspaces=("default",),
            objective=self.descriptor.objective,
        )
