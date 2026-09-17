"""Target authorization, URL allowlisting, and SSRF prevention for browser automation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import ipaddress
import logging
from typing import Mapping
from urllib.parse import urlparse

from orchestrator.skills.security_validator import SSRFValidator

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AuthorizedBrowserTarget:
    """An authorized URL scope bound to a specific product deployment."""

    product_id: str
    base_url: str
    deployment_id: str
    workspace_id: str = "default"
    execution_id: str = "exec-default"
    registered_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    allowed_host: str = field(init=False)

    def __post_init__(self) -> None:
        parsed = urlparse(self.base_url)
        object.__setattr__(self, "allowed_host", (parsed.hostname or "").lower())


class BrowserTargetAuthorizer:
    """Enforces strict target allowlisting, SSRF protection, and product isolation for browser actions."""

    # Extended cloud metadata and internal endpoints
    METADATA_HOSTS = frozenset({
        "169.254.169.254",
        "fd00:ec2::254",
        "instance-data",
        "metadata.google.internal",
        "metadata.turing.internal",
        "100.100.100.200",  # Alibaba metadata
    })

    INTERNAL_PORTS = frozenset({
        22, 25, 110, 143, 3306, 5432, 6379, 8000, 8080, 20128  # OmniRoute, DBs, SSH
    })

    def __init__(self) -> None:
        # Map: product_id -> list of AuthorizedBrowserTarget
        self._targets: dict[str, list[AuthorizedBrowserTarget]] = {}

    def register_target(
        self,
        product_id: str,
        base_url: str,
        *,
        deployment_id: str = "dep-default",
        workspace_id: str = "default",
        execution_id: str = "exec-default",
    ) -> tuple[bool, str]:
        """Registers an authorized browser target URL for a product deployment."""
        safe, reason = self.check_ssrf(base_url)
        if not safe:
            logger.warning("Target registration rejected for %s (%s): %s", product_id, base_url, reason)
            return False, reason

        target = AuthorizedBrowserTarget(
            product_id=product_id,
            base_url=base_url.rstrip("/"),
            deployment_id=deployment_id,
            workspace_id=workspace_id,
            execution_id=execution_id,
        )
        self._targets.setdefault(product_id, []).append(target)
        logger.info("Registered authorized browser target for %s: %s (deployment=%s)", product_id, base_url, deployment_id)
        return True, "Target registered successfully"

    def authorize_target(self, url: str, product_id: str) -> tuple[bool, str]:
        """Alias for is_allowed(product_id, url) with target URL first."""
        return self.is_allowed(product_id, url)

    def is_allowed(self, product_id: str, url: str) -> tuple[bool, str]:
        """Checks if a URL is permitted for browser navigation under the specified product."""
        if not url:
            return False, "Target URL cannot be empty"

        # 1. SSRF & Network Boundary Check
        safe, reason = self.check_ssrf(url)
        if not safe:
            return False, reason

        # 2. Product Allowlist Check
        product_targets = self._targets.get(product_id, [])
        if not product_targets:
            # Check if url matches preview domain conventions for this product specifically
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if host.endswith(".pages.dev") and (f"-{product_id.lower()}." in host or f".{product_id.lower()}." in host or host.startswith(f"{product_id.lower()}.") or host.startswith(f"trendnotify-{product_id.lower()}.") or host.startswith(f"preview.trendnotify-{product_id.lower()}.")):
                return True, "Preview domain matched for product"
            return False, f"No authorized browser targets registered for product '{product_id}' (cross-product isolation)"

        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        for target in product_targets:
            # Exact host match or subpath under base_url
            if host == target.allowed_host:
                return True, "Target permitted by registered product deployment"
            # Subdomain of authorized Pages.dev project
            if target.allowed_host.endswith(".pages.dev") and host.endswith(target.allowed_host):
                return True, "Subdomain permitted under authorized preview deployment"

        return False, f"URL '{url}' is not registered for product '{product_id}' (cross-product isolation)"

    @classmethod
    def check_ssrf(cls, url: str) -> tuple[bool, str]:
        """Validates that a URL does not target localhost, private IPs, or cloud metadata."""
        if not url:
            return False, "URL is empty"

        try:
            parsed = urlparse(url)
        except Exception as err:
            return False, f"Malformed URL: {err}"

        if parsed.scheme not in ("http", "https"):
            return False, f"Forbidden protocol scheme '{parsed.scheme}'; only http/https allowed"

        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return False, "Missing hostname in URL"

        # Check IP address boundaries first
        try:
            ip = ipaddress.ip_address(hostname)
            if str(ip) in ("169.254.169.254", "fd00:ec2::254"):
                return False, f"SSRF violation: Cloud metadata IP '{hostname}' blocked"
            if ip.is_loopback or hostname in ("127.0.0.1", "::1"):
                return False, f"SSRF violation: Loopback IP '{hostname}' blocked"
            if ip.is_private or ip.is_link_local or ip.is_reserved:
                return False, f"SSRF violation: Private subnet IP '{hostname}' blocked"
        except ValueError:
            pass

        if hostname in ("localhost", "127.0.0.1"):
            return False, f"SSRF violation: Loopback host '{hostname}' is blocked"

        if hostname in cls.METADATA_HOSTS or hostname in SSRFValidator.BLOCKED_HOSTS:
            return False, f"SSRF violation: Cloud metadata host '{hostname}' is blocked"

        if hostname.endswith(".internal") or hostname.endswith(".local"):
            return False, f"SSRF violation: Internal domain '{hostname}' is blocked"

        # Check port
        if parsed.port and parsed.port in cls.INTERNAL_PORTS and parsed.scheme == "http":
            return False, f"Forbidden port {parsed.port} blocked by browser security policy"

        return True, "URL is safe"
