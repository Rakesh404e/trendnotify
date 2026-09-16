"""SQLite persistence layer for tasks, plans, execution history, memory, audit logging, and deployments."""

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
    ExecutionHistoryRepository,
    PlanRepository,
    ScopedMemoryRepository,
    TaskRepository,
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

            cursor = self._conn.execute("PRAGMA table_info(tasks)")
            cols = {row["name"] for row in cursor.fetchall()}
            if "locked_by" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN locked_by TEXT;")
            if "locked_at" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN locked_at TEXT;")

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
                    dependencies, error, result_summary, result_output, locked_by, locked_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status = excluded.status,
                    assigned_agent_id = excluded.assigned_agent_id,
                    retry_count = excluded.retry_count,
                    error = excluded.error,
                    result_summary = excluded.result_summary,
                    result_output = excluded.result_output,
                    locked_by = excluded.locked_by,
                    locked_at = excluded.locked_at,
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
