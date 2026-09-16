"""Generic workflow definitions, steps, triggers, and runs for the platform."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from orchestrator.core.agent import AgentRole
from orchestrator.security.capabilities import Capability


class WorkflowTriggerType(str, Enum):
    MANUAL = "manual"
    SCHEDULE = "schedule"
    EVENT = "event"


@dataclass(frozen=True, slots=True)
class WorkflowTrigger:
    trigger_type: WorkflowTriggerType
    config: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkflowStep:
    """A single step in a platform workflow graph."""

    step_id: str
    name: str
    agent_role: AgentRole
    capability: Capability
    inputs: Mapping[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "inputs", MappingProxyType(dict(self.inputs)))


@dataclass(frozen=True, slots=True)
class WorkflowDefinition:
    """Declarative workflow specification associated with a product."""

    workflow_id: str
    product_id: str
    name: str
    description: str = ""
    steps: tuple[WorkflowStep, ...] = ()
    trigger: WorkflowTrigger | None = None


@dataclass(frozen=True, slots=True)
class WorkflowRun:
    """Instance of an executed workflow."""

    run_id: str
    workflow_id: str
    product_id: str
    status: str  # "pending", "running", "completed", "failed"
    plan_id: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
