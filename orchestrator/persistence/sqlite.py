"""SQLite persistence layer for tasks, plans, execution history, memory, audit logging, deployments, ingestion, and notifications."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import logging
from pathlib import Path
import sqlite3
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.core.agent import AgentRole
from orchestrator.core.task import RetryPolicy, Task, TaskResult, TaskStatus
from orchestrator.memory.scoped import MemoryCategory, MemoryItem, MemoryScope
from orchestrator.persistence.interfaces import (
    DeploymentRepository,
    ExecutionHistoryRepository,
    IngestionRepository,
    NotificationRepository,
    PlanRepository,
    ScopedMemoryRepository,
    TaskRepository,
    TrendSignalRepository,
)
from orchestrator.planning.models import Objective, Plan, PlanStatus
from orchestrator.security.audit import AuditEvent
from orchestrator.security.redaction import redact_value

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    parent_task_id TEXT,
    plan_id TEXT,
    title TEXT NOT NULL,
    role TEXT,
    requested_capabilities TEXT NOT NULL,
    payload TEXT NOT NULL,
    assigned_agent_id TEXT,
    status TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 0,
    dependencies TEXT NOT NULL,
    error TEXT,
    result_summary TEXT,
    result_output TEXT,
    locked_by TEXT,
    locked_at TEXT,
    product_id TEXT,
    workspace_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plans (
    plan_id TEXT PRIMARY KEY,
    objective_id TEXT NOT NULL,
    objective_title TEXT NOT NULL,
    objective_description TEXT NOT NULL,
    objective_context TEXT NOT NULL,
    objective_constraints TEXT NOT NULL,
    status TEXT NOT NULL,
    task_ids TEXT NOT NULL,
    dependencies TEXT NOT NULL,
    final_summary TEXT,
    synthesis TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    start_time TEXT,
    end_time TEXT,
    result_summary TEXT,
    error TEXT,
    metadata TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scoped_memory (
    memory_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    scope TEXT NOT NULL,
    scope_id TEXT,
    key TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    result TEXT NOT NULL,
    capability TEXT,
    request_id TEXT,
    task_id TEXT,
    metadata TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deployments (
    deployment_id TEXT PRIMARY KEY,
    commit_sha TEXT NOT NULL,
    environment TEXT NOT NULL,
    status TEXT NOT NULL,
    previous_commit_sha TEXT,
    health_check_result TEXT,
    error TEXT,
    metadata TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingested_items (
    item_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    author TEXT,
    timestamp TEXT,
    content TEXT,
    metadata TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    items_fetched INTEGER NOT NULL,
    items_new INTEGER NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trend_signals (
    signal_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    score REAL NOT NULL,
    sources TEXT NOT NULL,
    item_ids TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    metadata TEXT,
    lifecycle_state TEXT NOT NULL DEFAULT 'detected'
);

CREATE TABLE IF NOT EXISTS notification_history (
    notification_id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    destination TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    metadata TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_plan ON tasks(plan_id);
CREATE INDEX IF NOT EXISTS idx_tasks_locked ON tasks(locked_by, locked_at);
CREATE INDEX IF NOT EXISTS idx_plans_status ON plans(status);
CREATE INDEX IF NOT EXISTS idx_exec_history_task ON execution_history(task_id);
CREATE INDEX IF NOT EXISTS idx_exec_history_agent ON execution_history(agent_id);
CREATE INDEX IF NOT EXISTS idx_scoped_memory_lookup ON scoped_memory(scope, scope_id, category, key);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_log(actor_id);
CREATE INDEX IF NOT EXISTS idx_deployments_env_status ON deployments(environment, status);
CREATE INDEX IF NOT EXISTS idx_deployments_commit ON deployments(commit_sha);
CREATE INDEX IF NOT EXISTS idx_ingested_items_source ON ingested_items(source);
CREATE INDEX IF NOT EXISTS idx_ingested_items_url ON ingested_items(url);
CREATE INDEX IF NOT EXISTS idx_trend_signals_topic ON trend_signals(topic);
CREATE INDEX IF NOT EXISTS idx_notifications_status ON notification_history(status);
CREATE INDEX IF NOT EXISTS idx_notifications_channel ON notification_history(channel);

CREATE TABLE IF NOT EXISTS operational_metrics (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    status TEXT NOT NULL,
    health_json TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_operational_metrics_created_at ON operational_metrics(created_at);

CREATE TABLE IF NOT EXISTS control_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_controls (
    source_name TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_paused INTEGER NOT NULL DEFAULT 0,
    configured_interval REAL NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topic_filters (
    filter_id TEXT PRIMARY KEY,
    allowed_keywords TEXT NOT NULL,
    blocked_keywords TEXT NOT NULL,
    min_score REAL NOT NULL,
    min_source_diversity INTEGER NOT NULL,
    notification_threshold REAL NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS config_versions (
    version_id TEXT PRIMARY KEY,
    config_type TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    previous_value TEXT NOT NULL,
    new_value TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

"""


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).isoformat()
    return dt.isoformat()


def _parse_dt(dt_str: str | None) -> datetime:
    if not dt_str:
        return datetime.now(UTC)
    try:
        return datetime.fromisoformat(dt_str)
    except Exception:
        return datetime.now(UTC)


class SQLiteDatabase:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._conn:
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.executescript(SCHEMA_SQL)
            try:
                cols = [col[1] for col in self._conn.execute("PRAGMA table_info(trend_signals)").fetchall()]
                if "lifecycle_state" not in cols:
                    self._conn.execute("ALTER TABLE trend_signals ADD COLUMN lifecycle_state TEXT NOT NULL DEFAULT 'detected'")
                    self._conn.commit()
            except Exception:
                pass

            cursor = self._conn.execute("PRAGMA table_info(tasks)")
            cols = {row["name"] for row in cursor.fetchall()}
            if "locked_by" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN locked_by TEXT;")
            if "locked_at" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN locked_at TEXT;")
            if "product_id" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN product_id TEXT;")
            if "workspace_id" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN workspace_id TEXT;")

            cur = self._conn.execute("SELECT version FROM schema_version WHERE version = ?", (SCHEMA_VERSION,))
            if not cur.fetchone():
                self._conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, datetime.now(UTC).isoformat()),
                )

    def get_version(self) -> int:
        cur = self._conn.execute("SELECT MAX(version) FROM schema_version")
        row = cur.fetchone()
        return row[0] if row and row[0] is not None else 0

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass


class SQLiteTaskRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_task(self, task: Task, result: TaskResult | None = None) -> None:
        caps_json = json.dumps(sorted(task.requested_capabilities))
        payload_json = json.dumps(dict(task.payload))
        deps_json = json.dumps(sorted(task.dependencies))
        role_val = task.role.value if task.role else None

        res_summary = result.summary if result else None
        res_output = json.dumps(dict(result.output)) if result else None

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO tasks (
                    task_id, parent_task_id, plan_id, title, role, requested_capabilities,
                    payload, assigned_agent_id, status, retry_count, max_retries,
                    dependencies, error, result_summary, result_output, locked_by, locked_at, product_id, workspace_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status = excluded.status,
                    assigned_agent_id = excluded.assigned_agent_id,
                    retry_count = excluded.retry_count,
                    error = excluded.error,
                    result_summary = excluded.result_summary,
                    result_output = excluded.result_output,
                    locked_by = excluded.locked_by,
                    locked_at = excluded.locked_at,
                    product_id = excluded.product_id,
                    workspace_id = excluded.workspace_id,
                    updated_at = excluded.updated_at;
                """,
                (
                    task.task_id,
                    task.parent_task_id,
                    task.plan_id,
                    task.title,
                    role_val,
                    caps_json,
                    payload_json,
                    task.assigned_agent_id,
                    task.status.value,
                    task.retry_count,
                    task.max_retries,
                    deps_json,
                    task.error,
                    res_summary,
                    res_output,
                    task.locked_by,
                    _iso(task.locked_at) if task.locked_at else None,
                    task.product_id,
                    task.workspace_id,
                    _iso(task.created_at),
                    _iso(task.updated_at),
                ),
            )

    def get_task(self, task_id: str) -> Task | None:
        cur = self.db._conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
        row = cur.fetchone()
        return self._row_to_task(row) if row else None

    def list_tasks(
        self,
        *,
        status: TaskStatus | None = None,
        plan_id: str | None = None,
    ) -> tuple[Task, ...]:
        query = "SELECT * FROM tasks WHERE 1=1"
        params: list[Any] = []
        if status:
            query += " AND status = ?"
            params.append(status.value)
        if plan_id:
            query += " AND plan_id = ?"
            params.append(plan_id)
        query += " ORDER BY created_at ASC"

        cur = self.db._conn.execute(query, params)
        return tuple(self._row_to_task(r) for r in cur.fetchall())

    def get_unfinished_tasks(self) -> tuple[Task, ...]:
        cur = self.db._conn.execute(
            """
            SELECT * FROM tasks
            WHERE status IN ('pending', 'queued', 'running', 'retrying')
            ORDER BY created_at ASC
            """
        )
        return tuple(self._row_to_task(r) for r in cur.fetchall())

    def acquire_task_lock(self, task_id: str, worker_id: str, timeout_seconds: float = 300.0) -> bool:
        now = datetime.now(UTC)
        threshold = (now - timedelta(seconds=timeout_seconds)).isoformat()
        now_str = now.isoformat()
        with self.db._conn:
            cur = self.db._conn.execute(
                """
                UPDATE tasks
                SET locked_by = ?, locked_at = ?
                WHERE task_id = ?
                  AND (
                      locked_by IS NULL
                      OR locked_by = ?
                      OR locked_at < ?
                  );
                """,
                (worker_id, now_str, task_id, worker_id, threshold),
            )
            return cur.rowcount > 0

    def release_task_lock(self, task_id: str, worker_id: str) -> bool:
        with self.db._conn:
            cur = self.db._conn.execute(
                """
                UPDATE tasks
                SET locked_by = NULL, locked_at = NULL
                WHERE task_id = ? AND locked_by = ?;
                """,
                (task_id, worker_id),
            )
            return cur.rowcount > 0

    def _row_to_task(self, row: sqlite3.Row) -> Task:
        role = AgentRole(row["role"]) if row["role"] else None
        caps = frozenset(json.loads(row["requested_capabilities"]))
        payload = json.loads(row["payload"])
        deps = frozenset(json.loads(row["dependencies"]))
        status = TaskStatus(row["status"])
        locked_by = row["locked_by"] if "locked_by" in row.keys() else None
        locked_at = _parse_dt(row["locked_at"]) if ("locked_at" in row.keys() and row["locked_at"]) else None

        return Task(
            task_id=row["task_id"],
            title=row["title"],
            requested_capabilities=caps,
            payload=payload,
            assigned_agent_id=row["assigned_agent_id"],
            status=status,
            retry_count=row["retry_count"],
            retry_policy=RetryPolicy(max_retries=row["max_retries"]),
            error=row["error"],
            parent_task_id=row["parent_task_id"],
            plan_id=row["plan_id"],
            dependencies=deps,
            role=role,
            locked_by=locked_by,
            locked_at=locked_at,
            product_id=row["product_id"] if "product_id" in row.keys() else None,
            workspace_id=row["workspace_id"] if "workspace_id" in row.keys() else None,
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )


class SQLitePlanRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_plan(self, plan: Plan, summary: str | None = None, synthesis: str | None = None) -> None:
        task_ids_json = json.dumps([t.task_id for t in plan.tasks])
        deps_data = [[d.task_id, d.depends_on_task_id, d.condition] for d in plan.dependencies]
        deps_json = json.dumps(deps_data)

        obj = plan.objective
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO plans (
                    plan_id, objective_id, objective_title, objective_description,
                    objective_context, objective_constraints, status, task_ids,
                    dependencies, final_summary, synthesis, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plan_id) DO UPDATE SET
                    status = excluded.status,
                    final_summary = excluded.final_summary,
                    synthesis = excluded.synthesis,
                    updated_at = excluded.updated_at;
                """,
                (
                    plan.plan_id,
                    obj.objective_id,
                    obj.title,
                    obj.description,
                    json.dumps(dict(obj.context)),
                    json.dumps(dict(obj.constraints)),
                    plan.status.value,
                    task_ids_json,
                    deps_json,
                    summary,
                    synthesis,
                    _iso(plan.created_at),
                    _iso(plan.updated_at),
                ),
            )

    def get_plan(self, plan_id: str) -> Plan | None:
        cur = self.db._conn.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,))
        row = cur.fetchone()
        if not row:
            return None

        objective = Objective(
            objective_id=row["objective_id"],
            title=row["objective_title"],
            description=row["objective_description"],
            context=json.loads(row["objective_context"]),
            constraints=json.loads(row["objective_constraints"]),
        )

        from orchestrator.planning.models import TaskDependency
        deps_data = json.loads(row["dependencies"])
        deps = tuple(TaskDependency(d[0], d[1], d[2]) for d in deps_data)

        task_cur = self.db._conn.execute("SELECT * FROM tasks WHERE plan_id = ?", (plan_id,))
        repo = SQLiteTaskRepository(self.db)
        tasks = tuple(repo._row_to_task(r) for r in task_cur.fetchall())

        return Plan(
            plan_id=row["plan_id"],
            objective=objective,
            tasks=tasks,
            dependencies=deps,
            status=PlanStatus(row["status"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_plans(self, *, status: PlanStatus | None = None) -> tuple[Plan, ...]:
        query = "SELECT plan_id FROM plans"
        params: list[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status.value)
        cur = self.db._conn.execute(query, params)
        plans = []
        for r in cur.fetchall():
            p = self.get_plan(r["plan_id"])
            if p:
                plans.append(p)
        return tuple(plans)


class SQLiteExecutionHistoryRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def record_execution(
        self,
        *,
        agent_id: str,
        task_id: str,
        status: str,
        retry_count: int = 0,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        result_summary: str | None = None,
        error: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        safe_meta = json.dumps(dict(redact_value(metadata or {})))
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO execution_history (
                    agent_id, task_id, status, retry_count,
                    start_time, end_time, result_summary, error,
                    metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_id,
                    task_id,
                    status,
                    retry_count,
                    _iso(start_time) if start_time else None,
                    _iso(end_time) if end_time else None,
                    result_summary,
                    error,
                    safe_meta,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def get_task_history(self, task_id: str) -> tuple[Mapping[str, object], ...]:
        cur = self.db._conn.execute(
            "SELECT * FROM execution_history WHERE task_id = ? ORDER BY id ASC",
            (task_id,),
        )
        return tuple(self._row_to_history(r) for r in cur.fetchall())

    def get_agent_history(self, agent_id: str) -> tuple[Mapping[str, object], ...]:
        cur = self.db._conn.execute(
            "SELECT * FROM execution_history WHERE agent_id = ? ORDER BY id ASC",
            (agent_id,),
        )
        return tuple(self._row_to_history(r) for r in cur.fetchall())

    def _row_to_history(self, row: sqlite3.Row) -> Mapping[str, object]:
        return {
            "id": row["id"],
            "agent_id": row["agent_id"],
            "task_id": row["task_id"],
            "status": row["status"],
            "retry_count": row["retry_count"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "result_summary": row["result_summary"],
            "error": row["error"],
            "metadata": json.loads(row["metadata"]),
            "created_at": row["created_at"],
        }


class SQLiteScopedMemoryRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_memory(self, item: MemoryItem) -> None:
        safe_meta = json.dumps(dict(redact_value(item.metadata)))
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO scoped_memory (
                    memory_id, category, scope, scope_id, key, content, metadata, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    content = excluded.content,
                    metadata = excluded.metadata,
                    updated_at = excluded.updated_at;
                """,
                (
                    item.memory_id,
                    item.category.value,
                    item.scope.value,
                    item.scope_id,
                    item.key,
                    item.content,
                    safe_meta,
                    item.created_by,
                    _iso(item.created_at),
                    _iso(item.updated_at),
                ),
            )

    def get_memory(self, memory_id: str) -> MemoryItem | None:
        cur = self.db._conn.execute("SELECT * FROM scoped_memory WHERE memory_id = ?", (memory_id,))
        row = cur.fetchone()
        return self._row_to_item(row) if row else None

    def search_memory(
        self,
        query: str,
        *,
        category: MemoryCategory | None = None,
        scope: MemoryScope | None = None,
        scope_id: str | None = None,
    ) -> tuple[MemoryItem, ...]:
        sql = "SELECT * FROM scoped_memory WHERE 1=1"
        params: list[Any] = []

        if category:
            sql += " AND category = ?"
            params.append(category.value)
        if scope:
            sql += " AND scope = ?"
            params.append(scope.value)
        if scope_id is not None:
            sql += " AND scope_id = ?"
            params.append(scope_id)
        if query:
            sql += " AND (key LIKE ? OR content LIKE ?)"
            params.extend([f"%{query}%", f"%{query}%"])

        sql += " ORDER BY updated_at DESC"
        cur = self.db._conn.execute(sql, params)
        return tuple(self._row_to_item(r) for r in cur.fetchall())

    def delete_memory(self, memory_id: str) -> bool:
        with self.db._conn:
            cur = self.db._conn.execute("DELETE FROM scoped_memory WHERE memory_id = ?", (memory_id,))
            return cur.rowcount > 0

    def _row_to_item(self, row: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            memory_id=row["memory_id"],
            category=MemoryCategory(row["category"]),
            scope=MemoryScope(row["scope"]),
            scope_id=row["scope_id"],
            key=row["key"],
            content=row["content"],
            metadata=json.loads(row["metadata"]),
            created_by=row["created_by"],
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )


class SQLiteAuditLogger:
    """Audit logger writing structured audit records directly to SQLite."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def record(
        self,
        *,
        actor_id: str,
        action: str,
        result: str,
        capability: str | None = None,
        request_id: str | None = None,
        task_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AuditEvent:
        safe_meta = redact_value(metadata or {})
        now = datetime.now(UTC)
        meta_json = json.dumps(dict(safe_meta))

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO audit_log (
                    timestamp, actor_id, action, result,
                    capability, request_id, task_id, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now.isoformat(),
                    actor_id,
                    action,
                    result,
                    capability,
                    request_id,
                    task_id,
                    meta_json,
                ),
            )

        return AuditEvent(
            timestamp=now,
            actor_id=actor_id,
            action=action,
            result=result,
            capability=capability,
            request_id=request_id,
            task_id=task_id,
            metadata=MappingProxyType(dict(safe_meta)),
        )

    def list_events(self, task_id: str | None = None) -> tuple[AuditEvent, ...]:
        sql = "SELECT * FROM audit_log"
        params: list[Any] = []
        if task_id:
            sql += " WHERE task_id = ?"
            params.append(task_id)
        sql += " ORDER BY id ASC"

        cur = self.db._conn.execute(sql, params)
        events = []
        for r in cur.fetchall():
            events.append(
                AuditEvent(
                    timestamp=_parse_dt(r["timestamp"]),
                    actor_id=r["actor_id"],
                    action=r["action"],
                    result=r["result"],
                    capability=r["capability"],
                    request_id=r["request_id"],
                    task_id=r["task_id"],
                    metadata=MappingProxyType(json.loads(r["metadata"])),
                )
            )
        return tuple(events)

    get_events = list_events


class SQLiteDeploymentRepository:
    """Persistent storage for deployment lifecycle records."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_deployment(self, record: Any) -> None:
        health_json = json.dumps(record.health_check_result.to_dict()) if record.health_check_result else None
        meta_json = json.dumps(dict(redact_value(record.metadata or {})))
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO deployments (
                    deployment_id, commit_sha, environment, status,
                    previous_commit_sha, health_check_result, error,
                    metadata, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(deployment_id) DO UPDATE SET
                    status = excluded.status,
                    health_check_result = excluded.health_check_result,
                    error = excluded.error,
                    metadata = excluded.metadata,
                    updated_at = excluded.updated_at;
                """,
                (
                    record.deployment_id,
                    record.commit_sha,
                    record.environment.value,
                    record.status.value,
                    record.previous_commit_sha,
                    health_json,
                    record.error,
                    meta_json,
                    _iso(record.created_at),
                    _iso(record.updated_at),
                ),
            )

    def get_deployment(self, deployment_id: str) -> Any | None:
        cur = self.db._conn.execute("SELECT * FROM deployments WHERE deployment_id = ?", (deployment_id,))
        row = cur.fetchone()
        return self._row_to_record(row) if row else None

    def list_deployments(
        self,
        *,
        environment: str | None = None,
        status: str | None = None,
    ) -> tuple[Any, ...]:
        query = "SELECT * FROM deployments WHERE 1=1"
        params: list[Any] = []
        if environment:
            query += " AND environment = ?"
            params.append(environment)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC"
        cur = self.db._conn.execute(query, params)
        return tuple(self._row_to_record(r) for r in cur.fetchall())

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db._conn.execute(
            """
            SELECT notification_id, channel, destination, title, status, error, metadata, created_at, sent_at
            FROM notification_history
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            meta = json.loads(r["metadata"]) if r["metadata"] else {}
            results.append({
                "notification_id": r["notification_id"],
                "channel": r["channel"],
                "destination": r["destination"],
                "title": r["title"],
                "status": r["status"],
                "error": r["error"],
                "metadata": meta,
                "created_at": r["created_at"],
                "sent_at": r["sent_at"],
            })
        return results

    def get_latest_deployment(self, environment: str) -> Any | None:
        cur = self.db._conn.execute(
            "SELECT * FROM deployments WHERE environment = ? ORDER BY created_at DESC LIMIT 1",
            (environment,),
        )
        row = cur.fetchone()
        return self._row_to_record(row) if row else None

    def _row_to_record(self, row: sqlite3.Row) -> Any:
        from orchestrator.delivery.models import DeploymentRecord, DeploymentStatus, Environment, HealthCheckResult

        health_data = json.loads(row["health_check_result"]) if row["health_check_result"] else None
        health = HealthCheckResult(**health_data) if health_data else None
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        return DeploymentRecord(
            deployment_id=row["deployment_id"],
            commit_sha=row["commit_sha"],
            environment=Environment(row["environment"]),
            status=DeploymentStatus(row["status"]),
            previous_commit_sha=row["previous_commit_sha"],
            health_check_result=health,
            error=row["error"],
            metadata=meta,
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )


class SQLiteIngestionRepository:
    """Persistent storage for ingested items and ingestion runs."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_item(self, item: Any) -> bool:
        meta_json = json.dumps(dict(redact_value(item.metadata or {})))
        now_str = _iso(datetime.now(UTC))
        ts_str = _iso(item.timestamp) if item.timestamp else None

        with self.db._conn:
            try:
                self.db._conn.execute(
                    """
                    INSERT INTO ingested_items (
                        item_id, source, title, url, author,
                        timestamp, content, metadata, ingested_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.id, item.source, item.title, item.url,
                        item.author, ts_str, item.content, meta_json, now_str,
                    ),
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def is_item_seen(self, item_id: str) -> bool:
        cur = self.db._conn.execute("SELECT 1 FROM ingested_items WHERE item_id = ?", (item_id,))
        return cur.fetchone() is not None

    def save_run(self, run: Any) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO ingestion_runs (
                    run_id, source, items_fetched, items_new, status, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    items_fetched = excluded.items_fetched,
                    items_new = excluded.items_new,
                    status = excluded.status,
                    error = excluded.error;
                """,
                (
                    run.run_id, run.source, run.items_fetched, run.items_new,
                    run.status, run.error, _iso(run.created_at),
                ),
            )

    def list_items(self, *, source: str | None = None, limit: int = 100) -> tuple[Any, ...]:
        from orchestrator.ingestion.models import TrendItem

        query = "SELECT * FROM ingested_items WHERE 1=1"
        params: list[Any] = []
        if source:
            query += " AND source = ?"
            params.append(source)
        query += " ORDER BY ingested_at DESC LIMIT ?"
        params.append(limit)

        cur = self.db._conn.execute(query, params)
        items = []
        for r in cur.fetchall():
            meta = json.loads(r["metadata"]) if r["metadata"] else {}
            items.append(
                TrendItem(
                    id=r["item_id"],
                    source=r["source"],
                    title=r["title"],
                    url=r["url"],
                    author=r["author"],
                    timestamp=_parse_dt(r["timestamp"]),
                    content=r["content"],
                    metadata=meta,
                )
            )
        return tuple(items)


class SQLiteTrendSignalRepository:
    """Persistent storage for detected trend signals."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_signal(self, signal: Any) -> None:
        sources_json = json.dumps(list(signal.sources))
        item_ids_json = json.dumps(list(signal.item_ids))
        meta_json = json.dumps(dict(redact_value(signal.metadata or {})))

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO trend_signals (
                    signal_id, topic, score, sources, item_ids, detected_at, metadata, lifecycle_state
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    score = excluded.score,
                    metadata = excluded.metadata,
                    lifecycle_state = excluded.lifecycle_state;
                """,
                (
                    signal.signal_id, signal.topic, signal.score, sources_json,
                    item_ids_json, _iso(signal.detected_at), meta_json,
                    getattr(signal, "lifecycle_state", "detected"),
                ),
            )

    def get_signal(self, signal_id: str) -> Any | None:
        cur = self.db._conn.execute("SELECT * FROM trend_signals WHERE signal_id = ?", (signal_id,))
        row = cur.fetchone()
        return self._row_to_signal(row) if row else None

    def list_signals(self, *, limit: int = 50) -> tuple[Any, ...]:
        cur = self.db._conn.execute("SELECT * FROM trend_signals ORDER BY score DESC, detected_at DESC LIMIT ?", (limit,))
        return tuple(self._row_to_signal(r) for r in cur.fetchall())

    def _row_to_signal(self, row: sqlite3.Row) -> Any:
        from orchestrator.trends.detector import TrendSignal

        sources = tuple(json.loads(row["sources"]))
        item_ids = tuple(json.loads(row["item_ids"]))
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        keys = row.keys()
        l_state = row["lifecycle_state"] if "lifecycle_state" in keys else "detected"
        return TrendSignal(
            signal_id=row["signal_id"],
            topic=row["topic"],
            score=row["score"],
            sources=sources,
            item_ids=item_ids,
            detected_at=_parse_dt(row["detected_at"]) or datetime.now(UTC),
            metadata=meta,
            lifecycle_state=l_state,
        )

    def update_lifecycle_state(self, signal_id: str, state: str) -> bool:
        cur = self.db._conn.execute(
            "UPDATE trend_signals SET lifecycle_state = ? WHERE signal_id = ?",
            (state, signal_id),
        )
        self.db._conn.commit()
        return cur.rowcount > 0


class SQLiteNotificationRepository:
    """Persistent storage for notification history and duplicate prevention."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def save_notification(self, result: Any, metadata: Mapping[str, Any] | None = None) -> None:
        meta_clean = dict(redact_value(metadata or {}))
        meta_json = json.dumps(meta_clean)
        now_str = _iso(result.timestamp)

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO notification_history (
                    notification_id, channel, destination, title, status, error, metadata, created_at, sent_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(notification_id) DO UPDATE SET
                    status = excluded.status,
                    error = excluded.error,
                    sent_at = excluded.sent_at;
                """,
                (
                    result.notification_id,
                    result.channel.value if hasattr(result.channel, "value") else str(result.channel),
                    result.destination,
                    meta_clean.get("title", ""),
                    result.status,
                    result.error,
                    meta_json,
                    now_str,
                    now_str if result.status == "sent" else None,
                ),
            )

    def get_notification(self, notification_id: str) -> Any | None:
        cur = self.db._conn.execute("SELECT * FROM notification_history WHERE notification_id = ?", (notification_id,))
        row = cur.fetchone()
        return self._row_to_record(row) if row else None

    def list_notifications(
        self,
        *,
        channel: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> tuple[Any, ...]:
        query = "SELECT * FROM notification_history WHERE 1=1"
        params: list[Any] = []
        if channel:
            query += " AND channel = ?"
            params.append(channel)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        cur = self.db._conn.execute(query, params)
        return tuple(self._row_to_record(r) for r in cur.fetchall())

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db._conn.execute(
            """
            SELECT notification_id, channel, destination, title, status, error, metadata, created_at, sent_at
            FROM notification_history
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            meta = json.loads(r["metadata"]) if r["metadata"] else {}
            results.append({
                "notification_id": r["notification_id"],
                "channel": r["channel"],
                "destination": r["destination"],
                "title": r["title"],
                "status": r["status"],
                "error": r["error"],
                "metadata": meta,
                "created_at": r["created_at"],
                "sent_at": r["sent_at"],
            })
        return results

    def is_duplicate_notification(self, *, dedup_key: str, window_seconds: int = 1800) -> bool:
        now_ts = datetime.now(UTC).timestamp()
        cur = self.db._conn.execute(
            """
            SELECT created_at, metadata FROM notification_history
            WHERE status = 'sent'
            ORDER BY created_at DESC LIMIT 100
            """
        )
        for r in cur.fetchall():
            meta = json.loads(r["metadata"]) if r["metadata"] else {}
            if meta.get("dedup_key") == dedup_key:
                dt = _parse_dt(r["created_at"])
                if dt and (now_ts - dt.timestamp()) < window_seconds:
                    return True
        return False

    def _row_to_record(self, row: sqlite3.Row) -> Any:
        from orchestrator.notifications.models import NotificationChannel, NotificationResult

        return NotificationResult(
            notification_id=row["notification_id"],
            channel=NotificationChannel(row["channel"]),
            destination=row["destination"],
            status=row["status"],
            error=row["error"],
            timestamp=_parse_dt(row["created_at"]) or datetime.now(UTC),
        )


class SQLiteOperationalMetricsRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        from uuid import uuid4
        self.db = db
        self._uuid4 = uuid4

    def save_snapshot(self, health: Any) -> None:
        health_dict = health.to_dict() if hasattr(health, "to_dict") else dict(health)
        health_json = json.dumps(health_dict)
        snapshot_id = f"snap-{self._uuid4().hex[:12]}"
        timestamp = str(health_dict.get("started_at") or datetime.now(UTC).isoformat())
        status = str(health_dict.get("status") or "unknown")
        self.db._conn.execute(
            """
            INSERT INTO operational_metrics (id, timestamp, status, health_json)
            VALUES (?, ?, ?, ?)
            """,
            (snapshot_id, timestamp, status, health_json),
        )
        self.db._conn.commit()

    def get_latest_snapshot(self) -> dict[str, Any] | None:
        row = self.db._conn.execute(
            """
            SELECT id, timestamp, status, health_json, created_at
            FROM operational_metrics
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            return None
        data = json.loads(row["health_json"])
        data["snapshot_id"] = row["id"]
        data["recorded_at"] = row["created_at"]
        return data

    def list_snapshots(self, *, limit: int = 10) -> tuple[dict[str, Any], ...]:
        rows = self.db._conn.execute(
            """
            SELECT id, timestamp, status, health_json, created_at
            FROM operational_metrics
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        snapshots = []
        for r in rows:
            item = json.loads(r["health_json"])
            item["snapshot_id"] = r["id"]
            item["recorded_at"] = r["created_at"]
            snapshots.append(item)
        return tuple(snapshots)


class SQLiteControlStateRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def get_runtime_state(self) -> str:
        row = self.db._conn.execute("SELECT value FROM control_state WHERE key = 'runtime_status'").fetchone()
        return row[0] if row else "active"

    def set_runtime_state(self, state: str, updated_by: str) -> None:
        now = datetime.now(UTC).isoformat()
        self.db._conn.execute(
            """
            INSERT INTO control_state (key, value, updated_at, updated_by)
            VALUES ('runtime_status', ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, updated_by=excluded.updated_by
            """,
            (state, now, updated_by),
        )
        self.db._conn.commit()


class SQLiteSourceControlRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def get_source_control(self, source_name: str) -> dict[str, Any] | None:
        row = self.db._conn.execute(
            "SELECT source_name, enabled, is_paused, configured_interval, updated_at, updated_by FROM source_controls WHERE source_name = ?",
            (source_name,),
        ).fetchone()
        if not row:
            return None
        return {
            "source_name": row[0],
            "enabled": bool(row[1]),
            "is_paused": bool(row[2]),
            "configured_interval": float(row[3]),
            "updated_at": row[4],
            "updated_by": row[5],
        }

    def is_source_paused(self, source_name: str) -> bool:
        ctrl = self.get_source_control(source_name)
        return bool(ctrl.get("is_paused", False)) if ctrl else False

    def list_source_controls(self) -> dict[str, dict[str, Any]]:
        rows = self.db._conn.execute(
            "SELECT source_name, enabled, is_paused, configured_interval, updated_at, updated_by FROM source_controls"
        ).fetchall()
        return {
            r[0]: {
                "source_name": r[0],
                "enabled": bool(r[1]),
                "is_paused": bool(r[2]),
                "configured_interval": float(r[3]),
                "updated_at": r[4],
                "updated_by": r[5],
            }
            for r in rows
        }

    def set_source_control(
        self,
        source_name: str,
        enabled: bool,
        is_paused: bool,
        interval: float,
        updated_by: str,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        self.db._conn.execute(
            """
            INSERT INTO source_controls (source_name, enabled, is_paused, configured_interval, updated_at, updated_by)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name) DO UPDATE SET
                enabled=excluded.enabled,
                is_paused=excluded.is_paused,
                configured_interval=excluded.configured_interval,
                updated_at=excluded.updated_at,
                updated_by=excluded.updated_by
            """,
            (source_name, 1 if enabled else 0, 1 if is_paused else 0, float(interval), now, updated_by),
        )
        self.db._conn.commit()


class SQLiteTopicFilterRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def get_filter(self, filter_id: str = "default") -> TopicFilterCriteria:
        from orchestrator.trends.filter import TopicFilterCriteria
        row = self.db._conn.execute(
            "SELECT allowed_keywords, blocked_keywords, min_score, min_source_diversity, notification_threshold FROM topic_filters WHERE filter_id = ?",
            (filter_id,),
        ).fetchone()
        if not row:
            return TopicFilterCriteria()
        return TopicFilterCriteria(
            allowed_keywords=tuple(json.loads(row[0])),
            blocked_keywords=tuple(json.loads(row[1])),
            min_score=float(row[2]),
            min_source_diversity=int(row[3]),
            notification_threshold=float(row[4]),
        )

    def save_filter(self, criteria: Any, updated_by: str, filter_id: str = "default") -> None:
        now = datetime.now(UTC).isoformat()
        self.db._conn.execute(
            """
            INSERT INTO topic_filters (filter_id, allowed_keywords, blocked_keywords, min_score, min_source_diversity, notification_threshold, updated_at, updated_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(filter_id) DO UPDATE SET
                allowed_keywords=excluded.allowed_keywords,
                blocked_keywords=excluded.blocked_keywords,
                min_score=excluded.min_score,
                min_source_diversity=excluded.min_source_diversity,
                notification_threshold=excluded.notification_threshold,
                updated_at=excluded.updated_at,
                updated_by=excluded.updated_by
            """,
            (
                filter_id,
                json.dumps(list(criteria.allowed_keywords)),
                json.dumps(list(criteria.blocked_keywords)),
                float(criteria.min_score),
                int(criteria.min_source_diversity),
                float(criteria.notification_threshold),
                now,
                updated_by,
            ),
        )
        self.db._conn.commit()


class SQLiteConfigVersionRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        from uuid import uuid4
        self.db = db
        self._uuid4 = uuid4

    def record_change(
        self,
        config_type: str,
        previous_value: Mapping[str, Any],
        new_value: Mapping[str, Any],
        changed_by: str,
        reason: str | None = None,
    ) -> str:
        version_id = f"ver-{self._uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()
        self.db._conn.execute(
            """
            INSERT INTO config_versions (version_id, config_type, changed_by, previous_value, new_value, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id,
                config_type,
                changed_by,
                json.dumps(dict(previous_value)),
                json.dumps(dict(new_value)),
                reason or "",
                now,
            ),
        )
        self.db._conn.commit()
        return version_id

    def list_versions(self, limit: int = 50) -> Sequence[Mapping[str, Any]]:
        rows = self.db._conn.execute(
            """
            SELECT version_id, config_type, changed_by, previous_value, new_value, reason, created_at
            FROM config_versions
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "version_id": r[0],
                "config_type": r[1],
                "changed_by": r[2],
                "previous_value": json.loads(r[3]),
                "new_value": json.loads(r[4]),
                "reason": r[5],
                "created_at": r[6],
            }
            for r in rows
        ]


SQLiteMemoryRepository = SQLiteScopedMemoryRepository
