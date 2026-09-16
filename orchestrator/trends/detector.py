"""Deterministic, explainable trend aggregation and signal detection."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Mapping, Sequence
from uuid import uuid4

from orchestrator.ingestion.models import TrendItem
from orchestrator.persistence.interfaces import TrendSignalRepository
from orchestrator.security.audit import AuditLogger
from orchestrator.security.redaction import redact_value

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "he",
    "in", "is", "it", "its", "of", "on", "that", "the", "to", "was", "were",
    "will", "with", "this", "but", "they", "have", "had", "what", "when",
    "where", "who", "which", "why", "how", "all", "any", "both", "each",
    "few", "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "can", "just",
    "should", "now", "http", "https", "com", "www", "new", "via",
})


@dataclass(frozen=True, slots=True)
class TrendSignal:
    """A detected trend or emerging market signal."""

    signal_id: str
    topic: str
    score: float
    sources: tuple[str, ...]
    item_ids: tuple[str, ...]
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(redact_value(self.metadata or {}))))

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "topic": self.topic,
            "score": round(self.score, 3),
            "sources": list(self.sources),
            "item_ids": list(self.item_ids),
            "detected_at": self.detected_at.isoformat(),
            "metadata": dict(self.metadata),
        }


class TrendDetector:
    """Detects recurring topics across sources with explainable scoring."""

    def __init__(
        self,
        *,
        signal_repo: TrendSignalRepository,
        audit_logger: AuditLogger,
        min_score: float = 1.5,
    ) -> None:
        self.signal_repo = signal_repo
        self.audit_logger = audit_logger
        self.min_score = min_score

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
            score = mention_count * source_multiplier * avg_recency

            if score >= self.min_score:
                sig = TrendSignal(
                    signal_id=f"sig-{uuid4().hex[:8]}",
                    topic=topic,
                    score=score,
                    sources=unique_sources,
                    item_ids=tuple(it.id for it in matched_items),
                    detected_at=now,
                    metadata={"mention_count": mention_count, "sources_count": len(unique_sources)},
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
                    },
                )
                signals.append(sig)

        signals.sort(key=lambda s: s.score, reverse=True)
        return tuple(signals)
