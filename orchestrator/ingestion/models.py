"""Normalized data models for external information ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.security.redaction import redact_value


@dataclass(frozen=True, slots=True)
class TrendItem:
    """A normalized trend or news item from an external source."""

    id: str
    source: str
    title: str
    url: str
    author: str | None = None
    timestamp: datetime | None = None
    content: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(redact_value(self.metadata or {}))))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "author": self.author,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "content": self.content,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class IngestionRun:
    """Summary of an ingestion run execution."""

    run_id: str
    source: str
    items_fetched: int
    items_new: int
    status: str  # "succeeded", "failed", "partial"
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "source": self.source,
            "items_fetched": self.items_fetched,
            "items_new": self.items_new,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class IngestionConfig:
    """Configuration for an external source."""

    source_name: str
    enabled: bool = True
    endpoint: str = ""
    poll_interval_seconds: int = 300
    max_items: int = 25
    timeout_seconds: int = 10
    category: str = "general"
