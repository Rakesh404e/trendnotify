"""Registry for agent descriptors and handlers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from orchestrator.core.agent import AgentDescriptor, AgentHandler, AgentRole, AgentStatus


@dataclass(frozen=True, slots=True)
class RegisteredAgent:
    descriptor: AgentDescriptor
    handler: AgentHandler | None = None


class AgentRegistry:
    def __init__(self, resolver: Any | None = None) -> None:
        self._agents: dict[str, RegisteredAgent] = {}
        self._resolver = resolver

    def set_resolver(self, resolver: Any) -> None:
        """Attach an EffectiveCapabilityResolver to enable dynamic capability lookup."""
        self._resolver = resolver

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
        if self._resolver:
            self._resolver.invalidate_cache(agent_id)

    def get(self, agent_id: str) -> RegisteredAgent:
        return self._agents[agent_id]

    def get_effective_capabilities(
        self,
        agent_id: str,
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> frozenset[str]:
        """Returns the effective capabilities (declared + approved dynamic) for an agent."""
        if agent_id not in self._agents:
            raise KeyError(f"agent not found: {agent_id}")
        desc = self._agents[agent_id].descriptor
        if self._resolver:
            return self._resolver.get_effective_capabilities(desc, product_id=product_id, workspace_id=workspace_id)
        return desc.capabilities

    def get_effective_descriptor(
        self,
        agent_id: str,
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> AgentDescriptor:
        """Returns a non-mutated copy of the agent descriptor with effective capabilities."""
        if agent_id not in self._agents:
            raise KeyError(f"agent not found: {agent_id}")
        desc = self._agents[agent_id].descriptor
        if self._resolver:
            return self._resolver.get_effective_descriptor(desc, product_id=product_id, workspace_id=workspace_id)
        return desc

    def select(
        self,
        capabilities: frozenset[str],
        role: AgentRole | str | None = None,
        product_id: str | None = None,
        workspace_id: str | None = None,
    ) -> RegisteredAgent | None:
        """Select an active agent whose effective capabilities satisfy the request."""
        for registered in self._agents.values():
            if registered.handler is None or registered.descriptor.status != AgentStatus.ACTIVE:
                continue

            if role is not None and registered.descriptor.role != role:
                continue

            if self._resolver:
                agent_caps = self._resolver.get_effective_capabilities(
                    registered.descriptor,
                    product_id=product_id,
                    workspace_id=workspace_id,
                )
            else:
                agent_caps = registered.descriptor.capabilities

            if capabilities.issubset(agent_caps):
                return registered

        return None

    def all(self) -> tuple[RegisteredAgent, ...]:
        return tuple(self._agents.values())
