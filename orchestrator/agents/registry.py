"""Registry for agent descriptors and handlers."""

from __future__ import annotations

from dataclasses import dataclass

from orchestrator.core.agent import AgentDescriptor, AgentHandler


@dataclass(frozen=True, slots=True)
class RegisteredAgent:
    descriptor: AgentDescriptor
    handler: AgentHandler | None = None


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, RegisteredAgent] = {}

    def register(
        self, descriptor: AgentDescriptor, handler: AgentHandler | None = None
    ) -> None:
        if descriptor.agent_id in self._agents:
            raise ValueError(f"agent already registered: {descriptor.agent_id}")
        self._agents[descriptor.agent_id] = RegisteredAgent(descriptor, handler)

    def get(self, agent_id: str) -> RegisteredAgent:
        return self._agents[agent_id]

    def select(self, capabilities: frozenset[str]) -> RegisteredAgent | None:
        for registered in self._agents.values():
            if (
                registered.handler is not None
                and capabilities.issubset(registered.descriptor.capabilities)
            ):
                return registered
        return None

    def all(self) -> tuple[RegisteredAgent, ...]:
        return tuple(self._agents.values())
