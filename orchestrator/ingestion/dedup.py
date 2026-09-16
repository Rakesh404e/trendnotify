"""Deduplication engine computing canonical item keys and checking novelty."""

from __future__ import annotations

import hashlib
from typing import Protocol
from .models import TrendItem


class DeduplicationStore(Protocol):
    def is_item_seen(self, item_id: str) -> bool: ...


class Deduplicator:
    """Verifies whether incoming TrendItems have already been ingested."""

    def __init__(self, store: DeduplicationStore) -> None:
        self.store = store

    @staticmethod
    def canonical_id(item: TrendItem) -> str:
        if item.id:
            return item.id
        canon = f"{item.source.strip().lower()}:{item.url.strip().lower()}"
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]

    def is_duplicate(self, item: TrendItem) -> bool:
        cid = self.canonical_id(item)
        return self.store.is_item_seen(cid)
