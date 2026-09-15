"""Scoped memory models with short-term/long-term categorization and secret redaction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.security.redaction import redact_text, redact_value


class MemoryCategory(StrEnum):
    SHORT_TERM = "short_term"  # Active objectives, ongoing plans, current context, recent outputs
    LONG_TERM = "long_term"    # Strategic decisions, market findings, architectural knowledge, learned rules


class MemoryScope(StrEnum):
    GLOBAL = "global"    # System-wide facts and public insights
    PROJECT = "project"  # Scoped to the current project / repo
    AGENT = "agent"      # Private to a specific specialist agent
    TASK = "task"        # Context for a specific task lifecycle


@dataclass(frozen=True, slots=True)
class MemoryItem:
    memory_id: str
    category: MemoryCategory
    scope: MemoryScope
    key: str
    content: str
    scope_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)
    created_by: str = "system"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "content", redact_text(self.content))
        object.__setattr__(self, "metadata", MappingProxyType(dict(redact_value(self.metadata))))

    @classmethod
    def create(
        cls,
        *,
        category: MemoryCategory,
        scope: MemoryScope,
        key: str,
        content: str,
        scope_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
        created_by: str = "system",
        memory_id: str | None = None,
    ) -> "MemoryItem":
        if not key.strip():
            raise ValueError("memory key must not be empty")
        if not content.strip():
            raise ValueError("memory content must not be empty")
        return cls(
            memory_id=memory_id or str(uuid4()),
            category=category,
            scope=scope,
            key=key,
            content=content,
            scope_id=scope_id,
            metadata=metadata or {},
            created_by=created_by,
        )


def can_access_memory(agent: AgentDescriptor, item: MemoryItem) -> bool:
    """Evaluate whether an agent is authorized to read a scoped memory item."""
    if agent.role == AgentRole.ORCHESTRATOR:
        return True

    if item.scope in (MemoryScope.GLOBAL, MemoryScope.PROJECT):
        return True

    if item.scope == MemoryScope.AGENT:
        return item.scope_id == agent.agent_id

    if item.scope == MemoryScope.TASK:
        return True

    return False
