"""Capability policy and explicit approval controls."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import uuid4

from .agent import AgentDescriptor


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class CapabilityRule:
    capability: str
    allowed_roles: frozenset[str]
    approval_required: bool = False


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    permitted: bool
    approval_required: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    approval_id: str
    agent_id: str
    capability: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    approver: str | None = None


class ApprovalStore(Protocol):
    def create(self, agent_id: str, capability: str) -> ApprovalRequest: ...
    def approve(self, approval_id: str, approver: str) -> ApprovalRequest: ...
    def is_approved(self, approval_id: str | None, agent_id: str, capability: str) -> bool: ...


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._requests: dict[str, ApprovalRequest] = {}

    def create(self, agent_id: str, capability: str) -> ApprovalRequest:
        request = ApprovalRequest(str(uuid4()), agent_id, capability)
        self._requests[request.approval_id] = request
        return request

    def approve(self, approval_id: str, approver: str) -> ApprovalRequest:
        if not approver.strip():
            raise ValueError("approver must not be empty")
        request = self._requests[approval_id]
        approved = ApprovalRequest(
            request.approval_id, request.agent_id, request.capability,
            ApprovalStatus.APPROVED, approver,
        )
        self._requests[approval_id] = approved
        return approved

    def is_approved(
        self, approval_id: str | None, agent_id: str, capability: str
    ) -> bool:
        if approval_id is None:
            return False
        request = self._requests.get(approval_id)
        return bool(
            request
            and request.status is ApprovalStatus.APPROVED
            and request.agent_id == agent_id
            and request.capability == capability
        )


class PolicyEngine:
    """Default-deny policy evaluator; only approved capabilities may be used."""

    def __init__(self, rules: list[CapabilityRule] | None = None) -> None:
        self._rules = {rule.capability: rule for rule in rules or []}

    def evaluate(self, agent: AgentDescriptor, capability: str) -> PolicyDecision:
        if capability not in agent.capabilities:
            return PolicyDecision(False, False, "agent did not declare capability")
        rule = self._rules.get(capability)
        if rule is None:
            return PolicyDecision(False, False, "no policy rule exists (default deny)")
        if agent.role.value not in rule.allowed_roles:
            return PolicyDecision(False, False, "agent role is not permitted")
        return PolicyDecision(True, rule.approval_required, "permitted by policy")

    def require(self, agent: AgentDescriptor, capability: str) -> PolicyDecision:
        decision = self.evaluate(agent, capability)
        if not decision.permitted:
            raise PermissionError(f"{capability}: {decision.reason}")
        return decision
