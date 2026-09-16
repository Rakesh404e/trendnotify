"""Ingestion pipeline coordinating source fetching, validation, deduplication, and persistence."""

from __future__ import annotations

import logging
from typing import Sequence
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.persistence.interfaces import IngestionRepository
from orchestrator.security.audit import AuditLogger
from .dedup import Deduplicator
from .models import IngestionRun, TrendItem
from .sources import SourceAdapter

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """Executes authorized external source fetching, deduplication, and persistence."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        ingestion_repo: IngestionRepository,
        sources: Sequence[SourceAdapter],
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.ingestion_repo = ingestion_repo
        self.sources = list(sources)
        self.deduplicator = Deduplicator(ingestion_repo)

    def run_ingestion(
        self,
        *,
        actor_id: str,
        actor_role: str | AgentRole,
        limit_per_source: int = 25,
        task_id: str | None = None,
    ) -> tuple[TrendItem, ...]:
        role_enum = actor_role if isinstance(actor_role, AgentRole) else AgentRole(actor_role)
        new_items: list[TrendItem] = []

        for source in self.sources:
            agent_desc = AgentDescriptor(
                agent_id=actor_id,
                role=role_enum,
                capabilities=frozenset({source.capability}),
            )
            decision = self.policy_engine.evaluate(agent_desc, source.capability)
            if not decision.permitted:
                logger.warning("Actor %s unauthorized to fetch source %s (%s)", actor_id, source.source_name, decision.reason)
                continue

            run_id = f"run-{uuid4().hex[:8]}"
            self.audit_logger.record(
                actor_id=actor_id,
                action="source.fetch",
                result="started",
                capability=str(source.capability),
                task_id=task_id,
                metadata={"source": source.source_name, "run_id": run_id},
            )

            try:
                fetched = source.fetch_items(limit=limit_per_source)
                source_new_items = []
                for item in fetched:
                    if not self.deduplicator.is_duplicate(item):
                        saved = self.ingestion_repo.save_item(item)
                        if saved:
                            source_new_items.append(item)

                run = IngestionRun(
                    run_id=run_id,
                    source=source.source_name,
                    items_fetched=len(fetched),
                    items_new=len(source_new_items),
                    status="succeeded",
                )
                self.ingestion_repo.save_run(run)
                new_items.extend(source_new_items)

            except Exception as exc:
                logger.error("Source fetch failed for %s: %s", source.source_name, exc)
                self.audit_logger.record(
                    actor_id=actor_id,
                    action="source.failed",
                    result="failed",
                    capability=str(source.capability),
                    task_id=task_id,
                    metadata={"source": source.source_name, "error": str(exc), "run_id": run_id},
                )
                run = IngestionRun(
                    run_id=run_id,
                    source=source.source_name,
                    items_fetched=0,
                    items_new=0,
                    status="failed",
                    error=str(exc),
                )
                self.ingestion_repo.save_run(run)

        return tuple(new_items)
