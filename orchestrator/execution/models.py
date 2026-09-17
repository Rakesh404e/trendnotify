"""Domain models for Phase 15: Autonomous Execution, Continuous Improvement, and Product State."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.products.objective import ProductObjective


class ExecutionPhase(StrEnum):
    INIT = "init"
    OBSERVE = "observe"
    RESEARCH = "research"
    IDENTIFY_OPPORTUNITIES = "identify_opportunities"
    PLAN = "plan"
    EXECUTE = "execute"
    QA = "qa"
    SECURITY = "security"
    REVIEW = "review"
    DEPLOYMENT_GATE = "deployment_gate"
    DEPLOY = "deploy"
    VERIFY = "verify"
    MEASURE = "measure"
    LEARN = "learn"
    IDLE = "idle"
    PAUSED = "paused"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    WAITING_FOR_AUTHORIZATION = "waiting_for_authorization"


class AutonomousMode(StrEnum):
    MANUAL = "manual"            # Only execute explicitly requested work
    SUPERVISED = "supervised"    # Autonomous research/planning; approval required before high-risk execution/deployment
    AUTONOMOUS = "autonomous"    # Autonomous execution of bounded low/medium-risk work; high-risk actions remain gated


@dataclass(frozen=True, slots=True)
class ExecutionBudget:
    """Resource and cycle limits to prevent unbounded execution loops."""

    max_tasks_per_cycle: int = 5
    max_concurrent_tasks: int = 3
    max_research_calls: int = 5
    max_llm_calls: int = 20
    max_skill_acquisitions: int = 3
    max_retries_per_task: int = 2
    max_remediations: int = 2
    max_deployment_attempts: int = 2
    max_execution_time_seconds: float = 3600.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_tasks_per_cycle": self.max_tasks_per_cycle,
            "max_concurrent_tasks": self.max_concurrent_tasks,
            "max_research_calls": self.max_research_calls,
            "max_llm_calls": self.max_llm_calls,
            "max_skill_acquisitions": self.max_skill_acquisitions,
            "max_retries_per_task": self.max_retries_per_task,
            "max_remediations": self.max_remediations,
            "max_deployment_attempts": self.max_deployment_attempts,
            "max_execution_time_seconds": self.max_execution_time_seconds,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExecutionBudget:
        return cls(
            max_tasks_per_cycle=int(data.get("max_tasks_per_cycle", 5)),
            max_concurrent_tasks=int(data.get("max_concurrent_tasks", 3)),
            max_research_calls=int(data.get("max_research_calls", 5)),
            max_llm_calls=int(data.get("max_llm_calls", 20)),
            max_skill_acquisitions=int(data.get("max_skill_acquisitions", 3)),
            max_retries_per_task=int(data.get("max_retries_per_task", 2)),
            max_remediations=int(data.get("max_remediations", 2)),
            max_deployment_attempts=int(data.get("max_deployment_attempts", 2)),
            max_execution_time_seconds=float(data.get("max_execution_time_seconds", 3600.0)),
        )


@dataclass(frozen=True, slots=True)
class ReviewEvaluation:
    """Structured evaluation result of an autonomous review gate."""

    review_id: str
    product_id: str
    workspace_id: str
    objective_aligned: bool = True
    implementation_verified: bool = True
    qa_passed: bool = True
    security_passed: bool = True
    scope_compliant: bool = True
    deployment_ready: bool = True
    findings: tuple[str, ...] = ()
    recommendation: str = "approve"  # "approve", "reject", "remediate"
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": self.review_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "objective_aligned": self.objective_aligned,
            "implementation_verified": self.implementation_verified,
            "qa_passed": self.qa_passed,
            "security_passed": self.security_passed,
            "scope_compliant": self.scope_compliant,
            "deployment_ready": self.deployment_ready,
            "findings": list(self.findings),
            "recommendation": self.recommendation,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReviewEvaluation:
        return cls(
            review_id=str(data["review_id"]),
            product_id=str(data["product_id"]),
            workspace_id=str(data.get("workspace_id", "default")),
            objective_aligned=bool(data.get("objective_aligned", True)),
            implementation_verified=bool(data.get("implementation_verified", True)),
            qa_passed=bool(data.get("qa_passed", True)),
            security_passed=bool(data.get("security_passed", True)),
            scope_compliant=bool(data.get("scope_compliant", True)),
            deployment_ready=bool(data.get("deployment_ready", True)),
            findings=tuple(data.get("findings") or ()),
            recommendation=str(data.get("recommendation", "approve")),
            timestamp=datetime.fromisoformat(data["timestamp"]) if "timestamp" in data else datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class ProductMeasurement:
    """Structured product performance and operational measurement snapshot."""

    measurement_id: str
    product_id: str
    workspace_id: str
    task_success_rate: float
    test_pass_rate: float
    deployment_healthy: bool
    runtime_healthy: bool
    performance_metrics: Mapping[str, Any] = field(default_factory=dict)
    criteria_evaluations: Mapping[str, Any] = field(default_factory=dict)
    custom_metrics: Mapping[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "performance_metrics", MappingProxyType(dict(self.performance_metrics)))
        object.__setattr__(self, "criteria_evaluations", MappingProxyType(dict(self.criteria_evaluations)))
        object.__setattr__(self, "custom_metrics", MappingProxyType(dict(self.custom_metrics)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "measurement_id": self.measurement_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "task_success_rate": self.task_success_rate,
            "test_pass_rate": self.test_pass_rate,
            "deployment_healthy": self.deployment_healthy,
            "runtime_healthy": self.runtime_healthy,
            "performance_metrics": dict(self.performance_metrics),
            "criteria_evaluations": dict(self.criteria_evaluations),
            "custom_metrics": dict(self.custom_metrics),
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProductMeasurement:
        return cls(
            measurement_id=str(data["measurement_id"]),
            product_id=str(data["product_id"]),
            workspace_id=str(data.get("workspace_id", "default")),
            task_success_rate=float(data.get("task_success_rate", 0.0)),
            test_pass_rate=float(data.get("test_pass_rate", 0.0)),
            deployment_healthy=bool(data.get("deployment_healthy", True)),
            runtime_healthy=bool(data.get("runtime_healthy", True)),
            performance_metrics=data.get("performance_metrics") or {},
            criteria_evaluations=data.get("criteria_evaluations") or {},
            custom_metrics=data.get("custom_metrics") or {},
            timestamp=datetime.fromisoformat(data["timestamp"]) if "timestamp" in data else datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class ImprovementFinding:
    """Actionable insight discovered during continuous improvement analysis."""

    finding_id: str
    product_id: str
    workspace_id: str
    category: str  # "successful_procedure", "failed_approach", "reusable_skill", "doc_gap", "tech_debt", "reliability", "performance"
    title: str
    description: str
    evidence: tuple[str, ...] = ()
    actionable_recommendation: str = ""
    promoted_to_knowledge: bool = False
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "evidence": list(self.evidence),
            "actionable_recommendation": self.actionable_recommendation,
            "promoted_to_knowledge": self.promoted_to_knowledge,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImprovementFinding:
        return cls(
            finding_id=str(data["finding_id"]),
            product_id=str(data["product_id"]),
            workspace_id=str(data.get("workspace_id", "default")),
            category=str(data.get("category", "tech_debt")),
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            evidence=tuple(data.get("evidence") or ()),
            actionable_recommendation=str(data.get("actionable_recommendation", "")),
            promoted_to_knowledge=bool(data.get("promoted_to_knowledge", False)),
            timestamp=datetime.fromisoformat(data["timestamp"]) if "timestamp" in data else datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class FailedStrategyRecord:
    """Record of a failed execution strategy to prevent repeating known-failed patterns."""

    strategy_id: str
    product_id: str
    task_type: str
    approach: str
    failure_reason: str
    stage: str
    error_class: str
    remediation_attempted: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "product_id": self.product_id,
            "task_type": self.task_type,
            "approach": self.approach,
            "failure_reason": self.failure_reason,
            "stage": self.stage,
            "error_class": self.error_class,
            "remediation_attempted": self.remediation_attempted,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FailedStrategyRecord:
        return cls(
            strategy_id=str(data["strategy_id"]),
            product_id=str(data["product_id"]),
            task_type=str(data.get("task_type", "")),
            approach=str(data.get("approach", "")),
            failure_reason=str(data.get("failure_reason", "")),
            stage=str(data.get("stage", "")),
            error_class=str(data.get("error_class", "")),
            remediation_attempted=data.get("remediation_attempted"),
            timestamp=datetime.fromisoformat(data["timestamp"]) if "timestamp" in data else datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class ExecutionState:
    """Persistent representation of product execution state."""

    state_id: str
    product_id: str
    workspace_id: str
    objective: ProductObjective
    phase: ExecutionPhase = ExecutionPhase.INIT
    mode: AutonomousMode = AutonomousMode.AUTONOMOUS
    active_opportunities: tuple[str, ...] = ()
    completed_work: tuple[str, ...] = ()
    blocked_work: tuple[str, ...] = ()
    recent_failures: tuple[dict[str, Any], ...] = ()
    deployed_version: str | None = None
    verification_results: tuple[dict[str, Any], ...] = ()
    metrics: Mapping[str, Any] = field(default_factory=dict)
    acquired_skills: tuple[str, ...] = ()
    relevant_knowledge: tuple[str, ...] = ()
    recent_decisions: tuple[dict[str, Any], ...] = ()
    next_planned_actions: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    def transition(
        self,
        phase: ExecutionPhase,
        *,
        active_opportunities: tuple[str, ...] | None = None,
        completed_work: tuple[str, ...] | None = None,
        blocked_work: tuple[str, ...] | None = None,
        recent_failures: tuple[dict[str, Any], ...] | None = None,
        deployed_version: str | None = None,
        verification_results: tuple[dict[str, Any], ...] | None = None,
        metrics: Mapping[str, Any] | None = None,
        acquired_skills: tuple[str, ...] | None = None,
        relevant_knowledge: tuple[str, ...] | None = None,
        recent_decisions: tuple[dict[str, Any], ...] | None = None,
        next_planned_actions: tuple[str, ...] | None = None,
    ) -> ExecutionState:
        return ExecutionState(
            state_id=self.state_id,
            product_id=self.product_id,
            workspace_id=self.workspace_id,
            objective=self.objective,
            phase=phase,
            mode=self.mode,
            active_opportunities=self.active_opportunities if active_opportunities is None else active_opportunities,
            completed_work=self.completed_work if completed_work is None else completed_work,
            blocked_work=self.blocked_work if blocked_work is None else blocked_work,
            recent_failures=self.recent_failures if recent_failures is None else recent_failures,
            deployed_version=self.deployed_version if deployed_version is None else deployed_version,
            verification_results=self.verification_results if verification_results is None else verification_results,
            metrics=self.metrics if metrics is None else metrics,
            acquired_skills=self.acquired_skills if acquired_skills is None else acquired_skills,
            relevant_knowledge=self.relevant_knowledge if relevant_knowledge is None else relevant_knowledge,
            recent_decisions=self.recent_decisions if recent_decisions is None else recent_decisions,
            next_planned_actions=self.next_planned_actions if next_planned_actions is None else next_planned_actions,
            created_at=self.created_at,
            updated_at=datetime.now(UTC),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_id": self.state_id,
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
            "objective": self.objective.to_dict(),
            "phase": self.phase.value,
            "mode": self.mode.value,
            "active_opportunities": list(self.active_opportunities),
            "completed_work": list(self.completed_work),
            "blocked_work": list(self.blocked_work),
            "recent_failures": list(self.recent_failures),
            "deployed_version": self.deployed_version,
            "verification_results": list(self.verification_results),
            "metrics": dict(self.metrics),
            "acquired_skills": list(self.acquired_skills),
            "relevant_knowledge": list(self.relevant_knowledge),
            "recent_decisions": list(self.recent_decisions),
            "next_planned_actions": list(self.next_planned_actions),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExecutionState:
        obj_raw = data.get("objective") or {}
        objective = ProductObjective.from_dict(obj_raw) if obj_raw else ProductObjective(mission="Operate product")
        return cls(
            state_id=str(data["state_id"]),
            product_id=str(data["product_id"]),
            workspace_id=str(data.get("workspace_id", "default")),
            objective=objective,
            phase=ExecutionPhase(data.get("phase", ExecutionPhase.INIT.value)),
            mode=AutonomousMode(data.get("mode", AutonomousMode.AUTONOMOUS.value)),
            active_opportunities=tuple(data.get("active_opportunities") or ()),
            completed_work=tuple(data.get("completed_work") or ()),
            blocked_work=tuple(data.get("blocked_work") or ()),
            recent_failures=tuple(data.get("recent_failures") or ()),
            deployed_version=data.get("deployed_version"),
            verification_results=tuple(data.get("verification_results") or ()),
            metrics=data.get("metrics") or {},
            acquired_skills=tuple(data.get("acquired_skills") or ()),
            relevant_knowledge=tuple(data.get("relevant_knowledge") or ()),
            recent_decisions=tuple(data.get("recent_decisions") or ()),
            next_planned_actions=tuple(data.get("next_planned_actions") or ()),
            created_at=datetime.fromisoformat(data["created_at"]) if "created_at" in data else datetime.now(UTC),
            updated_at=datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else datetime.now(UTC),
        )
