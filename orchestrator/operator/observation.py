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
        browser_qa_engine: Any = None,
        browser_authorizer: Any = None,
    ) -> None:
        self.task_repo = task_repo
        self.deployment_repo = deployment_repo
        self.health_monitor = health_monitor
        self.browser_qa_engine = browser_qa_engine
        self.browser_authorizer = browser_authorizer

    def observe(self, product: Product, workspace_id: str = "default") -> ProductObservation:
        recent_errors: list[str] = []
        backlog_depth = 0
        health_status = "healthy"
        signals: list[str] = []
        metrics: dict[str, Any] = {}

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
        deploy_url: str | None = None
        if self.deployment_repo and hasattr(self.deployment_repo, "get_latest_deployment"):
            try:
                latest = self.deployment_repo.get_latest_deployment()
                if latest:
                    deploy_status = latest.status.value if hasattr(latest.status, "value") else str(latest.status)
                    deploy_url = getattr(latest, "deployment_url", None) or getattr(latest, "preview_url", None) or getattr(latest, "url", None)
            except Exception:
                deploy_status = "unknown"

        if not deploy_url:
            prod_config = getattr(product, "configuration", None) or getattr(product, "metadata", None) or {}
            deploy_url = prod_config.get("preview_url") or prod_config.get("deployment_url") or prod_config.get("url")

        # Post-deployment autonomous browser QA inspection
        if self.browser_qa_engine and deploy_url:
            try:
                if self.browser_authorizer and hasattr(self.browser_authorizer, "register_target"):
                    self.browser_authorizer.register_target(
                        product_id=product.product_id,
                        base_url=deploy_url,
                        deployment_id="dep-obs",
                        workspace_id=workspace_id,
                    )
                qa_report = self.browser_qa_engine.run_qa_suite(
                    product_id=product.product_id,
                    target_url=deploy_url,
                    deployment_id="dep-obs",
                    workspace_id=workspace_id,
                )
                if qa_report:
                    metrics["browser_qa"] = qa_report.to_dict()
                    metrics["browser_tests_total"] = qa_report.test_count
                    metrics["browser_tests_passed"] = qa_report.passed_count
                    metrics["browser_pass_rate"] = qa_report.pass_rate
                    signals.append(f"browser_qa:{qa_report.status}")

                    if qa_report.status in ("failed", "issues_detected"):
                        health_status = "degraded"

                    for c_err in qa_report.console_errors:
                        recent_errors.append(f"Browser console error: {c_err}")
                        signals.append("browser_console_error")

                    for n_err in qa_report.network_errors:
                        recent_errors.append(f"Browser network error: {n_err.get('url', '')} - {n_err.get('error', '')}")
                        signals.append("browser_network_error")

                    for vf in qa_report.visual_findings:
                        if getattr(vf, "has_horizontal_overflow", False):
                            signals.append(f"browser_visual_overflow:{vf.viewport_name}")
            except Exception as b_err:
                signals.append(f"browser_qa_error:{str(b_err)[:50]}")

        if recent_errors and health_status == "healthy":
            health_status = "degraded" if len(recent_errors) <= 2 else "failing"

        metrics["backlog"] = backlog_depth
        metrics["error_count"] = len(recent_errors)

        return ProductObservation(
            product_id=product.product_id,
            workspace_id=workspace_id,
            health_status=health_status,
            recent_errors=tuple(recent_errors[-5:]),
            test_status="passing" if not recent_errors else "failing",
            deployment_status=deploy_status,
            backlog_depth=backlog_depth,
            recent_changes=(),
            metrics=metrics,
            signals=tuple(signals),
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
