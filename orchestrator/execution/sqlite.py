"""SQLite persistence for ExecutionState, Measurements, Findings, and Failed Strategies."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
from typing import Any

from orchestrator.execution.models import (
    ExecutionPhase,
    ExecutionState,
    FailedStrategyRecord,
    ImprovementFinding,
    ProductMeasurement,
    ReviewEvaluation,
)
from orchestrator.persistence.sqlite import SQLiteDatabase


class SQLiteExecutionStateRepository:
    """Repository for managing autonomous execution states and learning artifacts."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self._init_tables()

    def _init_tables(self) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS product_execution_states (
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    state_id TEXT NOT NULL,
                    objective_json TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    active_opportunities_json TEXT NOT NULL,
                    completed_work_json TEXT NOT NULL,
                    blocked_work_json TEXT NOT NULL,
                    recent_failures_json TEXT NOT NULL,
                    deployed_version TEXT,
                    verification_results_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    acquired_skills_json TEXT NOT NULL,
                    relevant_knowledge_json TEXT NOT NULL,
                    recent_decisions_json TEXT NOT NULL,
                    next_planned_actions_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (product_id, workspace_id)
                );
                """
            )
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS product_measurements (
                    measurement_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    task_success_rate REAL NOT NULL,
                    test_pass_rate REAL NOT NULL,
                    deployment_healthy INTEGER NOT NULL,
                    runtime_healthy INTEGER NOT NULL,
                    performance_metrics_json TEXT NOT NULL,
                    criteria_evaluations_json TEXT NOT NULL,
                    custom_metrics_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS improvement_findings (
                    finding_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    actionable_recommendation TEXT NOT NULL,
                    promoted_to_knowledge INTEGER NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS failed_strategies (
                    strategy_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    approach TEXT NOT NULL,
                    failure_reason TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    error_class TEXT NOT NULL,
                    remediation_attempted TEXT,
                    timestamp TEXT NOT NULL
                );
                """
            )
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS review_evaluations (
                    review_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    objective_aligned INTEGER NOT NULL,
                    implementation_verified INTEGER NOT NULL,
                    qa_passed INTEGER NOT NULL,
                    security_passed INTEGER NOT NULL,
                    scope_compliant INTEGER NOT NULL,
                    deployment_ready INTEGER NOT NULL,
                    findings_json TEXT NOT NULL,
                    recommendation TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )

    # 1. ExecutionState methods
    def save_execution_state(self, state: ExecutionState) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO product_execution_states (
                    product_id, workspace_id, state_id, objective_json, phase, mode,
                    active_opportunities_json, completed_work_json, blocked_work_json,
                    recent_failures_json, deployed_version, verification_results_json,
                    metrics_json, acquired_skills_json, relevant_knowledge_json,
                    recent_decisions_json, next_planned_actions_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id, workspace_id) DO UPDATE SET
                    state_id = excluded.state_id,
                    objective_json = excluded.objective_json,
                    phase = excluded.phase,
                    mode = excluded.mode,
                    active_opportunities_json = excluded.active_opportunities_json,
                    completed_work_json = excluded.completed_work_json,
                    blocked_work_json = excluded.blocked_work_json,
                    recent_failures_json = excluded.recent_failures_json,
                    deployed_version = excluded.deployed_version,
                    verification_results_json = excluded.verification_results_json,
                    metrics_json = excluded.metrics_json,
                    acquired_skills_json = excluded.acquired_skills_json,
                    relevant_knowledge_json = excluded.relevant_knowledge_json,
                    recent_decisions_json = excluded.recent_decisions_json,
                    next_planned_actions_json = excluded.next_planned_actions_json,
                    updated_at = excluded.updated_at;
                """,
                (
                    state.product_id,
                    state.workspace_id,
                    state.state_id,
                    json.dumps(state.objective.to_dict()),
                    state.phase.value,
                    state.mode.value,
                    json.dumps(list(state.active_opportunities)),
                    json.dumps(list(state.completed_work)),
                    json.dumps(list(state.blocked_work)),
                    json.dumps(list(state.recent_failures)),
                    state.deployed_version,
                    json.dumps(list(state.verification_results)),
                    json.dumps(dict(state.metrics)),
                    json.dumps(list(state.acquired_skills)),
                    json.dumps(list(state.relevant_knowledge)),
                    json.dumps(list(state.recent_decisions)),
                    json.dumps(list(state.next_planned_actions)),
                    state.created_at.isoformat(),
                    state.updated_at.isoformat(),
                ),
            )

    def get_execution_state(self, product_id: str, workspace_id: str = "default") -> ExecutionState | None:
        cursor = self.db._conn.execute(
            """
            SELECT product_id, workspace_id, state_id, objective_json, phase, mode,
                   active_opportunities_json, completed_work_json, blocked_work_json,
                   recent_failures_json, deployed_version, verification_results_json,
                   metrics_json, acquired_skills_json, relevant_knowledge_json,
                   recent_decisions_json, next_planned_actions_json, created_at, updated_at
            FROM product_execution_states
            WHERE product_id = ? AND workspace_id = ?;
            """,
            (product_id, workspace_id),
        )
        row = cursor.fetchone()
        if not row:
            return None

        data = {
            "product_id": row[0],
            "workspace_id": row[1],
            "state_id": row[2],
            "objective": json.loads(row[3]),
            "phase": row[4],
            "mode": row[5],
            "active_opportunities": json.loads(row[6]),
            "completed_work": json.loads(row[7]),
            "blocked_work": json.loads(row[8]),
            "recent_failures": json.loads(row[9]),
            "deployed_version": row[10],
            "verification_results": json.loads(row[11]),
            "metrics": json.loads(row[12]),
            "acquired_skills": json.loads(row[13]),
            "relevant_knowledge": json.loads(row[14]),
            "recent_decisions": json.loads(row[15]),
            "next_planned_actions": json.loads(row[16]),
            "created_at": row[17],
            "updated_at": row[18],
        }
        return ExecutionState.from_dict(data)

    # 2. ProductMeasurement methods
    def save_measurement(self, measurement: ProductMeasurement) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO product_measurements (
                    measurement_id, product_id, workspace_id, task_success_rate,
                    test_pass_rate, deployment_healthy, runtime_healthy,
                    performance_metrics_json, criteria_evaluations_json,
                    custom_metrics_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(measurement_id) DO NOTHING;
                """,
                (
                    measurement.measurement_id,
                    measurement.product_id,
                    measurement.workspace_id,
                    measurement.task_success_rate,
                    measurement.test_pass_rate,
                    1 if measurement.deployment_healthy else 0,
                    1 if measurement.runtime_healthy else 0,
                    json.dumps(dict(measurement.performance_metrics)),
                    json.dumps(dict(measurement.criteria_evaluations)),
                    json.dumps(dict(measurement.custom_metrics)),
                    measurement.timestamp.isoformat(),
                ),
            )

    def list_measurements(self, product_id: str, workspace_id: str = "default", limit: int = 10) -> list[ProductMeasurement]:
        cursor = self.db._conn.execute(
            """
            SELECT measurement_id, product_id, workspace_id, task_success_rate,
                   test_pass_rate, deployment_healthy, runtime_healthy,
                   performance_metrics_json, criteria_evaluations_json,
                   custom_metrics_json, timestamp
            FROM product_measurements
            WHERE product_id = ? AND workspace_id = ?
            ORDER BY timestamp DESC
            LIMIT ?;
            """,
            (product_id, workspace_id, limit),
        )
        results: list[ProductMeasurement] = []
        for r in cursor.fetchall():
            results.append(
                ProductMeasurement.from_dict({
                    "measurement_id": r[0],
                    "product_id": r[1],
                    "workspace_id": r[2],
                    "task_success_rate": r[3],
                    "test_pass_rate": r[4],
                    "deployment_healthy": bool(r[5]),
                    "runtime_healthy": bool(r[6]),
                    "performance_metrics": json.loads(r[7]),
                    "criteria_evaluations": json.loads(r[8]),
                    "custom_metrics": json.loads(r[9]),
                    "timestamp": r[10],
                })
            )
        return results

    # 3. ImprovementFinding methods
    def save_finding(self, finding: ImprovementFinding) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO improvement_findings (
                    finding_id, product_id, workspace_id, category, title,
                    description, evidence_json, actionable_recommendation,
                    promoted_to_knowledge, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(finding_id) DO UPDATE SET
                    promoted_to_knowledge = excluded.promoted_to_knowledge;
                """,
                (
                    finding.finding_id,
                    finding.product_id,
                    finding.workspace_id,
                    finding.category,
                    finding.title,
                    finding.description,
                    json.dumps(list(finding.evidence)),
                    finding.actionable_recommendation,
                    1 if finding.promoted_to_knowledge else 0,
                    finding.timestamp.isoformat(),
                ),
            )

    def list_findings(self, product_id: str, workspace_id: str = "default", limit: int = 10) -> list[ImprovementFinding]:
        cursor = self.db._conn.execute(
            """
            SELECT finding_id, product_id, workspace_id, category, title,
                   description, evidence_json, actionable_recommendation,
                   promoted_to_knowledge, timestamp
            FROM improvement_findings
            WHERE product_id = ? AND workspace_id = ?
            ORDER BY timestamp DESC
            LIMIT ?;
            """,
            (product_id, workspace_id, limit),
        )
        results: list[ImprovementFinding] = []
        for r in cursor.fetchall():
            results.append(
                ImprovementFinding.from_dict({
                    "finding_id": r[0],
                    "product_id": r[1],
                    "workspace_id": r[2],
                    "category": r[3],
                    "title": r[4],
                    "description": r[5],
                    "evidence": json.loads(r[6]),
                    "actionable_recommendation": r[7],
                    "promoted_to_knowledge": bool(r[8]),
                    "timestamp": r[9],
                })
            )
        return results

    # 4. FailedStrategyRecord methods
    def record_failed_strategy(self, record: FailedStrategyRecord) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO failed_strategies (
                    strategy_id, product_id, task_type, approach,
                    failure_reason, stage, error_class, remediation_attempted, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(strategy_id) DO NOTHING;
                """,
                (
                    record.strategy_id,
                    record.product_id,
                    record.task_type,
                    record.approach,
                    record.failure_reason,
                    record.stage,
                    record.error_class,
                    record.remediation_attempted,
                    record.timestamp.isoformat(),
                ),
            )

    def is_failed_strategy(self, product_id: str, approach: str) -> bool:
        cursor = self.db._conn.execute(
            """
            SELECT 1 FROM failed_strategies
            WHERE product_id = ? AND approach = ?
            LIMIT 1;
            """,
            (product_id, approach),
        )
        return cursor.fetchone() is not None

    def list_failed_strategies(self, product_id: str, limit: int = 10) -> list[FailedStrategyRecord]:
        cursor = self.db._conn.execute(
            """
            SELECT strategy_id, product_id, task_type, approach,
                   failure_reason, stage, error_class, remediation_attempted, timestamp
            FROM failed_strategies
            WHERE product_id = ?
            ORDER BY timestamp DESC
            LIMIT ?;
            """,
            (product_id, limit),
        )
        results: list[FailedStrategyRecord] = []
        for r in cursor.fetchall():
            results.append(
                FailedStrategyRecord.from_dict({
                    "strategy_id": r[0],
                    "product_id": r[1],
                    "task_type": r[2],
                    "approach": r[3],
                    "failure_reason": r[4],
                    "stage": r[5],
                    "error_class": r[6],
                    "remediation_attempted": r[7],
                    "timestamp": r[8],
                })
            )
        return results

    # 5. ReviewEvaluation methods
    def save_review(self, review: ReviewEvaluation) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO review_evaluations (
                    review_id, product_id, workspace_id, objective_aligned,
                    implementation_verified, qa_passed, security_passed,
                    scope_compliant, deployment_ready, findings_json,
                    recommendation, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(review_id) DO NOTHING;
                """,
                (
                    review.review_id,
                    review.product_id,
                    review.workspace_id,
                    1 if review.objective_aligned else 0,
                    1 if review.implementation_verified else 0,
                    1 if review.qa_passed else 0,
                    1 if review.security_passed else 0,
                    1 if review.scope_compliant else 0,
                    1 if review.deployment_ready else 0,
                    json.dumps(list(review.findings)),
                    review.recommendation,
                    review.timestamp.isoformat(),
                ),
            )

    def get_review(self, review_id: str) -> ReviewEvaluation | None:
        cursor = self.db._conn.execute(
            """
            SELECT review_id, product_id, workspace_id, objective_aligned,
                   implementation_verified, qa_passed, security_passed,
                   scope_compliant, deployment_ready, findings_json,
                   recommendation, timestamp
            FROM review_evaluations
            WHERE review_id = ?;
            """,
            (review_id,),
        )
        r = cursor.fetchone()
        if not r:
            return None
        return ReviewEvaluation.from_dict({
            "review_id": r[0],
            "product_id": r[1],
            "workspace_id": r[2],
            "objective_aligned": bool(r[3]),
            "implementation_verified": bool(r[4]),
            "qa_passed": bool(r[5]),
            "security_passed": bool(r[6]),
            "scope_compliant": bool(r[7]),
            "deployment_ready": bool(r[8]),
            "findings": json.loads(r[9]),
            "recommendation": r[10],
            "timestamp": r[11],
        })
