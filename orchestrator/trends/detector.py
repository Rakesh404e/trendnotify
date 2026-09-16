"""Trend detection with explainable scoring, topic relevance boost, and lifecycle state."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
import re
from typing import Any, Mapping, Sequence
from uuid import uuid4

from orchestrator.ingestion.models import TrendItem
from orchestrator.persistence.interfaces import TrendSignalRepository
from orchestrator.security.audit import AuditLogger

UTC = timezone.utc

STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "is", "are", "was", "were", "be", "been", "this", "that", "it",
    "how", "what", "why", "who", "when", "where", "new", "about", "into", "over",
    "after", "can", "could", "will", "would", "should", "your", "their", "more",
    "some", "any", "which", "there", "then", "them", "these", "those", "than",
})


class TrendLifecycleState(StrEnum):
    """Lifecycle progression of a detected market signal."""

    DETECTED = "detected"
    RESEARCHING = "researching"
    CONFIRMED = "confirmed"
    NOTIFIED = "notified"
    DISMISSED = "dismissed"


@dataclass(frozen=True, slots=True)
class TrendSignal:
    """Detected market signal with explainable scoring breakdown and lifecycle state."""

    signal_id: str
    topic: str
    score: float
    sources: tuple[str, ...]
    item_ids: tuple[str, ...]
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: Mapping[str, Any] = field(default_factory=dict)
    lifecycle_state: str = TrendLifecycleState.DETECTED

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "topic": self.topic,
            "score": round(self.score, 3),
            "sources": list(self.sources),
            "item_ids": list(self.item_ids),
            "detected_at": self.detected_at.isoformat(),
            "metadata": dict(self.metadata),
            "lifecycle_state": self.lifecycle_state,
        }


class TrendDetector:
    """Detects recurring topics across sources with explainable scoring."""

    def __init__(
        self,
        *,
        signal_repo: TrendSignalRepository,
        audit_logger: AuditLogger,
        min_score: float = 1.5,
        priority_keywords: Sequence[str] | None = None,
    ) -> None:
        self.signal_repo = signal_repo
        self.audit_logger = audit_logger
        self.min_score = min_score
        self.priority_keywords = set(k.lower() for k in (priority_keywords or ()))

    @staticmethod
    def _extract_keywords(text: str) -> list[str]:
        words = re.findall(r"\b[a-zA-Z0-9_\-\.]{3,30}\b", text.lower())
        return [w for w in words if w not in STOPWORDS and not w.isdigit()]

    def detect_trends(
        self,
        items: Sequence[TrendItem],
        *,
        actor_id: str = "trend-detector",
        task_id: str | None = None,
    ) -> tuple[TrendSignal, ...]:
        if not items:
            return ()

        topic_items: dict[str, list[TrendItem]] = defaultdict(list)
        now = datetime.now(UTC)

        for item in items:
            text = f"{item.title} {item.content or ''}"
            keywords = set(self._extract_keywords(text))
            for kw in keywords:
                topic_items[kw].append(item)

        signals: list[TrendSignal] = []

        for topic, matched_items in topic_items.items():
            if len(matched_items) < 2 and len({i.source for i in matched_items}) < 2:
                continue

            unique_sources = tuple(sorted({i.source for i in matched_items}))
            source_multiplier = 1.0 + 0.5 * (len(unique_sources) - 1)

            recency_factors = []
            for it in matched_items:
                if it.timestamp:
                    age_hours = max(0.1, (now - it.timestamp).total_seconds() / 3600)
                    recency_factors.append(1.5 if age_hours <= 12 else (1.2 if age_hours <= 24 else 1.0))
                else:
                    recency_factors.append(1.0)

            avg_recency = sum(recency_factors) / len(recency_factors) if recency_factors else 1.0
            mention_count = len(matched_items)

            # Phase 11: Configured Topic Relevance Boost
            relevance_boost = 1.25 if (topic.lower() in self.priority_keywords or any(self.priority_keywords.intersection(self._extract_keywords(it.title)) for it in matched_items)) else 1.0

            # Phase 11: Repeated Emergence Boost (historical signals in signal_repo)
            recurrence_boost = 1.0
            try:
                historical = self.signal_repo.list_signals(limit=50)
                if any(h.topic.lower() == topic.lower() for h in historical):
                    recurrence_boost = 1.2
            except Exception:
                pass

            raw_score = mention_count * source_multiplier * avg_recency * relevance_boost * recurrence_boost
            score = round(raw_score, 3)

            score_breakdown = {
                "mention_count": mention_count,
                "sources_count": len(unique_sources),
                "source_multiplier": round(source_multiplier, 2),
                "recency_multiplier": round(avg_recency, 2),
                "relevance_boost": round(relevance_boost, 2),
                "recurrence_boost": round(recurrence_boost, 2),
                "final_score": score,
            }

            if score >= self.min_score:
                sig = TrendSignal(
                    signal_id=f"sig-{uuid4().hex[:8]}",
                    topic=topic,
                    score=score,
                    sources=unique_sources,
                    item_ids=tuple(it.id for it in matched_items),
                    detected_at=now,
                    metadata={"score_breakdown": score_breakdown},
                    lifecycle_state=TrendLifecycleState.DETECTED,
                )
                self.signal_repo.save_signal(sig)
                self.audit_logger.record(
                    actor_id=actor_id,
                    action="trend.detected",
                    result="detected",
                    task_id=task_id,
                    metadata={
                        "signal_id": sig.signal_id,
                        "topic": sig.topic,
                        "score": sig.score,
                        "sources": list(sig.sources),
                        "score_breakdown": score_breakdown,
                    },
                )
                signals.append(sig)

        signals.sort(key=lambda s: s.score, reverse=True)
        return tuple(signals)
