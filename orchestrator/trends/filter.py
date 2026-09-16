"""Deterministic and explainable topic filtering and relevance thresholding."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Sequence

from orchestrator.ingestion.models import TrendItem
from orchestrator.trends.detector import TrendSignal

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TopicFilterCriteria:
    """Configurable topic filter thresholds and keyword boundaries."""

    allowed_keywords: tuple[str, ...] = ()
    blocked_keywords: tuple[str, ...] = ()
    min_score: float = 1.5
    min_source_diversity: int = 1
    notification_threshold: float = 2.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_keywords": list(self.allowed_keywords),
            "blocked_keywords": list(self.blocked_keywords),
            "min_score": self.min_score,
            "min_source_diversity": self.min_source_diversity,
            "notification_threshold": self.notification_threshold,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicFilterCriteria:
        return cls(
            allowed_keywords=tuple(str(k).strip().lower() for k in data.get("allowed_keywords", []) if str(k).strip()),
            blocked_keywords=tuple(str(k).strip().lower() for k in data.get("blocked_keywords", []) if str(k).strip()),
            min_score=float(data.get("min_score", 1.5)),
            min_source_diversity=int(data.get("min_source_diversity", 1)),
            notification_threshold=float(data.get("notification_threshold", 2.0)),
        )


@dataclass(frozen=True, slots=True)
class TopicFilterDecision:
    """Outcome and explainable rationale for a topic filter evaluation."""

    accepted: bool
    reason: str
    should_notify: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class DeterministicTopicFilter:
    """Deterministic topic filtering engine with transparent keyword and score checks."""

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        return set(re.findall(r"\b[a-zA-Z0-9_\-\.]{2,30}\b", text.lower()))

    def evaluate(
        self,
        signal: TrendSignal,
        items: Sequence[TrendItem] = (),
        criteria: TopicFilterCriteria | None = None,
    ) -> TopicFilterDecision:
        crit = criteria or TopicFilterCriteria()
        topic_tokens = self._tokenize(signal.topic)

        # Include text from matching items
        combined_text = f"{signal.topic} " + " ".join(f"{it.title} {it.content or ''}" for it in items)
        all_tokens = self._tokenize(combined_text)

        # 1. Blocklist Check: If any blocked keyword matches, dismiss immediately
        for blocked in crit.blocked_keywords:
            b = blocked.lower()
            if b in topic_tokens or b in all_tokens or b in signal.topic.lower():
                return TopicFilterDecision(
                    accepted=False,
                    reason=f"blocked_by_keyword: {blocked}",
                    should_notify=False,
                    metadata={"blocked_keyword": blocked, "filter": crit.to_dict()},
                )

        # 2. Allowlist Check: If allowlist configured, must match at least one allowed keyword
        if crit.allowed_keywords:
            matched_allowed = [
                kw for kw in crit.allowed_keywords
                if kw.lower() in topic_tokens or kw.lower() in all_tokens or kw.lower() in signal.topic.lower()
            ]
            if not matched_allowed:
                return TopicFilterDecision(
                    accepted=False,
                    reason="not_in_allowlist",
                    should_notify=False,
                    metadata={"allowed_keywords": list(crit.allowed_keywords)},
                )

        # 3. Source Diversity Check: Must meet minimum source diversity
        if len(signal.sources) < crit.min_source_diversity:
            return TopicFilterDecision(
                accepted=False,
                reason=f"insufficient_source_diversity: {len(signal.sources)} < {crit.min_source_diversity}",
                should_notify=False,
                metadata={"sources": list(signal.sources), "min_required": crit.min_source_diversity},
            )

        # 4. Score Threshold Check: Must meet minimum score
        if signal.score < crit.min_score:
            return TopicFilterDecision(
                accepted=False,
                reason=f"below_min_score: {signal.score:.2f} < {crit.min_score:.2f}",
                should_notify=False,
                metadata={"score": signal.score, "min_score": crit.min_score},
            )

        # 5. Notification Threshold: Accepted as confirmed trend, but separate notification gate
        should_notify = signal.score >= crit.notification_threshold
        reason = "accepted_for_notification" if should_notify else "accepted_for_research_only"

        return TopicFilterDecision(
            accepted=True,
            reason=reason,
            should_notify=should_notify,
            metadata={
                "score": signal.score,
                "notification_threshold": crit.notification_threshold,
                "sources_count": len(signal.sources),
            },
        )
