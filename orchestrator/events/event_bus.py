"""Publish/subscribe event bus abstraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Callable, Mapping, Protocol


@dataclass(frozen=True, slots=True)
class Event:
    topic: str
    payload: Mapping[str, object]
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))


EventHandler = Callable[[Event], None]


class EventBus(Protocol):
    def publish(self, event: Event) -> None: ...
    def subscribe(self, topic: str, handler: EventHandler) -> None: ...


class InMemoryEventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = {}
        self.events: list[Event] = []

    def publish(self, event: Event) -> None:
        self.events.append(event)
        for handler in self._handlers.get(event.topic, ()):
            handler(event)

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        self._handlers.setdefault(topic, []).append(handler)
