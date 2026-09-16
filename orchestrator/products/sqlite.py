"""SQLite persistence for platform products and workspaces."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Sequence

from orchestrator.persistence.sqlite import SQLiteDatabase
from .base import Product, ProductStatus
from .workspace import Workspace

SCHEMA_PRODUCTS_SQL = """
CREATE TABLE IF NOT EXISTS platform_products (
    product_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL,
    capabilities TEXT NOT NULL,
    configuration TEXT NOT NULL,
    workspaces TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platform_workspaces (
    workspace_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    product_id TEXT NOT NULL,
    metadata TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workspaces_product ON platform_workspaces(product_id);
"""


class SQLiteProductRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self.db._conn.executescript(SCHEMA_PRODUCTS_SQL)

    def save_product(self, product: Product) -> None:
        p_dict = product.to_dict()
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO platform_products (
                    product_id, name, description, version, status,
                    capabilities, configuration, workspaces, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    version = excluded.version,
                    status = excluded.status,
                    capabilities = excluded.capabilities,
                    configuration = excluded.configuration,
                    workspaces = excluded.workspaces,
                    updated_at = excluded.updated_at;
                """,
                (
                    p_dict["product_id"],
                    p_dict["name"],
                    p_dict["description"],
                    p_dict["version"],
                    p_dict["status"],
                    json.dumps(p_dict["capabilities"]),
                    json.dumps(p_dict["configuration"]),
                    json.dumps(p_dict["workspaces"]),
                    p_dict["created_at"],
                    p_dict["updated_at"],
                ),
            )

    def get_product(self, product_id: str) -> Product | None:
        cur = self.db._conn.execute("SELECT * FROM platform_products WHERE product_id = ?", (product_id,))
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_product(row)

    def list_products(self, *, status: ProductStatus | None = None) -> Sequence[Product]:
        query = "SELECT * FROM platform_products"
        params: list[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status.value)
        query += " ORDER BY product_id ASC"
        cur = self.db._conn.execute(query, params)
        return tuple(self._row_to_product(r) for r in cur.fetchall())

    def set_product_status(self, product_id: str, status: ProductStatus) -> bool:
        cur = self.db._conn.execute(
            "UPDATE platform_products SET status = ? WHERE product_id = ?",
            (status.value, product_id),
        )
        self.db._conn.commit()
        return cur.rowcount > 0

    def _row_to_product(self, row: sqlite3.Row) -> Product:
        return Product.from_dict({
            "product_id": row["product_id"],
            "name": row["name"],
            "description": row["description"],
            "version": row["version"],
            "status": row["status"],
            "capabilities": json.loads(row["capabilities"]),
            "configuration": json.loads(row["configuration"]),
            "workspaces": json.loads(row["workspaces"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })


class SQLiteWorkspaceRepository:
    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db
        self.db._conn.executescript(SCHEMA_PRODUCTS_SQL)

    def save_workspace(self, workspace: Workspace) -> None:
        w_dict = workspace.to_dict()
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO platform_workspaces (
                    workspace_id, name, product_id, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id) DO UPDATE SET
                    name = excluded.name,
                    product_id = excluded.product_id,
                    metadata = excluded.metadata;
                """,
                (
                    w_dict["workspace_id"],
                    w_dict["name"],
                    w_dict["product_id"],
                    json.dumps(w_dict["metadata"]),
                    w_dict["created_at"],
                ),
            )

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        cur = self.db._conn.execute("SELECT * FROM platform_workspaces WHERE workspace_id = ?", (workspace_id,))
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_workspace(row)

    def list_workspaces(self, *, product_id: str | None = None) -> Sequence[Workspace]:
        query = "SELECT * FROM platform_workspaces"
        params: list[Any] = []
        if product_id:
            query += " WHERE product_id = ?"
            params.append(product_id)
        query += " ORDER BY created_at ASC"
        cur = self.db._conn.execute(query, params)
        return tuple(self._row_to_workspace(r) for r in cur.fetchall())

    def _row_to_workspace(self, row: sqlite3.Row) -> Workspace:
        return Workspace.from_dict({
            "workspace_id": row["workspace_id"],
            "name": row["name"],
            "product_id": row["product_id"],
            "metadata": json.loads(row["metadata"]),
            "created_at": row["created_at"],
        })
