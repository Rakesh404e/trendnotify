"""Autonomous Product Operator module package exports."""

from orchestrator.operator.budget import DuplicateDetector, OperatorBudget
from orchestrator.operator.models import (
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    OperatorCycleResult,
    ProductObservation,
)
from orchestrator.operator.observation import (
    ObserverRegistry,
    PlatformProductObserver,
    ProductObserver,
)
from orchestrator.operator.opportunity import OpportunityGenerator
from orchestrator.operator.prioritization import PrioritizationResult, Prioritizer
from orchestrator.operator.research import AutonomousResearcher
from orchestrator.operator.service import AutonomousProductOperator
from orchestrator.operator.sqlite import (
    SQLiteOperatorCycleRepository,
    SQLiteOpportunityRepository,
)
from orchestrator.operator.task_generator import AutonomousTaskGenerator
from orchestrator.operator.verification import PostDeploymentVerifier

__all__ = [
    "AutonomousProductOperator",
    "AutonomousResearcher",
    "AutonomousTaskGenerator",
    "DuplicateDetector",
    "ObserverRegistry",
    "OperatorBudget",
    "OperatorCycleResult",
    "Opportunity",
    "OpportunityGenerator",
    "OpportunityStatus",
    "OpportunityType",
    "PlatformProductObserver",
    "PostDeploymentVerifier",
    "PrioritizationResult",
    "Prioritizer",
    "ProductObservation",
    "ProductObserver",
    "SQLiteOperatorCycleRepository",
    "SQLiteOpportunityRepository",
]
