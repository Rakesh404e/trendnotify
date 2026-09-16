"""Operational health telemetry model and monitor."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import json
import logging
import time
from typing import Any

from orchestrator.persistence.sqlite import SQLiteDatabase

logger = logging.getLogger(__name__)


@dataclass
class RuntimeHealth:
    status: str  # "healthy", "degraded", "unhealthy"
    uptime_seconds: float
    started_at: str
    worker_status: str
    delivery_loop_status: str
    queue_depth: int
    active_tasks: int
    completed_tasks: int
    failed_tasks: int
    retry_count: int
    last_ingestion: dict[str, object] | None
    last_trend: dict[str, object] | None
    last_notification: dict[str, object] | None
    source_health: dict[str, dict[str, object]]
    database_health: dict[str, object]
    last_error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def to_json(self, indent: int | None = None) -> str:
        return json.dumps(self.to_dict(), indent=indent)


class RuntimeHealthMonitor:
    """Collects runtime operational metrics, database integrity, and queue depth."""

    def __init__(
        self,
        db: SQLiteDatabase,
        orchestrator: Any = None,
        worker: Any = None,
        delivery_loop: Any = None,
        metrics_repo: Any = None,
        start_time: float | None = None,
    ) -> None:
        self.db = db
        self.orchestrator = orchestrator
        self.worker = worker
        self.delivery_loop = delivery_loop
        self.metrics_repo = metrics_repo
        self.start_time = start_time if start_time is not None else time.time()
        self._last_error: str | None = None
        self._last_ingestion: dict[str, object] | None = None
        self._last_trend: dict[str, object] | None = None
        self._last_notification: dict[str, object] | None = None

    def check_database(self) -> dict[str, object]:
        try:
            row = self.db._conn.execute("PRAGMA integrity_check").fetchone()
            integrity = row[0] if row else "unknown"
            return {
                "status": "healthy" if integrity == "ok" else "corrupt",
                "integrity_ok": integrity == "ok",
                "integrity_result": integrity,
            }
        except Exception as err:
            return {
                "status": "unhealthy",
                "integrity_ok": False,
                "error": str(err),
            }

    def collect(self) -> RuntimeHealth:
        now = time.time()
        uptime = now - self.start_time
        db_health = self.check_database()

        queue_depth = 0
        active_tasks = 0
        completed_tasks = 0
        failed_tasks = 0
        retry_count = 0

        if self.orchestrator:
            tasks_repo = getattr(self.orchestrator, "task_repo", None) or getattr(self.orchestrator, "tasks", None)
            if tasks_repo and hasattr(tasks_repo, "list_tasks"):
                try:
                    all_tasks = tasks_repo.list_tasks()
                    for t in all_tasks:
                        st = getattr(t, "status", None)
                        val = st.value if hasattr(st, "value") else str(st)
                        if val in ("pending", "queued"):
                            queue_depth += 1
                        elif val == "running":
                            active_tasks += 1
                        elif val == "succeeded":
                            completed_tasks += 1
                        elif val in ("failed", "cancelled"):
                            failed_tasks += 1
                        elif val == "retrying":
                            retry_count += 1
                except Exception:
                    pass

        worker_st = "stopped"
        if self.worker:
            if getattr(self.worker, "_running", False):
                worker_st = "running"
            elif getattr(self.worker, "_shutdown_requested", False):
                worker_st = "shutting_down"
            else:
                worker_st = "idle"

        loop_st = "stopped"
        source_health: dict[str, dict[str, object]] = {}
        if self.delivery_loop:
            if getattr(self.delivery_loop, "_running", False):
                loop_st = "running"
            else:
                loop_st = "active"
            scheduler = getattr(self.delivery_loop, "scheduler", None)
            if scheduler and hasattr(scheduler, "get_all_states"):
                source_health = dict(scheduler.get_all_states())

        status = "healthy"
        if not db_health.get("integrity_ok", True):
            status = "unhealthy"
        elif any(s.get("status") == "failing" for s in source_health.values()):
            failing_count = sum(1 for s in source_health.values() if s.get("status") == "failing")
            if source_health and failing_count == len(source_health):
                status = "unhealthy"
            else:
                status = "degraded"

        health = RuntimeHealth(
            status=status,
            uptime_seconds=round(uptime, 2),
            started_at=datetime.fromtimestamp(self.start_time, tz=UTC).isoformat(),
            worker_status=worker_st,
            delivery_loop_status=loop_st,
            queue_depth=queue_depth,
            active_tasks=active_tasks,
            completed_tasks=completed_tasks,
            failed_tasks=failed_tasks,
            retry_count=retry_count,
            last_ingestion=self._last_ingestion,
            last_trend=self._last_trend,
            last_notification=self._last_notification,
            source_health=source_health,
            database_health=db_health,
            last_error=self._last_error,
        )

        if self.metrics_repo and hasattr(self.metrics_repo, "save_snapshot"):
            try:
                self.metrics_repo.save_snapshot(health)
            except Exception as err:
                logger.warning("Failed to persist operational metrics: %s", err)

        return health
