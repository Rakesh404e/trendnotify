"""Local CLI command for querying operational health, telemetry, and control state."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

from orchestrator.persistence.sqlite import (
    SQLiteControlStateRepository,
    SQLiteDatabase,
    SQLiteOperationalMetricsRepository,
    SQLiteSourceControlRepository,
    SQLiteTopicFilterRepository,
)


def render_status_summary(db_path: str, as_json: bool = False) -> str:
    p = Path(db_path)
    if not p.exists():
        data = {
            "status": "NOT_INITIALIZED",
            "db_path": db_path,
            "message": "Database file does not exist yet. Run service daemon first.",
        }
        return json.dumps(data, indent=2) if as_json else f"Status: NOT_INITIALIZED\nDB Path: {db_path}\nMessage: Database file does not exist yet."

    db = SQLiteDatabase(db_path)
    metrics_repo = SQLiteOperationalMetricsRepository(db)
    control_repo = SQLiteControlStateRepository(db)
    source_repo = SQLiteSourceControlRepository(db)
    filter_repo = SQLiteTopicFilterRepository(db)

    latest_snapshot = metrics_repo.get_latest_snapshot()
    runtime_mode = control_repo.get_runtime_state()
    source_ctrls = source_repo.list_source_controls()
    topic_filter = filter_repo.get_filter().to_dict()

    integrity_status = "UNKNOWN"
    total_tasks = 0
    pending_tasks = 0
    total_items = 0
    total_signals = 0
    total_notifications = 0

    try:
        row = db._conn.execute("PRAGMA integrity_check").fetchone()
        integrity_status = row[0] if row else "unknown"

        total_tasks = db._conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        pending_tasks = db._conn.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('pending', 'queued')").fetchone()[0]
        total_items = db._conn.execute("SELECT COUNT(*) FROM ingested_items").fetchone()[0]
        total_signals = db._conn.execute("SELECT COUNT(*) FROM trend_signals").fetchone()[0]
        total_notifications = db._conn.execute("SELECT COUNT(*) FROM notification_history").fetchone()[0]
    except Exception as err:
        integrity_status = f"ERROR: {err}"

    if as_json:
        result = {
            "status": latest_snapshot.get("status", "healthy") if latest_snapshot else ("healthy" if integrity_status == "ok" else "unhealthy"),
            "runtime_mode": runtime_mode,
            "database": {
                "path": db_path,
                "integrity": integrity_status,
                "size_bytes": p.stat().st_size,
            },
            "control": {
                "runtime_state": runtime_mode,
                "source_controls": source_ctrls,
                "topic_filter": topic_filter,
            },
            "counts": {
                "tasks_total": total_tasks,
                "tasks_pending": pending_tasks,
                "items_ingested": total_items,
                "trend_signals": total_signals,
                "notifications_sent": total_notifications,
            },
            "latest_snapshot": latest_snapshot,
        }
        return json.dumps(result, indent=2)

    lines = [
        "=" * 64,
        "          TrendNotify Operational Health & Telemetry",
        "=" * 64,
    ]
    status_str = latest_snapshot.get("status", "healthy").upper() if latest_snapshot else ("HEALTHY" if integrity_status == "ok" else "UNHEALTHY")
    lines.append(f"Service Status     : {status_str}")
    lines.append(f"Control State      : {runtime_mode.upper()}")
    if latest_snapshot:
        uptime = latest_snapshot.get("uptime_seconds", 0)
        started = latest_snapshot.get("started_at", "unknown")
        lines.append(f"Uptime             : {int(uptime)}s (started {started})")
        lines.append(f"Worker Status      : {latest_snapshot.get('worker_status', 'unknown').upper()}")
        lines.append(f"Delivery Loop      : {latest_snapshot.get('delivery_loop_status', 'unknown').upper()}")
    lines.append(f"Database Integrity : {integrity_status.upper()} ({p.stat().st_size // 1024} KB)")

    lines.append("\n--- Tasks & Execution ---")
    lines.append(f"Queue Depth        : {pending_tasks} pending / {total_tasks} total tasks")

    lines.append("\n--- Ingestion & Trends ---")
    lines.append(f"Ingested Items     : {total_items}")
    lines.append(f"Trend Signals      : {total_signals}")
    if latest_snapshot and latest_snapshot.get("source_health"):
        lines.append("Sources:")
        for src, info in latest_snapshot["source_health"].items():
            ctrl = source_ctrls.get(src, {})
            pause_tag = " [PAUSED]" if ctrl.get("is_paused") else ""
            lines.append(f"  - {src:<15}: {info.get('status', 'ok')}{pause_tag} (interval: {info.get('current_interval', 0)}s, empty: {info.get('consecutive_empty', 0)})")

    lines.append("\n--- Topic Filter & Intelligence ---")
    lines.append(f"Allowed Keywords   : {', '.join(topic_filter.get('allowed_keywords', [])) or 'None (All Allowed)'}")
    lines.append(f"Blocked Keywords   : {', '.join(topic_filter.get('blocked_keywords', [])) or 'None'}")
    lines.append(f"Min Score Threshold: {topic_filter.get('min_score', 1.5)}")
    lines.append(f"Notification Thresh: {topic_filter.get('notification_threshold', 2.0)}")

    lines.append("\n--- Notifications ---")
    lines.append(f"Dispatched Alerts  : {total_notifications}")
    lines.append("=" * 64)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="TrendNotify Operational Health & Telemetry")
    parser.add_argument("--json", action="store_true", help="Output telemetry in JSON format")
    parser.add_argument("--db", type=str, default="/home/ssm-user/trendnotify/data/trendnotify.db", help="Path to SQLite database")
    args = parser.parse_args()

    output = render_status_summary(args.db, as_json=args.json)
    print(output)


if __name__ == "__main__":
    main()
