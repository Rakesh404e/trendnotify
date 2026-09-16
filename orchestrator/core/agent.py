"""Agent abstraction and descriptor declarations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from orchestrator.core.task import Task, TaskResult


class AgentRole(StrEnum):
    ORCHESTRATOR = "orchestrator"
    RESEARCH = "research"
    DEVELOPER = "developer"
    UI_UX = "ui_ux"
    QA = "qa"
    SECURITY = "security"
    DEVOPS = "devops"
    PAYMENTS = "payments"
    GROWTH = "growth"
    SOCIAL = "social"

    # Phase 11: Control Plane Roles
    ADMIN = "admin"
    OPERATOR = "operator"
    AUDITOR = "auditor"


class AgentStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    TERMINATED = "terminated"


@dataclass(frozen=True, slots=True)
class AgentDescriptor:
    """Identity and least-privilege capability declaration for an agent."""

    agent_id: str
    role: AgentRole
    capabilities: frozenset[str] = field(default_factory=frozenset)
    display_name: str | None = None
    status: AgentStatus = AgentStatus.ACTIVE

    def __post_init__(self) -> None:
        if not self.agent_id.strip():
            raise ValueError("agent_id must not be empty")


class AgentHandler(Protocol):
    """A specialist agent implementation."""

    def handle(self, task: Task) -> TaskResult:
        """Process an assigned task without receiving raw credentials."""


class Agent(Protocol):
    """Public interface shared by specialist agents."""

    descriptor: AgentDescriptor

    def handle(self, task: Task) -> TaskResult:
        """Process one task."""
