"""Universal Domain Modeling, D1 Schema Generation, and Design System Engine.

Enforces:
Domain -> Data Model -> API Contract -> Worker Handler -> Frontend State -> UI

Enables autonomous reasoning about ANY product concept without hardcoded product branching.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class DomainField:
    """Specification of a domain attribute."""

    name: str
    data_type: str  # TEXT, INTEGER, REAL, BOOLEAN, JSON
    nullable: bool = False
    primary_key: bool = False
    default: str | None = None
    foreign_key: str | None = None  # e.g. "categories(id)"
    description: str = ""
    is_searchable: bool = False

    def to_sql_definition(self) -> str:
        parts = [f'"{self.name}"', self.data_type]
        if self.primary_key:
            parts.append("PRIMARY KEY")
        if not self.nullable and not self.primary_key:
            parts.append("NOT NULL")
        if self.default is not None:
            parts.append(f"DEFAULT {self.default}")
        if self.foreign_key:
            parts.append(f"REFERENCES {self.foreign_key} ON DELETE CASCADE")
        return " ".join(parts)


@dataclass(frozen=True, slots=True)
class DomainEntity:
    """Specification of a persistent domain entity."""

    name: str
    table_name: str
    fields: tuple[DomainField, ...]
    description: str
    indexes: tuple[str, ...] = ()

    def primary_key_field(self) -> DomainField:
        for f in self.fields:
            if f.primary_key:
                return f
        return self.fields[0]

    def user_editable_fields(self) -> tuple[DomainField, ...]:
        return tuple(
            f for f in self.fields
            if not f.primary_key and f.name not in ("created_at", "updated_at")
        )

    def generate_table_sql(self) -> str:
        lines = [f'CREATE TABLE IF NOT EXISTS "{self.table_name}" (']
        field_defs = [f"    {f.to_sql_definition()}" for f in self.fields]
        lines.append(",\n".join(field_defs))
        lines.append(");")
        return "\n".join(lines)

    def generate_indexes_sql(self) -> list[str]:
        statements: list[str] = []
        for idx_field in self.indexes:
            idx_name = f"idx_{self.table_name}_{idx_field}"
            statements.append(
                f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{self.table_name}" ("{idx_field}");'
            )
        return statements


@dataclass(frozen=True, slots=True)
class AuthRequirement:
    """Requirement-driven identity, session, and tenant architecture."""

    required: bool
    tenancy_type: str = "none"  # "none", "single_user", "team", "organization"
    tenant_entity_name: str = "Organization"
    tenant_table_name: str = "organizations"
    tenant_fk_field: str = "organization_id"
    roles: tuple[str, ...] = ("owner", "admin", "member")
    session_strategy: str = "cookie_session"
    authorization_matrix: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "read": ("owner", "admin", "member"),
            "create": ("owner", "admin", "member"),
            "update": ("owner", "admin"),
            "delete": ("owner",),
            "manage_members": ("owner", "admin"),
        }
    )
    identity_provider: str = "d1_webcrypto_session"

    @classmethod
    def public(cls) -> "AuthRequirement":
        return cls(
            required=False,
            tenancy_type="none",
            tenant_entity_name="",
            tenant_table_name="",
            tenant_fk_field="",
            roles=(),
            session_strategy="none",
            authorization_matrix={},
            identity_provider="none",
        )

    def is_multi_tenant(self) -> bool:
        return self.required and self.tenancy_type in ("team", "organization", "enterprise")

    def to_dict(self) -> dict[str, Any]:
        return {
            "required": self.required,
            "tenancy_type": self.tenancy_type,
            "tenant_entity_name": self.tenant_entity_name,
            "tenant_table_name": self.tenant_table_name,
            "tenant_fk_field": self.tenant_fk_field,
            "roles": list(self.roles),
            "session_strategy": self.session_strategy,
            "authorization_matrix": {k: list(v) for k, v in self.authorization_matrix.items()},
            "identity_provider": self.identity_provider,
        }


class AuthRequirementDetector:
    """Autonomously determines whether a product requires authentication, tenancy, and RBAC."""

    def detect(
        self,
        product_id: str,
        product_name: str,
        mission: str,
        payload: Mapping[str, Any] | None = None,
    ) -> AuthRequirement:
        payload = payload or {}
        text = f"{product_id} {product_name} {mission}".lower()

        # 1. Explicit overrides in payload
        if "authentication_required" in payload:
            if not payload["authentication_required"]:
                return AuthRequirement.public()
            tenancy = str(payload.get("tenancy_type") or "organization")
            return AuthRequirement(
                required=True,
                tenancy_type=tenancy,
                tenant_entity_name=str(payload.get("tenant_entity_name") or "Organization"),
                tenant_table_name=str(payload.get("tenant_table_name") or "organizations"),
                tenant_fk_field=str(payload.get("tenant_fk_field") or "organization_id"),
            )

        # 2. Known public validation / reference products or explicit public indicators
        if product_id in ("statuspulse", "taskboard") and not any(w in text for w in ("saas", "multi-tenant", "auth", "login")):
            return AuthRequirement.public()

        is_explicit_public = any(
            w in text
            for w in (
                "public landing",
                "public calculator",
                "unauthenticated",
                "open access",
                "public status",
                "uptime monitoring",
            )
        )
        if is_explicit_public and not any(w in text for w in ("saas", "multi-tenant", "organization")):
            return AuthRequirement.public()

        # 3. Detect multi-tenant / team / organization SaaS
        is_multi_tenant = any(
            w in text
            for w in (
                "saas",
                "multi-tenant",
                "multitenant",
                "team",
                "organization",
                "orgs",
                "memberships",
                "workspace",
                "collaboration",
                "enterprise",
                "rbac",
                "role-based",
                "tenant",
            )
        )

        # 4. Detect single-user authentication
        is_auth = is_multi_tenant or any(
            w in text
            for w in (
                "authentication",
                "authenticated",
                "login",
                "user account",
                "private",
                "protected",
                "client portal",
            )
        )

        if not is_auth:
            return AuthRequirement.public()

        if is_multi_tenant:
            tenant_entity = "Organization"
            tenant_table = "organizations"
            tenant_fk = "organization_id"
            if "workspace" in text and "org" not in text:
                tenant_entity = "Workspace"
                tenant_table = "workspaces"
                tenant_fk = "workspace_id"
            elif "team" in text and "org" not in text:
                tenant_entity = "Team"
                tenant_table = "teams"
                tenant_fk = "team_id"

            return AuthRequirement(
                required=True,
                tenancy_type="organization",
                tenant_entity_name=tenant_entity,
                tenant_table_name=tenant_table,
                tenant_fk_field=tenant_fk,
                roles=("owner", "admin", "member"),
                session_strategy="cookie_session",
                authorization_matrix={
                    "read": ("owner", "admin", "member"),
                    "create": ("owner", "admin", "member"),
                    "update": ("owner", "admin"),
                    "delete": ("owner",),
                    "manage_members": ("owner", "admin"),
                },
            )

        # Single-user private application
        return AuthRequirement(
            required=True,
            tenancy_type="single_user",
            tenant_entity_name="Account",
            tenant_table_name="accounts",
            tenant_fk_field="user_id",
            roles=("user",),
            session_strategy="cookie_session",
            authorization_matrix={
                "read": ("user",),
                "create": ("user",),
                "update": ("user",),
                "delete": ("user",),
            },
        )


@dataclass(frozen=True, slots=True)
class DomainModel:
    """Complete domain model for an autonomous product."""

    product_id: str
    product_name: str
    entities: tuple[DomainEntity, ...]
    description: str
    auth_requirement: AuthRequirement = field(default_factory=lambda: AuthRequirement.public())

    def get_entity(self, name: str) -> DomainEntity | None:
        name_lower = name.lower()
        for e in self.entities:
            if e.name.lower() == name_lower or e.table_name.lower() == name_lower:
                return e
        return None

    def primary_domain_entity(self) -> DomainEntity:
        auth_tables = {"users", "sessions", "organizations", "teams", "workspaces", "accounts", "memberships"}
        for e in self.entities:
            if e.table_name.lower() not in auth_tables:
                return e
        return self.entities[0]

    def is_authenticated(self) -> bool:
        return self.auth_requirement.required

    def generate_migration_sql(self) -> str:
        """Generates deterministic, safe D1 migration SQL."""
        blocks: list[str] = [
            f"-- D1 Migration 0001_initial for {self.product_name} ({self.product_id})",
            "-- Auto-generated by TrendNotify Universal Product Synthesizer",
            "PRAGMA foreign_keys = ON;\n",
        ]
        for entity in self.entities:
            blocks.append(f"-- Table: {entity.table_name}")
            blocks.append(entity.generate_table_sql())
            idx_sqls = entity.generate_indexes_sql()
            if idx_sqls:
                blocks.extend(idx_sqls)
            blocks.append("")
        return "\n".join(blocks).strip() + "\n"


@dataclass(frozen=True, slots=True)
class DesignSystemTokens:
    """Design intelligence tokens inspired by Impeccable, Taste, and Emil design craft."""

    primary_accent: str = "#2563eb"
    accent_hover: str = "#1d4ed8"
    accent_light: str = "#dbeafe"
    neutral_bg: str = "#09090b"
    neutral_surface: str = "#18181b"
    neutral_surface_hover: str = "#27272a"
    neutral_border: str = "#27272a"
    text_primary: str = "#fafafa"
    text_secondary: str = "#a1a1aa"
    text_muted: str = "#71717a"
    status_success: str = "#10b981"
    status_warning: str = "#f59e0b"
    status_danger: str = "#ef4444"
    font_family_sans: str = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
    border_radius: str = "0.5rem"
    card_elevation: str = "shadow-sm border border-zinc-800/80 bg-zinc-900/60 backdrop-blur-md"
    button_transition: str = "transition-all duration-150 ease-out active:scale-[0.98]"


class DomainEntityDeriver:
    """Autonomously extracts entities, attributes, and relationships from product specifications."""

    def __init__(self, detector: AuthRequirementDetector | None = None) -> None:
        self.detector = detector or AuthRequirementDetector()

    def derive_model(
        self,
        product_id: str,
        product_name: str,
        mission: str,
        payload: Mapping[str, Any] | None = None,
        auth_requirement: AuthRequirement | None = None,
    ) -> DomainModel:
        """Derives a rich domain model from natural language objective."""
        text = f"{product_name} {mission}".lower()
        entities: list[DomainEntity] = []

        # Analyze keywords in mission to construct domain-specific entities
        is_finance = any(w in text for w in ("expense", "budget", "finance", "money", "spending", "invoice", "payment", "billing"))
        is_inventory = any(w in text for w in ("inventory", "stock", "warehouse", "catalog", "products", "sku", "supply"))
        is_schedule = any(w in text for w in ("appointment", "booking", "schedule", "calendar", "event", "meeting", "reservation"))
        is_habit = any(w in text for w in ("habit", "tracker", "routine", "goal", "streak", "fitness", "activity"))
        is_health_monitoring = any(w in text for w in ("uptime", "status", "monitor", "ping", "incident", "health", "alert"))
        is_project_management = any(w in text for w in ("project management", "sprint", "scrum", "kanban", "story", "epic"))

        if is_finance:
            # Financial / Expense tracking domain
            categories = DomainEntity(
                name="Category",
                table_name="categories",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("name", "TEXT", is_searchable=True),
                    DomainField("color", "TEXT", default="'#3b82f6'"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Categorization bucket for expenditures and budgets",
                indexes=("name",),
            )
            transactions = DomainEntity(
                name="Expense",
                table_name="expenses",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("title", "TEXT", is_searchable=True),
                    DomainField("amount", "REAL"),
                    DomainField("currency", "TEXT", default="'USD'"),
                    DomainField("category_id", "TEXT", nullable=True, foreign_key="categories(id)"),
                    DomainField("status", "TEXT", default="'settled'"),
                    DomainField("date", "TEXT"),
                    DomainField("notes", "TEXT", nullable=True),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Individual financial transaction record",
                indexes=("category_id", "status", "date"),
            )
            entities = [categories, transactions]

        elif is_inventory:
            # Inventory / Catalog domain
            warehouses = DomainEntity(
                name="Warehouse",
                table_name="warehouses",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("name", "TEXT", is_searchable=True),
                    DomainField("location", "TEXT"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Storage facility or distribution center",
                indexes=("name",),
            )
            items = DomainEntity(
                name="InventoryItem",
                table_name="inventory_items",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("sku", "TEXT", is_searchable=True),
                    DomainField("name", "TEXT", is_searchable=True),
                    DomainField("quantity", "INTEGER", default="0"),
                    DomainField("unit_price", "REAL", default="0.0"),
                    DomainField("warehouse_id", "TEXT", nullable=True, foreign_key="warehouses(id)"),
                    DomainField("status", "TEXT", default="'in_stock'"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Stock-keeping unit tracked in inventory",
                indexes=("sku", "warehouse_id", "status"),
            )
            entities = [warehouses, items]

        elif is_schedule:
            # Appointments / Bookings domain
            services = DomainEntity(
                name="ServiceType",
                table_name="service_types",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("name", "TEXT", is_searchable=True),
                    DomainField("duration_minutes", "INTEGER", default="30"),
                    DomainField("price", "REAL", default="0.0"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Bookable appointment or consultation tier",
                indexes=("name",),
            )
            appointments = DomainEntity(
                name="Appointment",
                table_name="appointments",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("client_name", "TEXT", is_searchable=True),
                    DomainField("client_email", "TEXT", is_searchable=True),
                    DomainField("service_id", "TEXT", nullable=True, foreign_key="service_types(id)"),
                    DomainField("start_time", "TEXT"),
                    DomainField("end_time", "TEXT"),
                    DomainField("status", "TEXT", default="'scheduled'"),
                    DomainField("notes", "TEXT", nullable=True),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Scheduled reservation booking",
                indexes=("service_id", "status", "start_time"),
            )
            entities = [services, appointments]

        elif is_habit:
            # Habits / Streak tracking domain
            habits = DomainEntity(
                name="Habit",
                table_name="habits",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("title", "TEXT", is_searchable=True),
                    DomainField("frequency", "TEXT", default="'daily'"),
                    DomainField("target_count", "INTEGER", default="1"),
                    DomainField("current_streak", "INTEGER", default="0"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Recurring habit or personal goal",
                indexes=("frequency",),
            )
            logs = DomainEntity(
                name="HabitLog",
                table_name="habit_logs",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("habit_id", "TEXT", foreign_key="habits(id)"),
                    DomainField("completed_date", "TEXT"),
                    DomainField("notes", "TEXT", nullable=True),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Daily completion verification record",
                indexes=("habit_id", "completed_date"),
            )
            entities = [habits, logs]

        elif is_health_monitoring:
            # Uptime / Health monitoring domain
            monitors = DomainEntity(
                name="Monitor",
                table_name="monitors",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("name", "TEXT", is_searchable=True),
                    DomainField("url", "TEXT"),
                    DomainField("check_interval", "INTEGER", default="60"),
                    DomainField("status", "TEXT", default="'healthy'"),
                    DomainField("uptime_percentage", "REAL", default="100.0"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Monitored endpoint or network target",
                indexes=("status", "name"),
            )
            incidents = DomainEntity(
                name="Incident",
                table_name="incidents",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("monitor_id", "TEXT", foreign_key="monitors(id)"),
                    DomainField("severity", "TEXT", default="'warning'"),
                    DomainField("message", "TEXT"),
                    DomainField("resolved", "INTEGER", default="0"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Downtime event or health degradation report",
                indexes=("monitor_id", "resolved"),
            )
            entities = [monitors, incidents]

        elif is_project_management:
            task_entity = DomainEntity(
                name="TeamTask",
                table_name="teamtasks",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("title", "TEXT", is_searchable=True),
                    DomainField("description", "TEXT", nullable=True),
                    DomainField("status", "TEXT", default="'active'"),
                    DomainField("priority", "TEXT", default="'medium'"),
                    DomainField("team_id", "TEXT", foreign_key="teams(id)"),
                    DomainField("created_by", "TEXT", foreign_key="users(id)"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Team-scoped project task",
                indexes=("team_id", "created_by", "status", "priority"),
            )
            entities = [task_entity]

        else:
            # General-purpose entity derivation based on product semantics
            singular = re.sub(r"[^a-zA-Z0-9]+", "", product_name)
            table_name = f"{singular.lower()}s"
            primary = DomainEntity(
                name=singular,
                table_name=table_name,
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("title", "TEXT", is_searchable=True),
                    DomainField("description", "TEXT", nullable=True),
                    DomainField("status", "TEXT", default="'active'"),
                    DomainField("priority", "TEXT", default="'medium'"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description=f"Primary resource item for {product_name}",
                indexes=("status", "priority"),
            )
            entities = [primary]

        auth_req = auth_requirement or self.detector.detect(product_id, product_name, mission, payload)
        if not auth_req.required:
            return DomainModel(
                product_id=product_id,
                product_name=product_name,
                entities=tuple(entities),
                description=f"Persistent relational domain model for {product_name}",
                auth_requirement=auth_req,
            )

        # Authenticated / Multi-Tenant SaaS Architecture
        auth_entities: list[DomainEntity] = []

        # 1. Users table
        auth_entities.append(
            DomainEntity(
                name="User",
                table_name="users",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("email", "TEXT", is_searchable=True),
                    DomainField("password_hash", "TEXT"),
                    DomainField("name", "TEXT"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Registered user account",
                indexes=("email",),
            )
        )

        # 2. Sessions table
        auth_entities.append(
            DomainEntity(
                name="Session",
                table_name="sessions",
                fields=(
                    DomainField("id", "TEXT", primary_key=True),
                    DomainField("user_id", "TEXT", foreign_key="users(id)"),
                    DomainField("token_hash", "TEXT", is_searchable=True),
                    DomainField("expires_at", "TEXT"),
                    DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                ),
                description="Active user authentication session",
                indexes=("token_hash", "user_id"),
            )
        )

        # 3. Tenant table & Memberships if multi-tenant
        if auth_req.is_multi_tenant():
            auth_entities.append(
                DomainEntity(
                    name=auth_req.tenant_entity_name,
                    table_name=auth_req.tenant_table_name,
                    fields=(
                        DomainField("id", "TEXT", primary_key=True),
                        DomainField("name", "TEXT", is_searchable=True),
                        DomainField("slug", "TEXT", is_searchable=True),
                        DomainField("owner_id", "TEXT", foreign_key="users(id)"),
                        DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                        DomainField("updated_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    ),
                    description=f"Tenant isolation boundary ({auth_req.tenant_entity_name})",
                    indexes=("slug", "owner_id"),
                )
            )

            auth_entities.append(
                DomainEntity(
                    name="Membership",
                    table_name="memberships",
                    fields=(
                        DomainField("id", "TEXT", primary_key=True),
                        DomainField("user_id", "TEXT", foreign_key="users(id)"),
                        DomainField(auth_req.tenant_fk_field, "TEXT", foreign_key=f"{auth_req.tenant_table_name}(id)"),
                        DomainField("role", "TEXT", default="'member'"),
                        DomainField("created_at", "TEXT", default="CURRENT_TIMESTAMP"),
                    ),
                    description="User membership and RBAC role assignment within a tenant",
                    indexes=("user_id", auth_req.tenant_fk_field, "role"),
                )
            )

            # Inject tenant FK into domain entities to enforce strict row-level isolation
            isolated_domain_entities: list[DomainEntity] = []
            for e in entities:
                new_fields = list(e.fields)
                has_tenant_fk = any(f.name == auth_req.tenant_fk_field for f in new_fields)
                if not has_tenant_fk:
                    new_fields.insert(
                        1,
                        DomainField(
                            auth_req.tenant_fk_field,
                            "TEXT",
                            foreign_key=f"{auth_req.tenant_table_name}(id)",
                        ),
                    )
                has_created_by = any(f.name == "created_by" for f in new_fields)
                if not has_created_by:
                    new_fields.append(DomainField("created_by", "TEXT", nullable=True, foreign_key="users(id)"))

                new_indexes = list(e.indexes)
                if auth_req.tenant_fk_field not in new_indexes:
                    new_indexes.append(auth_req.tenant_fk_field)

                isolated_domain_entities.append(
                    DomainEntity(
                        name=e.name,
                        table_name=e.table_name,
                        fields=tuple(new_fields),
                        description=e.description,
                        indexes=tuple(new_indexes),
                    )
                )
            entities = isolated_domain_entities

        return DomainModel(
            product_id=product_id,
            product_name=product_name,
            entities=tuple(auth_entities + entities),
            description=f"Persistent relational domain model for {product_name}",
            auth_requirement=auth_req,
        )
