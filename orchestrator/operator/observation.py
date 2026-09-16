"""Product observation interfaces and generic platform observer."""

from __future__ import annotations

from typing import Any, Protocol

from orchestrator.core.task import TaskStatus
from orchestrator.operator.models import ProductObservation
from orchestrator.products.base import Product


class ProductObserver(Protocol):
    """Protocol for product observation adapters."""

    def observe(self, product: Product, workspace_id: str = "default") -> ProductObservation:
        ...


class PlatformProductObserver:
    """Default platform-level observer querying task queues, deployments, and execution health."""

    def __init__(
        self,
        task_repo: Any = None,
        deployment_repo: Any = None,
        health_monitor: Any = None,
    ) -> None:
        self.task_repo = task_repo
        self.deployment_repo = deployment_repo
        self.health_monitor = health_monitor

    def observe(self, product: Product, workspace_id: str = "default") -> ProductObservation:
        recent_errors: list[str] = []
        backlog_depth = 0
        health_status = "healthy"

        if self.task_repo:
            try:
                # Query tasks for this product
                tasks = self.task_repo.list_tasks() if hasattr(self.task_repo, "list_tasks") else ()
                for t in tasks:
                    if getattr(t, "product_id", None) == product.product_id:
                        if t.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RETRYING):
                            backlog_depth += 1
                        elif t.status == TaskStatus.FAILED and t.error:
                            recent_errors.append(f"Task {t.task_id} failed: {t.error}")
            except Exception as err:
                recent_errors.append(f"Observer task query error: {err}")

        deploy_status = "deployed"
        if self.deployment_repo and hasattr(self.deployment_repo, "get_latest_deployment"):
            try:
                latest = self.deployment_repo.get_latest_deployment()
                if latest:
                    deploy_status = latest.status.value if hasattr(latest.status, "value") else str(latest.status)
            except Exception:
                deploy_status = "unknown"

        if recent_errors:
            health_status = "degraded" if len(recent_errors) <= 2 else "failing"

        return ProductObservation(
            product_id=product.product_id,
            workspace_id=workspace_id,
            health_status=health_status,
            recent_errors=tuple(recent_errors[-5:]),
            test_status="passing" if not recent_errors else "failing",
            deployment_status=deploy_status,
            backlog_depth=backlog_depth,
            recent_changes=(),
            metrics={"backlog": backlog_depth, "error_count": len(recent_errors)},
            signals=(),
        )


class ObserverRegistry:
    """Registry routing product observations to custom adapters with platform fallback."""

    def __init__(self, default_observer: ProductObserver | None = None) -> None:
        self._observers: dict[str, ProductObserver] = {}
        self.default_observer = default_observer or PlatformProductObserver()

    def register_observer(self, product_id: str, observer: ProductObserver) -> None:
        self._observers[product_id] = observer

    def get_observer(self, product_id: str) -> ProductObserver:
        return self._observers.get(product_id, self.default_observer)

    def observe(self, product: Product, workspace_id: str = "default") -> ProductObservation:
        observer = self.get_observer(product.product_id)
        return observer.observe(product, workspace_id)
