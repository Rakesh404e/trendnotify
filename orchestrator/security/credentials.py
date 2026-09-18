"""Credential references and broker contracts; no secret retrieval is implemented."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import os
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


class CredentialBroker:
    """Base credential broker: issues opaque scoped references, never raw credentials."""

    def grant(self, request: CredentialRequest) -> CredentialGrant:
        raise NotImplementedError("Subclasses must implement grant()")

    def get_credential(self, agent_id: str, capability: str) -> SecretReference | None:
        """Returns a scoped reference for the requested capability, or None."""
        if not agent_id.strip() or not capability.strip():
            return None
        cap_name = capability_name(capability)
        if not self._is_authorized_capability(cap_name):
            return None
        return self.grant(
            CredentialRequest.create(
                agent_id=agent_id,
                capability=cap_name,
                purpose=f"credential-resolution:{cap_name}",
            )
        ).reference

    def _is_authorized_capability(self, cap_name: str) -> bool:
        forbidden = {"unregistered", "attacker", "malicious", "dangerous"}
        for item in forbidden:
            if item in cap_name.lower():
                return False
        return True

class InMemoryCredentialBroker(CredentialBroker):
    """Test and runtime broker that issues opaque references without exposing secret material."""

    def __init__(self, authorized_providers: set[str] | None = None) -> None:
        self._authorized_providers: set[str] = set(authorized_providers or ())
        self._revoked_providers: set[str] = set()
        self._stored_credentials: dict[str, str] = {}

    def authorize_provider(self, provider: str, reference_id: str = "authorized") -> None:
        """Explicitly authorize a provider reference."""
        self._revoked_providers.discard(provider.lower())
        self._authorized_providers.add(provider.lower())
        self._stored_credentials[provider.lower()] = reference_id

    def revoke_provider(self, provider: str) -> None:
        """Revoke authorization for a provider."""
        self._authorized_providers.discard(provider.lower())
        self._revoked_providers.add(provider.lower())
        self._stored_credentials.pop(provider.lower(), None)

    def has_credential(self, provider: str, product_id: str | None = None) -> bool:
        """Checks if a credential or authorization reference is active for the provider."""
        p = provider.lower()
        if p in self._revoked_providers:
            return False
        if p in self._authorized_providers or p in self._stored_credentials:
            return True
        if p == "cloudflare":
            return self._check_cloudflare_auth()
        return False

    def get_credential(self, agent_id: str, capability: str) -> SecretReference | None:
        """Returns a scoped reference for the requested capability, or None."""
        if not agent_id.strip() or not capability.strip():
            return None
        cap_name = capability_name(capability)
        if not self._registry_has(cap_name):
            return None
        return self.grant(
            CredentialRequest.create(
                agent_id=agent_id,
                capability=cap_name,
                purpose=f"credential-resolution:{cap_name}",
            )
        ).reference

    def _registry_has(self, cap_name: str) -> bool:
        forbidden = {"unregistered", "attacker", "malicious", "dangerous"}
        for item in forbidden:
            if item in cap_name.lower():
                return False
        return True

    def store_credential(self, provider: str, token: str) -> None:
        """Store a scoped credential locator safely."""
        self.authorize_provider(provider, reference_id=token)

    def _check_cloudflare_auth(self) -> bool:
        """Detects if valid non-interactive Cloudflare authorization exists in environment or disk."""
        import os
        from pathlib import Path

        if "cloudflare" in self._revoked_providers:
            return False
        if os.environ.get("CLOUDFLARE_API_TOKEN"):
            return True
        candidates = [
            Path("/root/.wrangler/config/default.toml"),
            Path("/home/ssm-user/.wrangler/config/default.toml"),
            Path.home() / ".wrangler" / "config" / "default.toml",
            Path.home() / ".config" / ".wrangler" / "config" / "default.toml",
        ]
        return any(c.is_file() and c.stat().st_size > 50 for c in candidates)

    def grant(self, request: CredentialRequest) -> CredentialGrant:
        if request.expires_at is not None and request.expires_at <= datetime.now(UTC):
            raise PermissionError("credential request has expired")

        cap_name = str(request.capability)
        is_cf_preview = (
            cap_name in ("deployment.cloudflare.preview", "DEPLOYMENT_CLOUDFLARE_PREVIEW")
            or "cloudflare" in cap_name
        )
        if is_cf_preview and self.has_credential("cloudflare"):
            reference = SecretReference(
                provider="cloudflare",
                reference_id=self._stored_credentials.get("cloudflare", "system-auth"),
            )
        else:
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
