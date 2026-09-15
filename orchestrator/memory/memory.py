"""Namespaced memory abstraction; production storage is pluggable."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Mapping, Protocol


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    namespace: str
    key: str
    value: Mapping[str, object]
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class MemoryStore(Protocol):
    def put(self, record: MemoryRecord) -> None: ...
    def get(self, namespace: str, key: str) -> MemoryRecord | None: ...
    def list(self, namespace: str) -> tuple[MemoryRecord, ...]: ...


class InMemoryMemoryStore:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], MemoryRecord] = {}

    def put(self, record: MemoryRecord) -> None:
        self._records[(record.namespace, record.key)] = record

    def get(self, namespace: str, key: str) -> MemoryRecord | None:
        return self._records.get((namespace, key))

    def list(self, namespace: str) -> tuple[MemoryRecord, ...]:
        return tuple(item for item in self._records.values() if item.namespace == namespace)
