"""Phase 15: Autonomous Execution and Continuous Improvement subsystem."""

from __future__ import annotations

from orchestrator.execution.learning import ContinuousImprovementEngine
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.measurement import ProductMeasurementEngine
from orchestrator.execution.models import (
    AutonomousMode,
    ExecutionBudget,
    ExecutionPhase,
    ExecutionState,
    FailedStrategyRecord,
    ImprovementFinding,
    ProductMeasurement,
    ReviewEvaluation,
)
from orchestrator.execution.reviewer import AutonomousReviewer
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository

__all__ = [
    "AutonomousExecutionManager",
    "AutonomousMode",
    "AutonomousReviewer",
    "ContinuousImprovementEngine",
    "ExecutionBudget",
    "ExecutionPhase",
    "ExecutionState",
    "FailedStrategyRecord",
    "ImprovementFinding",
    "ProductMeasurement",
    "ProductMeasurementEngine",
    "ReviewEvaluation",
    "SQLiteExecutionStateRepository",
]
