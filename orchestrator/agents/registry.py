"""Registry for agent descriptors and handlers."""

from __future__ import annotations

from dataclasses import dataclass, replace

from orchestrator.core.agent import AgentDescriptor, AgentHandler, AgentRole, AgentStatus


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

    def set_status(self, agent_id: str, status: AgentStatus) -> None:
        if agent_id not in self._agents:
            raise KeyError(f"agent not found: {agent_id}")
        current = self._agents[agent_id]
        updated_descriptor = replace(current.descriptor, status=status)
        self._agents[agent_id] = RegisteredAgent(updated_descriptor, current.handler)

    def get(self, agent_id: str) -> RegisteredAgent:
        return self._agents[agent_id]

    def select(
        self,
        capabilities: frozenset[str],
        role: AgentRole | str | None = None,
    ) -> RegisteredAgent | None:
        for registered in self._agents.values():
            if (
                registered.handler is not None
                and registered.descriptor.status == AgentStatus.ACTIVE
                and capabilities.issubset(registered.descriptor.capabilities)
            ):
                if role is not None and registered.descriptor.role != role:
                    continue
                return registered
        return None

    def all(self) -> tuple[RegisteredAgent, ...]:
        return tuple(self._agents.values())
