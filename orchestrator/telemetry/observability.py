"""Operator activity observability layer providing deep operational insights across the platform."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
from typing import Any, Mapping

from orchestrator.core.agent import AgentRole
from orchestrator.core.task import TaskStatus
from orchestrator.persistence.sqlite import SQLiteDatabase


class OperatorObservabilityService:
    """Consolidates telemetry across tasks, execution history, audit logs, and operator cycles."""

    KNOWN_ROLES = (
        AgentRole.ORCHESTRATOR,
        AgentRole.RESEARCH,
        AgentRole.DEVELOPER,
        AgentRole.QA,
        AgentRole.SECURITY,
        AgentRole.OPERATOR,
        AgentRole.ADMIN,
    )

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def get_agent_status(self) -> dict[str, Any]:
        """Inspects all specialist agents: active task, current status, and last activity."""
        conn = self.db._conn
        agents_info: dict[str, Any] = {}

        for role in self.KNOWN_ROLES:
            role_val = role.value

            # Check if currently executing an active/locked task
            cur = conn.execute(
                """
                SELECT task_id, title, product_id, workspace_id, locked_by, locked_at, requested_capabilities, retry_count
                FROM tasks
                WHERE role = ? AND (locked_by IS NOT NULL OR status IN ('in_progress', 'retrying'))
                ORDER BY updated_at DESC LIMIT 1
                """,
                (role_val,),
            )
            active_row = cur.fetchone()

            # Check last completed or failed task
            cur_last = conn.execute(
                """
                SELECT task_id, status, start_time, end_time, result_summary, error
                FROM execution_history
                WHERE agent_id LIKE ? OR agent_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (f"%{role_val}%", role_val),
            )
            last_hist = cur_last.fetchone()

            # Check last audit action / capability
            cur_audit = conn.execute(
                """
                SELECT action, capability, timestamp, result
                FROM audit_log
                WHERE actor_id LIKE ? OR actor_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (f"%{role_val}%", role_val),
            )
            last_audit = cur_audit.fetchone()

            if active_row:
                caps = json.loads(active_row[6]) if active_row[6] else []
                agents_info[role_val] = {
                    "role": role_val,
                    "status": "BUSY",
                    "current_task": {
                        "task_id": active_row[0],
                        "title": active_row[1],
                        "product_id": active_row[2],
                        "workspace_id": active_row[3],
                        "locked_by": active_row[4],
                        "started_at": active_row[5],
                        "capabilities_in_use": caps,
                        "retry_count": active_row[7],
                    },
                    "last_action": f"{last_audit[0]} ({last_audit[1]})" if last_audit else None,
                }
            else:
                agents_info[role_val] = {
                    "role": role_val,
                    "status": "IDLE",
                    "current_task": None,
                    "last_activity": {
                        "task_id": last_hist[0] if last_hist else None,
                        "status": last_hist[1] if last_hist else None,
                        "ended_at": last_hist[3] if last_hist else None,
                        "result": last_hist[4] if last_hist else None,
                        "error": last_hist[5] if last_hist else None,
                    } if last_hist else None,
                    "last_action": f"{last_audit[0]} ({last_audit[1]})" if last_audit else None,
                }

        return {
            "status": "succeeded",
            "timestamp": datetime.now(UTC).isoformat(),
            "agents": agents_info,
        }

    def get_active_tasks(self) -> dict[str, Any]:
        """Lists currently executing and pending tasks with queue depth and blocked reasons."""
        conn = self.db._conn

        # Summary counts
        cur_counts = conn.execute(
            """
            SELECT status, COUNT(*)
            FROM tasks
            GROUP BY status
            """
        )
        status_counts = {r[0]: r[1] for r in cur_counts.fetchall()}
        queue_depth = sum(status_counts.get(s, 0) for s in ("pending", "queued", "retrying"))

        # In-flight tasks
        cur_inflight = conn.execute(
            """
            SELECT task_id, title, role, product_id, workspace_id, status, locked_by, locked_at, requested_capabilities, retry_count, dependencies, created_at
            FROM tasks
            WHERE locked_by IS NOT NULL OR status IN ('in_progress', 'retrying')
            ORDER BY updated_at ASC
            """
        )
        in_flight = []
        for r in cur_inflight.fetchall():
            in_flight.append({
                "task_id": r[0],
                "title": r[1],
                "role": r[2],
                "product_id": r[3],
                "workspace_id": r[4],
                "status": r[5],
                "locked_by": r[6],
                "started_at": r[7],
                "capabilities": json.loads(r[8]) if r[8] else [],
                "retry_count": r[9],
                "created_at": r[11],
            })

        # Pending queue items
        cur_pending = conn.execute(
            """
            SELECT task_id, title, role, product_id, workspace_id, status, dependencies, retry_count, created_at
            FROM tasks
            WHERE locked_by IS NULL AND status IN ('pending', 'queued', 'retrying')
            ORDER BY created_at ASC LIMIT 20
            """
        )
        pending_tasks = []
        for r in cur_pending.fetchall():
            deps = json.loads(r[6]) if r[6] else []
            blocked_reason = None
            if deps:
                # Check dependencies status
                placeholders = ",".join("?" for _ in deps)
                cur_deps = conn.execute(f"SELECT task_id, status FROM tasks WHERE task_id IN ({placeholders})", tuple(deps))
                unmet = [dr[0] for dr in cur_deps.fetchall() if dr[1] != "succeeded"]
                if unmet:
                    blocked_reason = f"Waiting on uncompleted dependencies: {', '.join(unmet)}"

            pending_tasks.append({
                "task_id": r[0],
                "title": r[1],
                "role": r[2],
                "product_id": r[3],
                "workspace_id": r[4],
                "status": r[5],
                "dependencies": deps,
                "blocked_reason": blocked_reason,
                "retry_count": r[7],
                "created_at": r[8],
            })

        return {
            "status": "succeeded",
            "timestamp": datetime.now(UTC).isoformat(),
            "queue_depth": queue_depth,
            "status_breakdown": status_counts,
            "in_flight_tasks": in_flight,
            "pending_queue": pending_tasks,
        }

    def get_task_details(self, task_id: str) -> dict[str, Any] | None:
        """Retrieves full details for a single task including execution history and provenance."""
        conn = self.db._conn
        cur = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
        row = cur.fetchone()
        if not row:
            return None

        # Fetch execution history
        cur_hist = conn.execute("SELECT * FROM execution_history WHERE task_id = ? ORDER BY id ASC", (task_id,))
        history = []
        for h in cur_hist.fetchall():
            history.append({
                "agent_id": h["agent_id"],
                "status": h["status"],
                "retry_count": h["retry_count"],
                "start_time": h["start_time"],
                "end_time": h["end_time"],
                "result_summary": h["result_summary"],
                "error": h["error"],
            })

        # Fetch audit events for this task
        cur_audit = conn.execute("SELECT timestamp, actor_id, action, result, capability, metadata FROM audit_log WHERE task_id = ? ORDER BY id ASC", (task_id,))
        audit_events = []
        for a in cur_audit.fetchall():
            audit_events.append({
                "timestamp": a[0],
                "actor_id": a[1],
                "action": a[2],
                "result": a[3],
                "capability": a[4],
            })

        payload = json.loads(row["payload"]) if row["payload"] else {}
        return {
            "task_id": row["task_id"],
            "title": row["title"],
            "role": row["role"],
            "product_id": row["product_id"] if "product_id" in row.keys() else None,
            "workspace_id": row["workspace_id"] if "workspace_id" in row.keys() else None,
            "status": row["status"],
            "requested_capabilities": json.loads(row["requested_capabilities"]) if row["requested_capabilities"] else [],
            "dependencies": json.loads(row["dependencies"]) if row["dependencies"] else [],
            "retry_count": row["retry_count"],
            "max_retries": row["max_retries"],
            "locked_by": row["locked_by"],
            "locked_at": row["locked_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "error": row["error"],
            "result_summary": row["result_summary"],
            "provenance": payload.get("provenance", "manual"),
            "opportunity_id": payload.get("opportunity_id"),
            "execution_history": history,
            "audit_events": audit_events,
        }

    def get_recent_events(self, limit: int = 25) -> list[dict[str, Any]]:
        """Retrieves chronological audit trail of agent and operator actions."""
        conn = self.db._conn
        cur = conn.execute(
            """
            SELECT id, timestamp, actor_id, action, result, capability, task_id, metadata
            FROM audit_log
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        )
        events = []
        for r in cur.fetchall():
            meta = json.loads(r[7]) if r[7] else {}
            events.append({
                "id": r[0],
                "timestamp": r[1],
                "actor_id": r[2],
                "action": r[3],
                "result": r[4],
                "capability": r[5],
                "task_id": r[6],
                "details": meta,
            })
        return events

    def get_operator_summary(self, product_id: str | None = None) -> dict[str, Any]:
        """Synthesizes operator cycles, discovered opportunities, decisions, and outcomes."""
        conn = self.db._conn

        # Opportunity breakdown
        opp_query = "SELECT status, COUNT(*) FROM opportunities"
        params: list[Any] = []
        if product_id:
            opp_query += " WHERE product_id = ?"
            params.append(product_id)
        opp_query += " GROUP BY status"
        cur_opp = conn.execute(opp_query, tuple(params))
        opp_counts = {r[0]: r[1] for r in cur_opp.fetchall()}

        # Discovered opportunities
        cur_recent_opps = conn.execute(
            """
            SELECT opportunity_id, product_id, type, title, confidence, impact, urgency, priority_score, status, rejection_reason
            FROM opportunities
            """ + (" WHERE product_id = ?" if product_id else "") +
            " ORDER BY created_at DESC LIMIT 10",
            (product_id,) if product_id else (),
        )
        recent_opportunities = []
        for r in cur_recent_opps.fetchall():
            recent_opportunities.append({
                "opportunity_id": r[0],
                "product_id": r[1],
                "type": r[2],
                "title": r[3],
                "score": r[7],
                "status": r[8],
                "rejection_reason": r[9],
            })

        # Recent operator cycles
        cycle_query = "SELECT cycle_id, product_id, workspace_id, status, opportunities_detected, opportunities_qualified, tasks_generated, summary, timestamp FROM operator_cycles"
        cycle_params: list[Any] = []
        if product_id:
            cycle_query += " WHERE product_id = ?"
            cycle_params.append(product_id)
        cycle_query += " ORDER BY timestamp DESC LIMIT 5"
        cur_cycles = conn.execute(cycle_query, tuple(cycle_params))
        recent_cycles = []
        for r in cur_cycles.fetchall():
            tasks = json.loads(r[6]) if r[6] else []
            recent_cycles.append({
                "cycle_id": r[0],
                "product_id": r[1],
                "workspace_id": r[2],
                "status": r[3],
                "detected": r[4],
                "qualified": r[5],
                "tasks_generated": tasks,
                "summary": r[7],
                "timestamp": r[8],
            })

        return {
            "status": "succeeded",
            "product_id": product_id or "all",
            "opportunity_counts": opp_counts,
            "recent_opportunities": recent_opportunities,
            "recent_cycles": recent_cycles,
        }

    def get_deployment_status(self) -> dict[str, Any]:
        """Returns the latest controlled deployment record and verification telemetry."""
        conn = self.db._conn
        cur = conn.execute("SELECT * FROM deployments ORDER BY created_at DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            return {"status": "none", "message": "No deployments recorded"}

        health = json.loads(row["health_check_result"]) if row["health_check_result"] else {}
        return {
            "status": "succeeded",
            "deployment_id": row["deployment_id"],
            "commit_sha": row["commit_sha"],
            "environment": row["environment"],
            "deployment_status": row["status"],
            "previous_commit_sha": row["previous_commit_sha"],
            "health_check": health,
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
