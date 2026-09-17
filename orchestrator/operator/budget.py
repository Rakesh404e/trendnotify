"""Safety budget guardrails, concurrency bounds, and duplicate detection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from orchestrator.operator.models import Opportunity


@dataclass(frozen=True, slots=True)
class OperatorBudget:
    """Operational safety budget constraints for autonomous product operation."""

    max_tasks_per_cycle: int = 3
    max_concurrent_tasks: int = 5
    research_cooldown_seconds: float = 3600.0
    failure_cooldown_seconds: float = 1800.0
    max_remediation_rounds: int = 3
    min_qualification_score: float = 0.40
    max_autonomous_improvement_cycles: int = 2
    max_fixes_per_deployment: int = 2
    max_browser_actions_per_test: int = 25
    max_browser_test_duration: float = 30.0


class DuplicateDetector:
    """Prevents duplicate opportunities and tasks within a deduplication window."""

    def __init__(self, window_seconds: float = 86400.0) -> None:
        self.window = timedelta(seconds=window_seconds)
        self._seen_signatures: dict[str, datetime] = {}

    def _signature(self, opp: Opportunity) -> str:
        clean_title = "".join(c for c in opp.title.lower() if c.isalnum())[:40]
        return f"{opp.product_id}:{opp.type.value}:{clean_title}"

    def is_duplicate(self, opp: Opportunity, now: datetime | None = None) -> bool:
        current_time = now or datetime.now(UTC)
        sig = self._signature(opp)
        if sig in self._seen_signatures:
            last_seen = self._seen_signatures[sig]
            if current_time - last_seen < self.window:
                return True
        return False

    def record(self, opp: Opportunity, now: datetime | None = None) -> None:
        sig = self._signature(opp)
        self._seen_signatures[sig] = now or datetime.now(UTC)
