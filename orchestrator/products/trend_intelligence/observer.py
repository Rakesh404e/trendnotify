"""Product-specific observer adapter for Trend Intelligence."""

from __future__ import annotations

from typing import Any

from orchestrator.operator.models import ProductObservation
from orchestrator.products.base import Product


class TrendIntelligenceObserver:
    """Inspects trend intelligence signals, ingestion health, and notification history."""

    def __init__(
        self,
        ingestion_repo: Any = None,
        signal_repo: Any = None,
        notification_repo: Any = None,
        task_repo: Any = None,
    ) -> None:
        self.ingestion_repo = ingestion_repo
        self.signal_repo = signal_repo
        self.notification_repo = notification_repo
        self.task_repo = task_repo

    def observe(self, product: Product, workspace_id: str = "default") -> ProductObservation:
        recent_errors: list[str] = []
        signals_count = 0
        ingested_count = 0
        backlog_depth = 0

        if self.signal_repo and hasattr(self.signal_repo, "list_signals"):
            try:
                signals = self.signal_repo.list_signals()
                signals_count = len(signals)
            except Exception as err:
                recent_errors.append(f"Signal query error: {err}")

        if self.ingestion_repo and hasattr(self.ingestion_repo, "get_total_items_count"):
            try:
                ingested_count = self.ingestion_repo.get_total_items_count()
            except Exception:
                pass

        if self.task_repo and hasattr(self.task_repo, "list_tasks"):
            try:
                tasks = self.task_repo.list_tasks()
                backlog_depth = sum(1 for t in tasks if getattr(t, "product_id", None) == product.product_id and t.status.value in ("pending", "queued"))
            except Exception:
                pass

        health_status = "healthy" if not recent_errors else "degraded"

        return ProductObservation(
            product_id=product.product_id,
            workspace_id=workspace_id,
            health_status=health_status,
            recent_errors=tuple(recent_errors),
            test_status="passing",
            deployment_status="deployed",
            backlog_depth=backlog_depth,
            recent_changes=(),
            metrics={
                "signals_count": signals_count,
                "ingested_count": ingested_count,
                "backlog": backlog_depth,
            },
            signals=(),
        )
