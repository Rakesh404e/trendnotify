"""Repository interfaces for platform products and workspaces."""

from __future__ import annotations

from typing import Any, Protocol, Sequence
from .base import Product, ProductStatus
from .workspace import Workspace


class ProductRepository(Protocol):
    """Durable persistence for platform products."""

    def save_product(self, product: Product) -> None: ...
    def get_product(self, product_id: str) -> Product | None: ...
    def list_products(self, *, status: ProductStatus | None = None) -> Sequence[Product]: ...
    def set_product_status(self, product_id: str, status: ProductStatus) -> bool: ...


class WorkspaceRepository(Protocol):
    """Durable persistence for workspaces."""

    def save_workspace(self, workspace: Workspace) -> None: ...
    def get_workspace(self, workspace_id: str) -> Workspace | None: ...
    def list_workspaces(self, *, product_id: str | None = None) -> Sequence[Workspace]: ...
