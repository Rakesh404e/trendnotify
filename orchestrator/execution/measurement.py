"""Generic Product Measurement layer computing operational health and objective criteria."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Sequence
from uuid import uuid4

from orchestrator.core.task import Task, TaskStatus
from orchestrator.execution.models import ProductMeasurement
from orchestrator.products.base import Product

logger = logging.getLogger(__name__)


class ProductMeasurementEngine:
    """Computes product operational and performance metrics without hardcoded product assumptions."""

    def measure(
        self,
        *,
        product: Product,
        workspace_id: str = "default",
        tasks: Sequence[Task] = (),
        deployment_record: Any | None = None,
        health_check_result: Any | None = None,
        runtime_metrics: Mapping[str, Any] | None = None,
    ) -> ProductMeasurement:
        measurement_id = f"meas-{uuid4().hex[:8]}"

        # 1. Task Success Rate
        if tasks:
            finished = [t for t in tasks if t.status in (TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED)]
            succeeded = [t for t in finished if t.status == TaskStatus.SUCCEEDED]
            task_success_rate = (len(succeeded) / len(finished)) if finished else 1.0
        else:
            task_success_rate = 1.0

        # 2. Test Pass Rate & Runtime Health
        raw_metrics = dict(runtime_metrics or {})
        test_pass_rate = float(raw_metrics.get("test_pass_rate", 1.0))
        runtime_healthy = bool(raw_metrics.get("runtime_healthy", True))

        # 3. Deployment Health
        deployment_healthy = True
        if deployment_record is not None:
            status_val = getattr(deployment_record, "status", None)
            if status_val is not None:
                deployment_healthy = (status_val.value if hasattr(status_val, "value") else str(status_val)) == "deployed"
        if health_check_result is not None:
            healthy_attr = getattr(health_check_result, "healthy", None)
            if healthy_attr is not None:
                deployment_healthy = deployment_healthy and bool(healthy_attr)

        # 4. Performance Metrics (record measurement_unavailable if absent)
        performance_metrics: dict[str, Any] = {}
        if "latency_p95_ms" in raw_metrics:
            performance_metrics["latency_p95_ms"] = raw_metrics["latency_p95_ms"]
        else:
            performance_metrics["latency_p95_ms"] = "measurement_unavailable"

        if "throughput_rps" in raw_metrics:
            performance_metrics["throughput_rps"] = raw_metrics["throughput_rps"]
        else:
            performance_metrics["throughput_rps"] = "measurement_unavailable"

        # 5. Success Criteria Evaluations
        criteria_evals: dict[str, Any] = {}
        if product.objective and product.objective.success_criteria:
            for criterion in product.objective.success_criteria:
                crit_key = criterion.lower().replace(" ", "_")[:40]
                if crit_key in raw_metrics:
                    criteria_evals[criterion] = raw_metrics[crit_key]
                elif "pass" in crit_key or "test" in crit_key:
                    criteria_evals[criterion] = (test_pass_rate >= 0.95)
                elif "uptime" in crit_key or "health" in crit_key:
                    criteria_evals[criterion] = runtime_healthy and deployment_healthy
                else:
                    criteria_evals[criterion] = "measurement_unavailable"

        custom_metrics = {k: v for k, v in raw_metrics.items() if k not in ("test_pass_rate", "runtime_healthy", "latency_p95_ms", "throughput_rps")}

        measurement = ProductMeasurement(
            measurement_id=measurement_id,
            product_id=product.product_id,
            workspace_id=workspace_id,
            task_success_rate=round(task_success_rate, 4),
            test_pass_rate=round(test_pass_rate, 4),
            deployment_healthy=deployment_healthy,
            runtime_healthy=runtime_healthy,
            performance_metrics=performance_metrics,
            criteria_evaluations=criteria_evals,
            custom_metrics=custom_metrics,
        )

        logger.info(
            "Product %s measurement computed: task_success=%.2f, test_pass=%.2f, deploy_healthy=%s",
            product.product_id, task_success_rate, test_pass_rate, deployment_healthy
        )
        return measurement
