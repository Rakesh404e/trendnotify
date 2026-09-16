"""Domain models for Skills, MCP Servers, Knowledge Items, and Acquisition workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Mapping
from uuid import uuid4


class SkillTrustLevel(StrEnum):
    OFFICIAL = "official"
    VERIFIED = "verified"
    COMMUNITY = "community"
    INTERNAL = "internal"
    UNKNOWN = "unknown"
    QUARANTINED = "quarantined"
    REJECTED = "rejected"


class SecurityStatus(StrEnum):
    UNVALIDATED = "unvalidated"
    PENDING_REVIEW = "pending_review"
    VALIDATED = "validated"
    FLAGGED = "flagged"
    REJECTED = "rejected"
    QUARANTINED = "quarantined"


class InstallationStatus(StrEnum):
    DISCOVERED = "discovered"
    NOT_INSTALLED = "not_installed"
    INSTALLED = "installed"
    FAILED = "failed"


class LifecycleStatus(StrEnum):
    DISCOVERED = "discovered"
    UNDER_REVIEW = "under_review"
    VALIDATED = "validated"
    ACTIVATED = "activated"
    DEACTIVATED = "deactivated"
    QUARANTINED = "quarantined"
    REJECTED = "rejected"
    DEPRECATED = "deprecated"


class SkillSourceType(StrEnum):
    SKILLS_SH = "skills.sh"
    GITHUB = "github"
    OFFICIAL_DOCS = "official_docs"
    INTERNAL = "internal"
    COMMUNITY = "community"
    REGISTRY = "registry"
    UNKNOWN = "unknown"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class MCPTrustLevel(StrEnum):
    OFFICIAL = "official"
    VERIFIED = "verified"
    COMMUNITY = "community"
    UNKNOWN = "unknown"
    QUARANTINED = "quarantined"
    REJECTED = "rejected"


class KnowledgeSourceType(StrEnum):
    OFFICIAL_DOCS = "official_docs"
    GITHUB_EXAMPLE = "github_example"
    SKILL_GUIDE = "skill_guide"
    LEARNED_EXPERIENCE = "learned_experience"
    WEB_RESEARCH = "web_research"


@dataclass(frozen=True, slots=True)
class MCPCapabilityManifest:
    """Declared capabilities, permissions, risk, and side-effects of an MCP server."""

    name: str
    capabilities: tuple[str, ...] = field(default_factory=tuple)
    required_authentication: str = "none"  # "none", "api_key", "oauth", "aws_iam"
    risk_level: RiskLevel = RiskLevel.LOW
    side_effects: tuple[str, ...] = field(default_factory=tuple)  # "read", "write", "external", "destructive"
    permissions: tuple[str, ...] = field(default_factory=tuple)  # "network", "filesystem", "subprocess"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "capabilities": list(self.capabilities),
            "required_authentication": self.required_authentication,
            "risk_level": self.risk_level.value,
            "side_effects": list(self.side_effects),
            "permissions": list(self.permissions),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MCPCapabilityManifest:
        return cls(
            name=str(data.get("name", "")),
            capabilities=tuple(str(c) for c in data.get("capabilities", ())),
            required_authentication=str(data.get("required_authentication", "none")),
            risk_level=RiskLevel(data.get("risk_level", RiskLevel.LOW.value)),
            side_effects=tuple(str(s) for s in data.get("side_effects", ())),
            permissions=tuple(str(p) for p in data.get("permissions", ())),
        )


@dataclass(slots=True)
class Skill:
    """A reusable procedural skill or workflow."""

    skill_id: str
    name: str
    description: str
    domain: str  # e.g. "frontend", "backend", "devops", "security", "research"
    capabilities: list[str]
    source: str  # e.g. "skills.sh", "github", "internal"
    source_url: str
    source_type: SkillSourceType = SkillSourceType.UNKNOWN
    version: str = "1.0.0"
    revision: str | None = None  # git commit SHA or tag
    checksum: str | None = None
    trust_level: SkillTrustLevel = SkillTrustLevel.UNKNOWN
    security_status: SecurityStatus = SecurityStatus.UNVALIDATED
    compatibility: dict[str, Any] = field(default_factory=dict)
    installation_status: InstallationStatus = InstallationStatus.DISCOVERED
    lifecycle_status: LifecycleStatus = LifecycleStatus.DISCOVERED
    discovered_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    validated_at: datetime | None = None
    last_used_at: datetime | None = None
    usage_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    instructions: str = ""  # Safe procedural guidance (markdown)
    scripts: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    product_id: str | None = None
    workspace_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "capabilities": list(self.capabilities),
            "source": self.source,
            "source_url": self.source_url,
            "source_type": self.source_type.value if isinstance(self.source_type, SkillSourceType) else str(self.source_type),
            "version": self.version,
            "revision": self.revision,
            "checksum": self.checksum,
            "trust_level": self.trust_level.value if isinstance(self.trust_level, SkillTrustLevel) else str(self.trust_level),
            "security_status": self.security_status.value if isinstance(self.security_status, SecurityStatus) else str(self.security_status),
            "compatibility": dict(self.compatibility),
            "installation_status": self.installation_status.value if isinstance(self.installation_status, InstallationStatus) else str(self.installation_status),
            "lifecycle_status": self.lifecycle_status.value if isinstance(self.lifecycle_status, LifecycleStatus) else str(self.lifecycle_status),
            "discovered_at": self.discovered_at.isoformat(),
            "validated_at": self.validated_at.isoformat() if self.validated_at else None,
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "usage_count": self.usage_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "instructions": self.instructions,
            "scripts": dict(self.scripts),
            "metadata": dict(self.metadata),
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Skill:
        return cls(
            skill_id=str(data["skill_id"]),
            name=str(data.get("name", "")),
            description=str(data.get("description", "")),
            domain=str(data.get("domain", "general")),
            capabilities=list(data.get("capabilities", [])),
            source=str(data.get("source", "unknown")),
            source_url=str(data.get("source_url", "")),
            source_type=SkillSourceType(data.get("source_type", SkillSourceType.UNKNOWN.value)),
            version=str(data.get("version", "1.0.0")),
            revision=data.get("revision"),
            checksum=data.get("checksum"),
            trust_level=SkillTrustLevel(data.get("trust_level", SkillTrustLevel.UNKNOWN.value)),
            security_status=SecurityStatus(data.get("security_status", SecurityStatus.UNVALIDATED.value)),
            compatibility=dict(data.get("compatibility", {})),
            installation_status=InstallationStatus(data.get("installation_status", InstallationStatus.DISCOVERED.value)),
            lifecycle_status=LifecycleStatus(data.get("lifecycle_status", LifecycleStatus.DISCOVERED.value)),
            discovered_at=datetime.fromisoformat(data["discovered_at"]) if isinstance(data.get("discovered_at"), str) else datetime.now(UTC),
            validated_at=datetime.fromisoformat(data["validated_at"]) if data.get("validated_at") else None,
            last_used_at=datetime.fromisoformat(data["last_used_at"]) if data.get("last_used_at") else None,
            usage_count=int(data.get("usage_count", 0)),
            success_count=int(data.get("success_count", 0)),
            failure_count=int(data.get("failure_count", 0)),
            instructions=str(data.get("instructions", "")),
            scripts=dict(data.get("scripts", {})),
            metadata=dict(data.get("metadata", {})),
            product_id=data.get("product_id"),
            workspace_id=data.get("workspace_id"),
        )


@dataclass(slots=True)
class MCPServer:
    """An external or ecosystem MCP Server integration."""

    mcp_id: str
    name: str
    description: str
    source: str  # e.g. "mcp_registry", "github", "official"
    repository: str
    maintainer: str
    version: str = "1.0.0"
    revision: str | None = None
    capabilities: list[str] = field(default_factory=list)
    manifest: MCPCapabilityManifest = field(default_factory=lambda: MCPCapabilityManifest(name="unspecified"))
    authentication_requirements: str = "none"
    permissions: list[str] = field(default_factory=list)
    trust_level: MCPTrustLevel = MCPTrustLevel.UNKNOWN
    security_status: SecurityStatus = SecurityStatus.UNVALIDATED
    installation_state: str = "discovered"  # "discovered", "sandboxed", "installed", "rejected"
    activation_state: str = "inactive"  # "inactive", "active", "quarantined", "deprecated"
    last_validation: datetime | None = None
    provenance: str = "discovery"
    metadata: dict[str, Any] = field(default_factory=dict)
    product_id: str | None = None
    workspace_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mcp_id": self.mcp_id,
            "name": self.name,
            "description": self.description,
            "source": self.source,
            "repository": self.repository,
            "maintainer": self.maintainer,
            "version": self.version,
            "revision": self.revision,
            "capabilities": list(self.capabilities),
            "manifest": self.manifest.to_dict() if self.manifest else {},
            "authentication_requirements": self.authentication_requirements,
            "permissions": list(self.permissions),
            "trust_level": self.trust_level.value if isinstance(self.trust_level, MCPTrustLevel) else str(self.trust_level),
            "security_status": self.security_status.value if isinstance(self.security_status, SecurityStatus) else str(self.security_status),
            "installation_state": self.installation_state,
            "activation_state": self.activation_state,
            "last_validation": self.last_validation.isoformat() if self.last_validation else None,
            "provenance": self.provenance,
            "metadata": dict(self.metadata),
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MCPServer:
        manifest_data = data.get("manifest", {})
        manifest = MCPCapabilityManifest.from_dict(manifest_data) if manifest_data else MCPCapabilityManifest(name=str(data.get("name", "")))
        return cls(
            mcp_id=str(data["mcp_id"]),
            name=str(data.get("name", "")),
            description=str(data.get("description", "")),
            source=str(data.get("source", "unknown")),
            repository=str(data.get("repository", "")),
            maintainer=str(data.get("maintainer", "")),
            version=str(data.get("version", "1.0.0")),
            revision=data.get("revision"),
            capabilities=list(data.get("capabilities", [])),
            manifest=manifest,
            authentication_requirements=str(data.get("authentication_requirements", "none")),
            permissions=list(data.get("permissions", [])),
            trust_level=MCPTrustLevel(data.get("trust_level", MCPTrustLevel.UNKNOWN.value)),
            security_status=SecurityStatus(data.get("security_status", SecurityStatus.UNVALIDATED.value)),
            installation_state=str(data.get("installation_state", "discovered")),
            activation_state=str(data.get("activation_state", "inactive")),
            last_validation=datetime.fromisoformat(data["last_validation"]) if data.get("last_validation") else None,
            provenance=str(data.get("provenance", "discovery")),
            metadata=dict(data.get("metadata", {})),
            product_id=data.get("product_id"),
            workspace_id=data.get("workspace_id"),
        )


@dataclass(slots=True)
class KnowledgeItem:
    """Concise, referenced authoritative technical knowledge with clear provenance."""

    knowledge_id: str
    title: str
    publisher: str
    source_url: str
    source_type: KnowledgeSourceType
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    relevant_section: str = ""
    summary: str = ""
    provenance: str = "research"
    version: str | None = None
    trust_level: SkillTrustLevel = SkillTrustLevel.VERIFIED
    tags: list[str] = field(default_factory=list)
    product_id: str | None = None
    workspace_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "knowledge_id": self.knowledge_id,
            "title": self.title,
            "publisher": self.publisher,
            "source_url": self.source_url,
            "source_type": self.source_type.value if isinstance(self.source_type, KnowledgeSourceType) else str(self.source_type),
            "retrieved_at": self.retrieved_at.isoformat(),
            "relevant_section": self.relevant_section,
            "summary": self.summary,
            "provenance": self.provenance,
            "version": self.version,
            "trust_level": self.trust_level.value if isinstance(self.trust_level, SkillTrustLevel) else str(self.trust_level),
            "tags": list(self.tags),
            "product_id": self.product_id,
            "workspace_id": self.workspace_id,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> KnowledgeItem:
        return cls(
            knowledge_id=str(data["knowledge_id"]),
            title=str(data.get("title", "")),
            publisher=str(data.get("publisher", "")),
            source_url=str(data.get("source_url", "")),
            source_type=KnowledgeSourceType(data.get("source_type", KnowledgeSourceType.OFFICIAL_DOCS.value)),
            retrieved_at=datetime.fromisoformat(data["retrieved_at"]) if isinstance(data.get("retrieved_at"), str) else datetime.now(UTC),
            relevant_section=str(data.get("relevant_section", "")),
            summary=str(data.get("summary", "")),
            provenance=str(data.get("provenance", "research")),
            version=data.get("version"),
            trust_level=SkillTrustLevel(data.get("trust_level", SkillTrustLevel.VERIFIED.value)),
            tags=list(data.get("tags", [])),
            product_id=data.get("product_id"),
            workspace_id=data.get("workspace_id"),
        )


@dataclass(frozen=True, slots=True)
class CapabilityGap:
    """Identified missing capability or procedural knowledge during agent task execution."""

    gap_id: str
    task_id: str
    role: str
    missing_capabilities: tuple[str, ...]
    description: str
    domain: str = "general"
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: str = "open"  # "open", "acquiring", "resolved", "blocked"
    resolution: str | None = None


@dataclass(frozen=True, slots=True)
class AcquisitionEvent:
    """Audit log entry capturing a complete discovery, validation, or policy decision step."""

    event_id: str
    task_id: str | None
    agent_id: str
    resource_type: str  # "skill", "mcp", "knowledge"
    resource_id: str
    action: str  # "discovered", "validated", "rejected", "quarantined", "activated", "reused"
    result: str  # "success", "failed", "blocked"
    reason: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ResourceBudget:
    """Operational constraints to prevent unbounded autonomous acquisition loops."""

    max_candidates: int = 5
    max_evaluations_per_cycle: int = 3
    external_request_timeout: float = 10.0
    research_cooldown_seconds: int = 1800
