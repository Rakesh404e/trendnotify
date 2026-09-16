"""SQLite persistence for Skills, MCP Servers, Knowledge Items, and Acquisition Events."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .models import (
    AcquisitionEvent,
    CapabilityGap,
    InstallationStatus,
    KnowledgeItem,
    KnowledgeSourceType,
    LifecycleStatus,
    MCPCapabilityManifest,
    MCPServer,
    MCPTrustLevel,
    RiskLevel,
    SecurityStatus,
    Skill,
    SkillSourceType,
    SkillTrustLevel,
)


class SQLiteSkillRepository:
    """Stores skills and version snapshots in SQLite."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS skills (
                    skill_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    capabilities_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    version TEXT NOT NULL,
                    revision TEXT,
                    checksum TEXT,
                    trust_level TEXT NOT NULL,
                    security_status TEXT NOT NULL,
                    compatibility_json TEXT NOT NULL,
                    installation_status TEXT NOT NULL,
                    lifecycle_status TEXT NOT NULL,
                    discovered_at TEXT NOT NULL,
                    validated_at TEXT,
                    last_used_at TEXT,
                    usage_count INTEGER DEFAULT 0,
                    success_count INTEGER DEFAULT 0,
                    failure_count INTEGER DEFAULT 0,
                    instructions TEXT,
                    scripts_json TEXT,
                    metadata_json TEXT,
                    product_id TEXT,
                    workspace_id TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS skill_versions (
                    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    skill_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    instructions TEXT,
                    metadata_json TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(skill_id, version)
                )
                """
            )

    def save_skill(self, skill: Skill) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO skills (
                    skill_id, name, description, domain, capabilities_json,
                    source, source_url, source_type, version, revision, checksum,
                    trust_level, security_status, compatibility_json, installation_status,
                    lifecycle_status, discovered_at, validated_at, last_used_at,
                    usage_count, success_count, failure_count, instructions,
                    scripts_json, metadata_json, product_id, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    skill.skill_id,
                    skill.name,
                    skill.description,
                    skill.domain,
                    json.dumps(skill.capabilities),
                    skill.source,
                    skill.source_url,
                    skill.source_type.value if isinstance(skill.source_type, SkillSourceType) else str(skill.source_type),
                    skill.version,
                    skill.revision,
                    skill.checksum,
                    skill.trust_level.value if isinstance(skill.trust_level, SkillTrustLevel) else str(skill.trust_level),
                    skill.security_status.value if isinstance(skill.security_status, SecurityStatus) else str(skill.security_status),
                    json.dumps(skill.compatibility),
                    skill.installation_status.value if isinstance(skill.installation_status, InstallationStatus) else str(skill.installation_status),
                    skill.lifecycle_status.value if isinstance(skill.lifecycle_status, LifecycleStatus) else str(skill.lifecycle_status),
                    skill.discovered_at.isoformat(),
                    skill.validated_at.isoformat() if skill.validated_at else None,
                    skill.last_used_at.isoformat() if skill.last_used_at else None,
                    skill.usage_count,
                    skill.success_count,
                    skill.failure_count,
                    skill.instructions,
                    json.dumps(skill.scripts),
                    json.dumps(skill.metadata),
                    skill.product_id,
                    skill.workspace_id,
                ),
            )
            # Record version snapshot
            conn.execute(
                """
                INSERT OR IGNORE INTO skill_versions (skill_id, version, instructions, metadata_json)
                VALUES (?, ?, ?, ?)
                """,
                (skill.skill_id, skill.version, skill.instructions, json.dumps(skill.metadata)),
            )

    def get_skill(self, skill_id: str) -> Skill | None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        row = conn.execute("SELECT * FROM skills WHERE skill_id = ?", (skill_id,)).fetchone()
        if not row:
            return None
        return self._row_to_skill(row)

    def list_skills(
        self,
        domain: str | None = None,
        status: str | None = None,
        limit: int = 20,
        product_id: str | None = None,
    ) -> list[Skill]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        query = "SELECT * FROM skills WHERE 1=1"
        params: list[Any] = []
        if domain:
            query += " AND domain = ?"
            params.append(domain)
        if status:
            query += " AND lifecycle_status = ?"
            params.append(status)
        if product_id:
            query += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        query += " ORDER BY discovered_at DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_skill(r) for r in rows]

    def search_skills(self, query: str, limit: int = 10, product_id: str | None = None) -> list[Skill]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        like_term = f"%{query}%"
        sql = """
            SELECT * FROM skills
            WHERE (name LIKE ? OR description LIKE ? OR instructions LIKE ?)
        """
        params: list[Any] = [like_term, like_term, like_term]
        if product_id:
            sql += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        sql += " ORDER BY usage_count DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_skill(r) for r in rows]

    def find_by_capability(self, capability: str, product_id: str | None = None) -> Skill | None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        sql = """
            SELECT * FROM skills
            WHERE lifecycle_status = 'activated'
              AND capabilities_json LIKE ?
        """
        params: list[Any] = [f"%\"{capability}\"%"]
        if product_id:
            sql += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        sql += " LIMIT 1"
        row = conn.execute(sql, tuple(params)).fetchone()
        if row:
            return self._row_to_skill(row)
        return None

    def update_status(self, skill_id: str, status: LifecycleStatus) -> bool:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            cur = conn.execute(
                "UPDATE skills SET lifecycle_status = ? WHERE skill_id = ?",
                (status.value if isinstance(status, LifecycleStatus) else str(status), skill_id),
            )
            return cur.rowcount > 0

    def _row_to_skill(self, r: Any) -> Skill:
        return Skill.from_dict({
            "skill_id": r[0],
            "name": r[1],
            "description": r[2],
            "domain": r[3],
            "capabilities": json.loads(r[4]),
            "source": r[5],
            "source_url": r[6],
            "source_type": r[7],
            "version": r[8],
            "revision": r[9],
            "checksum": r[10],
            "trust_level": r[11],
            "security_status": r[12],
            "compatibility": json.loads(r[13]) if r[13] else {},
            "installation_status": r[14],
            "lifecycle_status": r[15],
            "discovered_at": r[16],
            "validated_at": r[17],
            "last_used_at": r[18],
            "usage_count": r[19],
            "success_count": r[20],
            "failure_count": r[21],
            "instructions": r[22],
            "scripts": json.loads(r[23]) if r[23] else {},
            "metadata": json.loads(r[24]) if r[24] else {},
            "product_id": r[25],
            "workspace_id": r[26],
        })


class SQLiteMCPRepository:
    """Stores MCP servers and capability manifests in SQLite."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mcp_servers (
                    mcp_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    source TEXT NOT NULL,
                    repository TEXT NOT NULL,
                    maintainer TEXT NOT NULL,
                    version TEXT NOT NULL,
                    revision TEXT,
                    capabilities_json TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    authentication_requirements TEXT NOT NULL,
                    permissions_json TEXT NOT NULL,
                    trust_level TEXT NOT NULL,
                    security_status TEXT NOT NULL,
                    installation_state TEXT NOT NULL,
                    activation_state TEXT NOT NULL,
                    last_validation TEXT,
                    provenance TEXT NOT NULL,
                    metadata_json TEXT,
                    product_id TEXT,
                    workspace_id TEXT
                )
                """
            )

    def save_mcp(self, mcp: MCPServer) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO mcp_servers (
                    mcp_id, name, description, source, repository, maintainer,
                    version, revision, capabilities_json, manifest_json,
                    authentication_requirements, permissions_json, trust_level,
                    security_status, installation_state, activation_state,
                    last_validation, provenance, metadata_json, product_id, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mcp.mcp_id,
                    mcp.name,
                    mcp.description,
                    mcp.source,
                    mcp.repository,
                    mcp.maintainer,
                    mcp.version,
                    mcp.revision,
                    json.dumps(mcp.capabilities),
                    json.dumps(mcp.manifest.to_dict()) if mcp.manifest else "{}",
                    mcp.authentication_requirements,
                    json.dumps(mcp.permissions),
                    mcp.trust_level.value if isinstance(mcp.trust_level, MCPTrustLevel) else str(mcp.trust_level),
                    mcp.security_status.value if isinstance(mcp.security_status, SecurityStatus) else str(mcp.security_status),
                    mcp.installation_state,
                    mcp.activation_state,
                    mcp.last_validation.isoformat() if mcp.last_validation else None,
                    mcp.provenance,
                    json.dumps(mcp.metadata),
                    mcp.product_id,
                    mcp.workspace_id,
                ),
            )

    def get_mcp(self, mcp_id: str) -> MCPServer | None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        row = conn.execute("SELECT * FROM mcp_servers WHERE mcp_id = ?", (mcp_id,)).fetchone()
        if not row:
            return None
        return self._row_to_mcp(row)

    def list_mcps(self, activation_state: str | None = None, limit: int = 20, product_id: str | None = None) -> list[MCPServer]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        query = "SELECT * FROM mcp_servers WHERE 1=1"
        params: list[Any] = []
        if activation_state:
            query += " AND activation_state = ?"
            params.append(activation_state)
        if product_id:
            query += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        query += " ORDER BY name ASC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_mcp(r) for r in rows]

    def search_mcps(self, query: str, limit: int = 10, product_id: str | None = None) -> list[MCPServer]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        like_term = f"%{query}%"
        sql = """
            SELECT * FROM mcp_servers
            WHERE (name LIKE ? OR description LIKE ? OR capabilities_json LIKE ?)
        """
        params: list[Any] = [like_term, like_term, like_term]
        if product_id:
            sql += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        sql += " LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_mcp(r) for r in rows]

    def find_by_capability(self, capability: str, product_id: str | None = None) -> MCPServer | None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        sql = """
            SELECT * FROM mcp_servers
            WHERE activation_state = 'active'
              AND capabilities_json LIKE ?
        """
        params: list[Any] = [f"%\"{capability}\"%"]
        if product_id:
            sql += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        sql += " LIMIT 1"
        row = conn.execute(sql, tuple(params)).fetchone()
        if row:
            return self._row_to_mcp(row)
        return None

    def update_state(self, mcp_id: str, activation_state: str) -> bool:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            cur = conn.execute(
                "UPDATE mcp_servers SET activation_state = ? WHERE mcp_id = ?",
                (activation_state, mcp_id),
            )
            return cur.rowcount > 0

    def _row_to_mcp(self, r: Any) -> MCPServer:
        return MCPServer.from_dict({
            "mcp_id": r[0],
            "name": r[1],
            "description": r[2],
            "source": r[3],
            "repository": r[4],
            "maintainer": r[5],
            "version": r[6],
            "revision": r[7],
            "capabilities": json.loads(r[8]),
            "manifest": json.loads(r[9]) if r[9] else {},
            "authentication_requirements": r[10],
            "permissions": json.loads(r[11]) if r[11] else [],
            "trust_level": r[12],
            "security_status": r[13],
            "installation_state": r[14],
            "activation_state": r[15],
            "last_validation": r[16],
            "provenance": r[17],
            "metadata": json.loads(r[18]) if r[18] else {},
            "product_id": r[19],
            "workspace_id": r[20],
        })


class SQLiteKnowledgeRepository:
    """Stores extracted authoritative knowledge items in SQLite."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_items (
                    knowledge_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    publisher TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    relevant_section TEXT,
                    summary TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    version TEXT,
                    trust_level TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    product_id TEXT,
                    workspace_id TEXT
                )
                """
            )

    def save_knowledge(self, item: KnowledgeItem) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO knowledge_items (
                    knowledge_id, title, publisher, source_url, source_type,
                    retrieved_at, relevant_section, summary, provenance,
                    version, trust_level, tags_json, product_id, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.knowledge_id,
                    item.title,
                    item.publisher,
                    item.source_url,
                    item.source_type.value if isinstance(item.source_type, KnowledgeSourceType) else str(item.source_type),
                    item.retrieved_at.isoformat(),
                    item.relevant_section,
                    item.summary,
                    item.provenance,
                    item.version,
                    item.trust_level.value if isinstance(item.trust_level, SkillTrustLevel) else str(item.trust_level),
                    json.dumps(item.tags),
                    item.product_id,
                    item.workspace_id,
                ),
            )

    def list_knowledge(self, limit: int = 20, product_id: str | None = None) -> list[KnowledgeItem]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        query = "SELECT * FROM knowledge_items WHERE 1=1"
        params: list[Any] = []
        if product_id:
            query += " AND (product_id = ? OR product_id IS NULL)"
            params.append(product_id)
        query += " ORDER BY retrieved_at DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_knowledge(r) for r in rows]

    def search_knowledge(self, query: str, limit: int = 10) -> list[KnowledgeItem]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        like_term = f"%{query}%"
        sql = """
            SELECT * FROM knowledge_items
            WHERE title LIKE ? OR summary LIKE ? OR relevant_section LIKE ? OR tags_json LIKE ?
            ORDER BY retrieved_at DESC LIMIT ?
        """
        rows = conn.execute(sql, (like_term, like_term, like_term, like_term, limit)).fetchall()
        return [self._row_to_knowledge(r) for r in rows]

    def _row_to_knowledge(self, r: Any) -> KnowledgeItem:
        return KnowledgeItem.from_dict({
            "knowledge_id": r[0],
            "title": r[1],
            "publisher": r[2],
            "source_url": r[3],
            "source_type": r[4],
            "retrieved_at": r[5],
            "relevant_section": r[6],
            "summary": r[7],
            "provenance": r[8],
            "version": r[9],
            "trust_level": r[10],
            "tags": json.loads(r[11]) if r[11] else [],
            "product_id": r[12],
            "workspace_id": r[13],
        })


class SQLiteAcquisitionRepository:
    """Stores capability gaps and acquisition audit trails in SQLite."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS capability_gaps (
                    gap_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    missing_capabilities_json TEXT NOT NULL,
                    description TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    resolution TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS acquisition_events (
                    event_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    agent_id TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    result TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    metadata_json TEXT
                )
                """
            )

    def save_gap(self, gap: CapabilityGap) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO capability_gaps (
                    gap_id, task_id, role, missing_capabilities_json,
                    description, domain, detected_at, status, resolution
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gap.gap_id,
                    gap.task_id,
                    gap.role,
                    json.dumps(gap.missing_capabilities),
                    gap.description,
                    gap.domain,
                    gap.detected_at.isoformat(),
                    gap.status,
                    gap.resolution,
                ),
            )

    def list_gaps(self, status: str | None = None, limit: int = 20) -> list[CapabilityGap]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        query = "SELECT * FROM capability_gaps"
        params: list[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY detected_at DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, tuple(params)).fetchall()
        from datetime import datetime
        return [
            CapabilityGap(
                gap_id=r[0],
                task_id=r[1],
                role=r[2],
                missing_capabilities=tuple(json.loads(r[3])),
                description=r[4],
                domain=r[5],
                detected_at=datetime.fromisoformat(r[6]),
                status=r[7],
                resolution=r[8],
            )
            for r in rows
        ]

    def save_event(self, event: AcquisitionEvent) -> None:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO acquisition_events (
                    event_id, task_id, agent_id, resource_type, resource_id,
                    action, result, reason, timestamp, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.task_id,
                    event.agent_id,
                    event.resource_type,
                    event.resource_id,
                    event.action,
                    event.result,
                    event.reason,
                    event.timestamp.isoformat(),
                    json.dumps(dict(event.metadata)),
                ),
            )

    def list_events(self, limit: int = 25) -> list[AcquisitionEvent]:
        conn = self.db._conn if hasattr(self.db, "_conn") else self.db
        rows = conn.execute(
            "SELECT * FROM acquisition_events ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        from datetime import datetime
        return [
            AcquisitionEvent(
                event_id=r[0],
                task_id=r[1],
                agent_id=r[2],
                resource_type=r[3],
                resource_id=r[4],
                action=r[5],
                result=r[6],
                reason=r[7],
                timestamp=datetime.fromisoformat(r[8]),
                metadata=json.loads(r[9]) if r[9] else {},
            )
            for r in rows
        ]
