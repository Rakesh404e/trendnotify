"""Tool registry; integrations are intentionally not implemented here."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Protocol


class ToolHandler(Protocol):
    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]: ...


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    capability: str
    description: str
    handler: ToolHandler | None = None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition:
        return self._tools[name]

    def all(self) -> tuple[ToolDefinition, ...]:
        return tuple(self._tools.values())
