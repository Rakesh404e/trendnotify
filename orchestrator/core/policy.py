"""Default-deny capability policy and persistent-store-ready approval workflow."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping, Protocol
from uuid import uuid4

from orchestrator.security.capabilities import capability_name
from orchestrator.security.redaction import redact_text, redact_value

from .agent import AgentDescriptor


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class CapabilityRule:
    """Role and optional scope controls for one capability."""

    capability: str
    allowed_roles: frozenset[str]
    approval_required: bool = False
    denied_roles: frozenset[str] = field(default_factory=frozenset)
    constraints: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability", capability_name(self.capability))
        normalized = {
            str(key): frozenset(str(value) for value in values)
            for key, values in self.constraints.items()
        }
        object.__setattr__(self, "constraints", MappingProxyType(normalized))


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    permitted: bool
    approval_required: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """A request that can be persisted by a future approval store."""

    approval_id: str
    agent_id: str
    capability: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    approver: str | None = None
    reason: str = ""
    context: Mapping[str, object] = field(default_factory=dict)
    requested_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    decision_reason: str = ""

    def is_expired(self, now: datetime | None = None) -> bool:
        return self.expires_at is not None and self.expires_at <= (now or datetime.now(UTC))


class ApprovalStore(Protocol):
    def create(
        self,
        agent_id: str,
        capability: str,
        *,
        reason: str = "",
        context: Mapping[str, object] | None = None,
        expires_at: datetime | None = None,
    ) -> ApprovalRequest: ...
    def get(self, approval_id: str) -> ApprovalRequest: ...
    def approve(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> ApprovalRequest: ...
    def reject(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> ApprovalRequest: ...
    def is_approved(self, approval_id: str | None, agent_id: str, capability: str) -> bool: ...


class InMemoryApprovalStore:
    """Approval storage with explicit expiry; replaceable by a database-backed store."""

    def __init__(self) -> None:
        self._requests: dict[str, ApprovalRequest] = {}

    def create(
        self,
        agent_id: str,
        capability: str,
        *,
        reason: str = "",
        context: Mapping[str, object] | None = None,
        expires_at: datetime | None = None,
    ) -> ApprovalRequest:
        request = ApprovalRequest(
            approval_id=str(uuid4()),
            agent_id=agent_id,
            capability=capability_name(capability),
            reason=redact_text(reason),
            context=MappingProxyType(dict(redact_value(context or {}))),
            expires_at=expires_at,
        )
        self._requests[request.approval_id] = request
        return request

    def get(self, approval_id: str) -> ApprovalRequest:
        request = self._requests[approval_id]
        if request.status in {ApprovalStatus.PENDING, ApprovalStatus.APPROVED} and request.is_expired():
            request = replace(request, status=ApprovalStatus.EXPIRED)
            self._requests[approval_id] = request
        return request

    def approve(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> ApprovalRequest:
        if not approver.strip():
            raise ValueError("approver must not be empty")
        request = self.get(approval_id)
        if request.status is not ApprovalStatus.PENDING:
            raise PermissionError("approval request is not pending")
        approved = replace(
            request,
            status=ApprovalStatus.APPROVED,
            approver=approver,
            decided_at=datetime.now(UTC),
            decision_reason=redact_text(reason),
        )
        self._requests[approval_id] = approved
        return approved

    def reject(
        self, approval_id: str, approver: str, *, reason: str = ""
    ) -> ApprovalRequest:
        if not approver.strip():
            raise ValueError("approver must not be empty")
        request = self.get(approval_id)
        if request.status is not ApprovalStatus.PENDING:
            raise PermissionError("approval request is not pending")
        rejected = replace(
            request,
            status=ApprovalStatus.REJECTED,
            approver=approver,
            decided_at=datetime.now(UTC),
            decision_reason=redact_text(reason),
        )
        self._requests[approval_id] = rejected
        return rejected

    def is_approved(
        self, approval_id: str | None, agent_id: str, capability: str
    ) -> bool:
        if approval_id is None or approval_id not in self._requests:
            return False
        request = self.get(approval_id)
        return bool(
            request.status is ApprovalStatus.APPROVED
            and request.agent_id == agent_id
            and request.capability == capability_name(capability)
        )


class PolicyEngine:
    """Default-deny evaluator with explicit role and scope constraints."""

    def __init__(self, rules: list[CapabilityRule] | None = None) -> None:
        self._rules = {rule.capability: rule for rule in rules or []}

    def add_rule(self, rule: CapabilityRule) -> None:
        """Register a new capability rule (e.g. for approved dynamic skills)."""
        self._rules[rule.capability] = rule

    def remove_rule(self, capability: str) -> None:
        """Remove a capability rule (e.g. upon skill quarantine/revocation)."""
        name = capability_name(capability)
        self._rules.pop(name, None)

    def has_rule(self, capability: str) -> bool:
        """Check whether a policy rule exists for this capability."""
        return capability_name(capability) in self._rules

    def evaluate(
        self,
        agent: AgentDescriptor,
        capability: str,
        *,
        scope: Mapping[str, object] | None = None,
    ) -> PolicyDecision:
        name = capability_name(capability)
        if name not in agent.capabilities:
            return PolicyDecision(False, False, "agent did not declare capability")
        rule = self._rules.get(name)
        if rule is None:
            return PolicyDecision(False, False, "no policy rule exists (default deny)")
        role = agent.role.value
        if role in rule.denied_roles:
            return PolicyDecision(False, False, "agent role is explicitly denied")
        if role not in rule.allowed_roles:
            return PolicyDecision(False, False, "agent role is not permitted")
        actual_scope = scope or {}
        for key, accepted in rule.constraints.items():
            if str(actual_scope.get(key)) not in accepted:
                return PolicyDecision(False, False, f"scope constraint failed: {key}")
        return PolicyDecision(True, rule.approval_required, "permitted by policy")

    def require(
        self,
        agent: AgentDescriptor,
        capability: str,
        *,
        scope: Mapping[str, object] | None = None,
    ) -> PolicyDecision:
        decision = self.evaluate(agent, capability, scope=scope)
        if not decision.permitted:
            raise PermissionError(f"{capability_name(capability)}: {decision.reason}")
        return decision
