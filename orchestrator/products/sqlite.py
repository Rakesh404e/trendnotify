"""SQLite persistence for Products and Workspaces with Objective support."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
from typing import Any

from orchestrator.persistence.sqlite import SQLiteDatabase
from orchestrator.products.base import Product, ProductStatus
from orchestrator.products.objective import ProductObjective
from orchestrator.products.workspace import Workspace
from orchestrator.security.capabilities import Capability


class SQLiteProductRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self._init_tables()

    def _init_tables(self) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS products (
                    product_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    capabilities TEXT NOT NULL,
                    configuration TEXT NOT NULL,
                    workspaces TEXT NOT NULL,
                    objective TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            cursor = self.db._conn.execute("PRAGMA table_info(products)")
            cols = {row["name"] for row in cursor.fetchall()}
            if "objective" not in cols:
                self.db._conn.execute("ALTER TABLE products ADD COLUMN objective TEXT;")

    def save_product(self, product: Product) -> None:
        caps_json = json.dumps([c.value if hasattr(c, "value") else str(c) for c in product.capabilities])
        config_json = json.dumps(dict(product.configuration))
        workspaces_json = json.dumps(list(product.workspaces))
        obj_json = json.dumps(product.objective.to_dict()) if product.objective else None

        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO products (
                    product_id, name, description, version, status,
                    capabilities, configuration, workspaces, objective, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    version = excluded.version,
                    status = excluded.status,
                    capabilities = excluded.capabilities,
                    configuration = excluded.configuration,
                    workspaces = excluded.workspaces,
                    objective = excluded.objective,
                    updated_at = excluded.updated_at;
                """,
                (
                    product.product_id,
                    product.name,
                    product.description,
                    product.version,
                    product.status.value,
                    caps_json,
                    config_json,
                    workspaces_json,
                    obj_json,
                    product.created_at.isoformat(),
                    product.updated_at.isoformat(),
                ),
            )

    def get_product(self, product_id: str) -> Product | None:
        cur = self.db._conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,))
        row = cur.fetchone()
        return self._row_to_product(row) if row else None

    def list_products(self, status: ProductStatus | None = None) -> tuple[Product, ...]:
        query = "SELECT * FROM products WHERE 1=1"
        params: list[Any] = []
        if status:
            query += " AND status = ?"
            params.append(status.value)
        query += " ORDER BY product_id ASC"
        cur = self.db._conn.execute(query, tuple(params))
        return tuple(self._row_to_product(row) for row in cur.fetchall())

    def update_status(self, product_id: str, status: ProductStatus) -> bool:
        with self.db._conn:
            cur = self.db._conn.execute(
                "UPDATE products SET status = ?, updated_at = ? WHERE product_id = ?",
                (status.value, datetime.now(UTC).isoformat(), product_id),
            )
            return cur.rowcount > 0

    def set_product_status(self, product_id: str, status: ProductStatus) -> bool:
        return self.update_status(product_id, status)

    def _row_to_product(self, row: sqlite3.Row) -> Product:
        raw_caps = json.loads(row["capabilities"])
        caps = frozenset(
            Capability(c) if isinstance(c, str) and c in Capability._value2member_map_ else c for c in raw_caps
        )
        obj_raw = json.loads(row["objective"]) if ("objective" in row.keys() and row["objective"]) else None
        obj = ProductObjective.from_dict(obj_raw) if obj_raw else None

        return Product(
            product_id=row["product_id"],
            name=row["name"],
            description=row["description"],
            version=row["version"],
            status=ProductStatus(row["status"]),
            capabilities=caps,
            configuration=json.loads(row["configuration"]),
            workspaces=tuple(json.loads(row["workspaces"])),
            objective=obj,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )


class SQLiteWorkspaceRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self._init_tables()

    def _init_tables(self) -> None:
        with self.db._conn:
            self.db._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_workspace(self, workspace: Workspace) -> None:
        meta_dict = dict(getattr(workspace, "metadata", {}))
        meta_json = json.dumps(meta_dict)
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO workspaces (
                    workspace_id, name, product_id, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id) DO UPDATE SET
                    name = excluded.name,
                    product_id = excluded.product_id,
                    metadata = excluded.metadata;
                """,
                (
                    workspace.workspace_id,
                    workspace.name,
                    workspace.product_id,
                    meta_json,
                    workspace.created_at.isoformat(),
                ),
            )

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        cur = self.db._conn.execute("SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,))
        row = cur.fetchone()
        return self._row_to_workspace(row) if row else None

    def list_workspaces(self, product_id: str | None = None) -> tuple[Workspace, ...]:
        query = "SELECT * FROM workspaces WHERE 1=1"
        params: list[Any] = []
        if product_id:
            query += " AND product_id = ?"
            params.append(product_id)
        query += " ORDER BY workspace_id ASC"
        cur = self.db._conn.execute(query, tuple(params))
        return tuple(self._row_to_workspace(row) for row in cur.fetchall())

    def _row_to_workspace(self, row: sqlite3.Row) -> Workspace:
        meta = json.loads(row["metadata"]) if "metadata" in row.keys() else {}
        return Workspace(
            workspace_id=row["workspace_id"],
            name=row["name"],
            product_id=row["product_id"],
            metadata=meta,
            created_at=datetime.fromisoformat(row["created_at"]),
        )
