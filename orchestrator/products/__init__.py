"""Platform products and multi-tenant workspace architecture."""

from .base import Product, ProductDescriptor, ProductRegistry, ProductStatus
from .interfaces import ProductRepository, WorkspaceRepository
from .sqlite import SQLiteProductRepository, SQLiteWorkspaceRepository
from .workspace import Workspace, WorkspaceContext

__all__ = [
    "Product",
    "ProductDescriptor",
    "ProductRegistry",
    "ProductRepository",
    "ProductStatus",
    "SQLiteProductRepository",
    "SQLiteWorkspaceRepository",
    "Workspace",
    "WorkspaceContext",
    "WorkspaceRepository",
]
