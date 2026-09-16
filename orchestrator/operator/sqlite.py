"""SQLite repositories for Opportunities and Operator Cycles."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
from typing import Any

from orchestrator.operator.models import (
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    OperatorCycleResult,
    ProductObservation,
)
from orchestrator.persistence.sqlite import SQLiteDatabase


class SQLiteOpportunityRepository:
    """Persistent storage for discovered and evaluated opportunities."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self._init_tables()

    def _init_tables(self) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS opportunities (
                    opportunity_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    source TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    impact REAL NOT NULL,
                    urgency REAL NOT NULL,
                    effort_estimate TEXT NOT NULL,
                    risk REAL NOT NULL,
                    status TEXT NOT NULL,
                    priority_score REAL NOT NULL,
                    rejection_reason TEXT,
                    converted_task_id TEXT,
                    metadata TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def save_opportunity(self, opp: Opportunity) -> None:
        evidence_json = json.dumps(list(opp.evidence))
        metadata_json = json.dumps(dict(opp.metadata))

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO opportunities (
                    opportunity_id, product_id, workspace_id, type, title, description,
                    evidence, source, confidence, impact, urgency, effort_estimate,
                    risk, status, priority_score, rejection_reason, converted_task_id,
                    metadata, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(opportunity_id) DO UPDATE SET
                    title = excluded.title,
                    description = excluded.description,
                    evidence = excluded.evidence,
                    confidence = excluded.confidence,
                    impact = excluded.impact,
                    urgency = excluded.urgency,
                    effort_estimate = excluded.effort_estimate,
                    risk = excluded.risk,
                    status = excluded.status,
                    priority_score = excluded.priority_score,
                    rejection_reason = excluded.rejection_reason,
                    converted_task_id = excluded.converted_task_id,
                    metadata = excluded.metadata,
                    updated_at = excluded.updated_at;
                """,
                (
                    opp.opportunity_id,
                    opp.product_id,
                    opp.workspace_id,
                    opp.type.value,
                    opp.title,
                    opp.description,
                    evidence_json,
                    opp.source,
                    opp.confidence,
                    opp.impact,
                    opp.urgency,
                    opp.effort_estimate,
                    opp.risk,
                    opp.status.value,
                    opp.priority_score,
                    opp.rejection_reason,
                    opp.converted_task_id,
                    metadata_json,
                    opp.created_at.isoformat(),
                    opp.updated_at.isoformat(),
                ),
            )

    def get_opportunity(self, opportunity_id: str) -> Opportunity | None:
        cur = self.db._conn.execute("SELECT * FROM opportunities WHERE opportunity_id = ?", (opportunity_id,))
        row = cur.fetchone()
        return self._row_to_opp(row) if row else None

    def list_opportunities(
        self,
        product_id: str | None = None,
        status: OpportunityStatus | None = None,
    ) -> tuple[Opportunity, ...]:
        query = "SELECT * FROM opportunities WHERE 1=1"
        params: list[Any] = []
        if product_id:
            query += " AND product_id = ?"
            params.append(product_id)
        if status:
            query += " AND status = ?"
            params.append(status.value)
        query += " ORDER BY priority_score DESC, created_at DESC"
        cur = self.db._conn.execute(query, tuple(params))
        return tuple(self._row_to_opp(row) for row in cur.fetchall())

    def _row_to_opp(self, row: sqlite3.Row) -> Opportunity:
        return Opportunity(
            opportunity_id=row["opportunity_id"],
            product_id=row["product_id"],
            workspace_id=row["workspace_id"],
            type=OpportunityType(row["type"]),
            title=row["title"],
            description=row["description"],
            evidence=tuple(json.loads(row["evidence"])),
            source=row["source"],
            confidence=row["confidence"],
            impact=row["impact"],
            urgency=row["urgency"],
            effort_estimate=row["effort_estimate"],
            risk=row["risk"],
            status=OpportunityStatus(row["status"]),
            priority_score=row["priority_score"],
            rejection_reason=row["rejection_reason"],
            converted_task_id=row["converted_task_id"],
            metadata=json.loads(row["metadata"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )


class SQLiteOperatorCycleRepository:
    """Persistent telemetry for autonomous product operating cycles."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self._init_tables()

    def _init_tables(self) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS operator_cycles (
                    cycle_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    opportunities_detected INTEGER NOT NULL,
                    opportunities_qualified INTEGER NOT NULL,
                    tasks_generated TEXT NOT NULL,
                    summary TEXT,
                    error TEXT,
                    metadata TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )

    def save_cycle(self, result: OperatorCycleResult) -> None:
        tasks_json = json.dumps(list(result.tasks_generated))
        meta_json = json.dumps(dict(result.metadata))

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO operator_cycles (
                    cycle_id, product_id, workspace_id, status,
                    opportunities_detected, opportunities_qualified,
                    tasks_generated, summary, error, metadata, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.cycle_id,
                    result.product_id,
                    result.workspace_id,
                    result.status,
                    result.opportunities_detected,
                    result.opportunities_qualified,
                    tasks_json,
                    result.summary,
                    result.error,
                    meta_json,
                    result.timestamp.isoformat(),
                ),
            )

    def list_cycles(self, product_id: str | None = None, limit: int = 50) -> tuple[OperatorCycleResult, ...]:
        query = "SELECT * FROM operator_cycles WHERE 1=1"
        params: list[Any] = []
        if product_id:
            query += " AND product_id = ?"
            params.append(product_id)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        cur = self.db._conn.execute(query, tuple(params))
        results: list[OperatorCycleResult] = []
        for row in cur.fetchall():
            results.append(
                OperatorCycleResult(
                    cycle_id=row["cycle_id"],
                    product_id=row["product_id"],
                    workspace_id=row["workspace_id"],
                    status=row["status"],
                    opportunities_detected=row["opportunities_detected"],
                    opportunities_qualified=row["opportunities_qualified"],
                    tasks_generated=tuple(json.loads(row["tasks_generated"])),
                    summary=row["summary"] or "",
                    error=row["error"],
                    metadata=json.loads(row["metadata"]),
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                )
            )
        return tuple(results)
