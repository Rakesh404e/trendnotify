"""Foundational specialist agents returning controlled not-implemented results."""

from __future__ import annotations

import logging
from typing import Any

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.task import Task, TaskResult

logger = logging.getLogger(__name__)


class SpecialistStubAgent:
    """Foundational agent handler returning controlled, non-fake results for Phase 5."""

    def __init__(self, role: AgentRole) -> None:
        self.role = role

    def handle(self, task: Task) -> TaskResult:
        logger.info("SpecialistStubAgent (%s) received task: %s", self.role, task.title)
        return TaskResult.failed(
            f"Specialist agent role '{self.role.value}' execution is not implemented in Phase 5",
            role=self.role.value,
            error="not_implemented",
            task_id=task.task_id,
        )


def register_foundation_specialists(registry: Any, coordinator: Any = None) -> None:
    """Register descriptors and stub handlers for all non-research specialist roles."""
    specialists = [
        (AgentRole.DEVELOPER, frozenset({"github.read", "github.create_branch", "github.create_pr"}), "developer-agent", "Developer Specialist"),
        (AgentRole.QA, frozenset({"github.read"}), "qa-agent", "QA Specialist"),
        (AgentRole.SECURITY, frozenset({"aws.read", "secrets.read"}), "security-agent", "Security Specialist"),
        (AgentRole.UI_UX, frozenset(), "ui-ux-agent", "UI/UX Specialist"),
        (AgentRole.DEVOPS, frozenset({"aws.read", "aws.deploy", "docker.manage"}), "devops-agent", "DevOps Specialist"),
        (AgentRole.GROWTH, frozenset(), "growth-agent", "Growth Specialist"),
        (AgentRole.PAYMENTS, frozenset({"payments.manage"}), "payments-agent", "Payments Specialist"),
        (AgentRole.SOCIAL, frozenset({"social.draft", "social.publish"}), "social-agent", "Social Specialist"),
    ]

    for role, capabilities, agent_id, display_name in specialists:
        try:
            descriptor = AgentDescriptor(
                agent_id=agent_id,
                role=role,
                capabilities=capabilities,
                display_name=display_name,
            )
            handler = SpecialistStubAgent(role=role)
            registry.register(descriptor, handler)
        except ValueError:
            pass
