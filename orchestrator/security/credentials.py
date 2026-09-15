"""Credential references and broker contracts; no secret retrieval is implemented."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Mapping, Protocol
from uuid import uuid4

from .capabilities import capability_name
from .redaction import redact_text, redact_value


@dataclass(frozen=True, slots=True)
class SecretReference:
    """An opaque locator; it never contains a secret value."""

    provider: str
    reference_id: str


@dataclass(frozen=True, slots=True)
class CredentialRequest:
    request_id: str
    agent_id: str
    capability: str
    purpose: str
    scope: Mapping[str, object] = field(default_factory=dict)
    expires_at: datetime | None = None
    task_id: str | None = None

    @classmethod
    def create(
        cls,
        *,
        agent_id: str,
        capability: str,
        purpose: str,
        scope: Mapping[str, object] | None = None,
        expires_at: datetime | None = None,
        task_id: str | None = None,
    ) -> "CredentialRequest":
        if not agent_id.strip() or not purpose.strip():
            raise ValueError("agent_id and purpose must not be empty")
        return cls(
            str(uuid4()), agent_id, capability_name(capability), redact_text(purpose),
            MappingProxyType(dict(redact_value(scope or {}))), expires_at, task_id,
        )


@dataclass(frozen=True, slots=True)
class CredentialGrant:
    grant_id: str
    request_id: str
    agent_id: str
    capability: str
    reference: SecretReference
    purpose: str
    scope: Mapping[str, object]
    expires_at: datetime | None
    task_id: str | None = None

    def is_expired(self, now: datetime | None = None) -> bool:
        return self.expires_at is not None and self.expires_at <= (now or datetime.now(UTC))


class CredentialBroker(Protocol):
    def grant(self, request: CredentialRequest) -> CredentialGrant:
        """Issue an opaque scoped reference, never a raw credential."""


class InMemoryCredentialBroker:
    """Test-only broker that issues opaque references without any secret material."""

    def grant(self, request: CredentialRequest) -> CredentialGrant:
        if request.expires_at is not None and request.expires_at <= datetime.now(UTC):
            raise PermissionError("credential request has expired")
        reference = SecretReference(
            provider="unconfigured",
            reference_id=f"credential-request/{request.request_id}",
        )
        return CredentialGrant(
            grant_id=str(uuid4()),
            request_id=request.request_id,
            agent_id=request.agent_id,
            capability=request.capability,
            reference=reference,
            purpose=request.purpose,
            scope=request.scope,
            expires_at=request.expires_at,
            task_id=request.task_id,
        )


class OmniRouteCredentialBroker:
    """Issues scoped opaque references targeting the local OmniRoute gateway."""

    def __init__(self, endpoint: str = "http://127.0.0.1:20128/v1") -> None:
        self._endpoint = endpoint.rstrip("/")

    @property
    def endpoint(self) -> str:
        return self._endpoint

    def grant(self, request: CredentialRequest) -> CredentialGrant:
        if request.expires_at is not None and request.expires_at <= datetime.now(UTC):
            raise PermissionError("credential request has expired")
        reference = SecretReference(
            provider="omniroute",
            reference_id=f"omniroute/local-v1/{request.request_id}",
        )
        return CredentialGrant(
            grant_id=str(uuid4()),
            request_id=request.request_id,
            agent_id=request.agent_id,
            capability=request.capability,
            reference=reference,
            purpose=request.purpose,
            scope=request.scope,
            expires_at=request.expires_at,
            task_id=request.task_id,
        )
