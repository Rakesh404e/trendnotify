"""Audit logging that retains security metadata without secret values."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Mapping, Protocol

from .redaction import redact_value


@dataclass(frozen=True, slots=True)
class AuditEvent:
    timestamp: datetime
    actor_id: str
    action: str
    result: str
    capability: str | None = None
    request_id: str | None = None
    task_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)


class AuditLogger(Protocol):
    def record(
        self,
        *,
        actor_id: str,
        action: str,
        result: str,
        capability: str | None = None,
        request_id: str | None = None,
        task_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AuditEvent: ...


class InMemoryAuditLogger:
    """In-memory implementation with a persistence-ready interface."""

    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    @property
    def events(self) -> tuple[AuditEvent, ...]:
        return tuple(self._events)

    def record(
        self,
        *,
        actor_id: str,
        action: str,
        result: str,
        capability: str | None = None,
        request_id: str | None = None,
        task_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AuditEvent:
        safe_metadata = MappingProxyType(dict(redact_value(metadata or {})))
        event = AuditEvent(
            timestamp=datetime.now(UTC),
            actor_id=actor_id,
            action=action,
            result=result,
            capability=capability,
            request_id=request_id,
            task_id=task_id,
            metadata=safe_metadata,
        )
        self._events.append(event)
        return event
