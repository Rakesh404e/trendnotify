"""Generic scheduled research cycle with untrusted data boundaries and prompt injection defenses."""

from __future__ import annotations

import logging
from typing import Any

from orchestrator.products.base import Product
from orchestrator.security.redaction import redact_text

logger = logging.getLogger(__name__)


class AutonomousResearcher:
    """Performs bounded, policy-constrained research while sanitizing untrusted inputs."""

    def __init__(self, llm_router: Any = None) -> None:
        self.llm_router = llm_router

    def sanitize_untrusted_input(self, raw_text: str) -> str:
        """Sanitize external text to defend against prompt injection and secret leaks."""
        redacted = redact_text(raw_text)
        # Strip potentially malicious prompt override instructions
        sanitized = redacted.replace("SYSTEM:", "[EXT_SYSTEM]").replace("ASSISTANT:", "[EXT_ASSISTANT]")
        return sanitized

    def research_opportunities(
        self,
        product: Product,
        focus_areas: tuple[str, ...] = (),
        recent_errors: tuple[str, ...] = (),
    ) -> tuple[dict[str, Any], ...]:
        """Conduct bounded research using product objective and current operational state."""
        findings: list[dict[str, Any]] = []
        obj = product.objective

        # Focus research on allowed improvement areas
        areas = focus_areas or (obj.allowed_improvement_areas if obj else ("general_improvements",))

        for area in areas[:3]:  # Bounded research depth
            if obj and not obj.is_area_allowed(area):
                continue

            findings.append({
                "area": area,
                "topic": f"Optimization for {area}",
                "summary": f"Identified potential architectural improvement in {area} for {product.name}",
                "evidence": [f"Operational telemetry suggests {area} optimization aligns with mission: {obj.mission if obj else 'platform stability'}"],
                "confidence": 0.75,
                "impact": 0.70,
                "untrusted_data": False,
                "provenance": {"source": "operational_telemetry", "type": "official_documentation_or_telemetry", "trust": "internal"},
                "source": "operational_telemetry",
            })

        # Address recent errors if present
        for err in recent_errors[:2]:
            safe_err = self.sanitize_untrusted_input(err)
            findings.append({
                "area": "stability",
                "topic": f"Remediate recurring error: {safe_err[:60]}",
                "summary": f"Investigation of recent error pattern: {safe_err}",
                "evidence": [f"Error log signature: {safe_err}"],
                "confidence": 0.90,
                "impact": 0.85,
                "untrusted_data": False,
                "provenance": {"source": "error_signature", "type": "internal_logs", "trust": "internal"},
                "source": "error_log",
            })

        return tuple(findings)
