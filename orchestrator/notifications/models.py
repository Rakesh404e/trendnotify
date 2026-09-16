"""Notification channel and dispatch data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.security.redaction import redact_value


class NotificationChannel(StrEnum):
    WEBHOOK = "webhook"
    DISCORD = "discord"
    TELEGRAM = "telegram"


@dataclass(frozen=True, slots=True)
class NotificationRequest:
    """Request to send an alert to an external channel."""

    request_id: str
    channel: NotificationChannel
    destination: str
    title: str
    message: str
    topic: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    dedup_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(redact_value(self.metadata or {}))))


@dataclass(frozen=True, slots=True)
class NotificationResult:
    """Result of a notification delivery attempt."""

    notification_id: str
    channel: NotificationChannel
    destination: str
    status: str  # "sent", "failed", "deduplicated", "rate_limited"
    error: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "notification_id": self.notification_id,
            "channel": self.channel.value,
            "destination": self.destination,
            "status": self.status,
            "error": self.error,
            "timestamp": self.timestamp.isoformat(),
        }
