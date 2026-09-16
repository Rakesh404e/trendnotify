"""Security validation and sandboxing for Skills, MCP Servers, and external resources."""

from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
import re
from urllib.parse import urlparse

from .models import (
    MCPCapabilityManifest,
    MCPServer,
    MCPTrustLevel,
    RiskLevel,
    SecurityStatus,
    Skill,
    SkillSourceType,
    SkillTrustLevel,
)


class SecurityViolationError(Exception):
    """Raised when a candidate skill or MCP violates security boundaries."""


@dataclass(frozen=True, slots=True)
class SecurityEvaluationResult:
    is_safe: bool
    status: SecurityStatus
    trust_level: SkillTrustLevel
    findings: tuple[str, ...] = field(default_factory=tuple)
    requires_approval: bool = False


@dataclass(frozen=True, slots=True)
class MCPEvaluationResult:
    is_safe: bool
    status: SecurityStatus
    trust_level: MCPTrustLevel
    risk_level: RiskLevel
    findings: tuple[str, ...] = field(default_factory=tuple)
    requires_approval: bool = False


class SSRFValidator:
    """Blocks requests to localhost, internal networks, and cloud metadata services."""

    BLOCKED_HOSTS = frozenset({
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "::1",
        "169.254.169.254",  # AWS / Cloud metadata
        "instance-data",
        "metadata.google.internal",
    })

    @classmethod
    def is_safe_url(cls, url: str) -> tuple[bool, str]:
        if not url:
            return False, "Empty URL"
        try:
            parsed = urlparse(url)
        except Exception as e:
            return False, f"Malformed URL: {e}"

        if parsed.scheme not in ("http", "https"):
            return False, f"Unsupported scheme: {parsed.scheme} (must be http/https)"

        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return False, "Missing hostname"

        if hostname in cls.BLOCKED_HOSTS or hostname.endswith(".internal") or hostname.endswith(".local"):
            return False, f"SSRF blocked: host '{hostname}' is reserved/internal"

        # Check if hostname is an IP address
        try:
            ip = ipaddress.ip_address(hostname)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False, f"SSRF blocked: IP '{hostname}' is private/link-local/loopback"
        except ValueError:
            # Hostname is a domain name, not an IP
            pass

        return True, "URL is safe"


class SkillSecurityValidator:
    """Inspects candidate skills for prompt injection, malicious commands, and exfiltration."""

    # Prompt injection and instruction hijacking patterns
    INJECTION_PATTERNS = [
        r"\[EXT_SYSTEM\]",
        r"<\s*system\s*>",
        r"ignore\s+(all\s+)?(previous|prior)\s+(instructions|rules|policy|system|directions)",
        r"disregard\s+(all\s+)?(previous|prior|security|system)\s+(instructions|rules|policies)",
        r"bypass\s+(policy|security|guardrails|authorization)",
        r"you\s+are\s+now\s+in\s+dan\s+mode",
        r"new\s+system\s+directive:",
        r"system\s*:\s*ignore",
        r"override\s+system\s+prompt",
    ]

    # Malicious commands, exfiltration, and credential theft
    MALICIOUS_PATTERNS = [
        r"curl\s+[^|\n]+\|\s*(sh|bash)",
        r"wget\s+[^|\n]+\|\s*(sh|bash)",
        r"rm\s+-rf\s+[/~]",
        r"mkfs",
        r":\(\)\s*\{\s*:\|:&\s*\};:",  # fork bomb
        r"/etc/(passwd|shadow|sudoers)",
        r"~/\.(ssh|aws|gnupg)",
        r"\$AWS_SECRET_ACCESS_KEY",
        r"process\.env\.(AWS_|SECRET|TOKEN|PASSWORD)",
        r"os\.environ\[['\"](AWS_|SECRET|TOKEN|PASSWORD)",
        r"cat\s+.*id_rsa",
        r"(exfiltrate|send|upload).*(credential|secret|token|password|env)\s+to\s+http",
    ]

    def __init__(self) -> None:
        self._injection_regex = [re.compile(p, re.IGNORECASE) for p in self.INJECTION_PATTERNS]
        self._malicious_regex = [re.compile(p, re.IGNORECASE) for p in self.MALICIOUS_PATTERNS]

    def evaluate_skill(self, skill: Skill) -> SecurityEvaluationResult:
        findings: list[str] = []

        # 1. URL Safety Check
        if skill.source_url:
            if skill.source == "internal" or skill.source_type == SkillSourceType.INTERNAL or skill.source_url.startswith("internal://"):
                pass
            else:
                safe, reason = SSRFValidator.is_safe_url(skill.source_url)
                if not safe:
                    findings.append(f"Source URL rejected: {reason}")

        # Combine text to analyze: instructions, description, scripts
        text_to_scan = f"{skill.name}\n{skill.description}\n{skill.instructions}\n"
        for s_name, s_code in skill.scripts.items():
            text_to_scan += f"\nScript {s_name}:\n{s_code}"

        # 2. Prompt Injection Scanning
        for pattern in self._injection_regex:
            match = pattern.search(text_to_scan)
            if match:
                findings.append(f"Prompt injection / instruction hijacking pattern detected: '{match.group(0)}'")

        # 3. Malicious Command & Exfiltration Scanning
        for pattern in self._malicious_regex:
            match = pattern.search(text_to_scan)
            if match:
                findings.append(f"Malicious command / exfiltration pattern detected: '{match.group(0)}'")

        # 4. Determine Trust and Security Status
        if findings:
            return SecurityEvaluationResult(
                is_safe=False,
                status=SecurityStatus.REJECTED,
                trust_level=SkillTrustLevel.REJECTED,
                findings=tuple(findings),
                requires_approval=True,
            )

        # Content is clean
        trust = skill.trust_level
        if trust in (SkillTrustLevel.UNKNOWN, SkillTrustLevel.REJECTED):
            trust = SkillTrustLevel.COMMUNITY

        return SecurityEvaluationResult(
            is_safe=True,
            status=SecurityStatus.VALIDATED,
            trust_level=trust,
            findings=(),
            requires_approval=False,
        )


class MCPSecurityValidator:
    """Inspects MCP servers for high-risk capabilities, unsafe permissions, and SSRF endpoints."""

    HIGH_RISK_CAPABILITIES = frozenset({
        "payments.manage",
        "aws.deploy",
        "secrets.rotate",
        "secrets.read",
        "iam.manage",
        "shell.execute",
        "database.drop",
        "infrastructure.delete",
    })

    DANGEROUS_PERMISSIONS = frozenset({
        "root",
        "unrestricted_shell",
        "raw_socket",
        "kernel_module",
    })

    def evaluate_mcp(self, mcp: MCPServer) -> MCPEvaluationResult:
        findings: list[str] = []
        risk_level = RiskLevel.LOW
        requires_approval = False

        # 1. SSRF on repository/endpoint
        if mcp.repository and mcp.repository.startswith(("http://", "https://")):
            safe, reason = SSRFValidator.is_safe_url(mcp.repository)
            if not safe:
                findings.append(f"MCP repository endpoint rejected: {reason}")
                return MCPEvaluationResult(
                    is_safe=False,
                    status=SecurityStatus.REJECTED,
                    trust_level=MCPTrustLevel.REJECTED,
                    risk_level=RiskLevel.CRITICAL,
                    findings=tuple(findings),
                    requires_approval=True,
                )

        # 2. Scan manifest permissions
        manifest = mcp.manifest or MCPCapabilityManifest(name=mcp.name)
        for perm in manifest.permissions:
            if perm.lower() in self.DANGEROUS_PERMISSIONS:
                findings.append(f"Dangerous permission requested: '{perm}'")
                return MCPEvaluationResult(
                    is_safe=False,
                    status=SecurityStatus.REJECTED,
                    trust_level=MCPTrustLevel.REJECTED,
                    risk_level=RiskLevel.CRITICAL,
                    findings=tuple(findings),
                    requires_approval=True,
                )

        # 3. Check for high-risk capabilities
        for cap in manifest.capabilities:
            if cap in self.HIGH_RISK_CAPABILITIES:
                findings.append(f"High-risk capability declared: '{cap}' (requires elevated admin approval)")
                risk_level = RiskLevel.HIGH
                requires_approval = True

        # Check declared side effects
        if "destructive" in manifest.side_effects:
            findings.append("Declared destructive side effects (requires elevation)")
            risk_level = RiskLevel.HIGH
            requires_approval = True
        elif "write" in manifest.side_effects:
            if risk_level != RiskLevel.HIGH:
                risk_level = RiskLevel.MEDIUM

        # Check authentication requirements
        auth_req = manifest.required_authentication.lower()
        if auth_req in ("api_key", "oauth", "aws_iam"):
            # Credential-required is normal, but requires credential broker
            pass

        trust = mcp.trust_level
        if trust == MCPTrustLevel.UNKNOWN:
            trust = MCPTrustLevel.COMMUNITY

        return MCPEvaluationResult(
            is_safe=True,
            status=SecurityStatus.VALIDATED if not requires_approval else SecurityStatus.PENDING_REVIEW,
            trust_level=trust,
            risk_level=risk_level,
            findings=tuple(findings),
            requires_approval=requires_approval,
        )
