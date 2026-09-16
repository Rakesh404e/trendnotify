"""Dynamic capability resolution layer respecting immutability, policy, and product/workspace boundaries."""

from __future__ import annotations

from dataclasses import replace
import logging
from typing import Any, Mapping

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.skills.models import (
    LifecycleStatus,
    SecurityStatus,
    SkillTrustLevel,
)

logger = logging.getLogger(__name__)


class EffectiveCapabilityResolver:
    """Calculates effective capabilities from declared agent capabilities plus approved dynamic skills."""

    def __init__(
        self,
        skill_repo: Any | None = None,
        policy_engine: Any | None = None,
        audit_logger: Any | None = None,
    ) -> None:
        self.skill_repo = skill_repo
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self._cache: dict[tuple[str, str | None, str | None], frozenset[str]] = {}

    def invalidate_cache(self, agent_id: str | None = None) -> None:
        """Invalidate cached effective capabilities after skill activation, quarantine, or role change."""
        if agent_id:
            to_remove = [k for k in self._cache if k[0] == agent_id]
            for k in to_remove:
                self._cache.pop(k, None)
        else:
            self._cache.clear()
        logger.debug("EffectiveCapabilityResolver cache invalidated (agent_id=%s)", agent_id)

    def get_effective_capabilities(
        self,
        descriptor: AgentDescriptor,
        product_id: str | None = None,
        workspace_id: str | None = None,
        task_context: Mapping[str, Any] | None = None,
    ) -> frozenset[str]:
        """Calculates declared capabilities + approved dynamic capabilities in scope."""
        # 1. Start with static immutable declared capabilities
        declared = descriptor.capabilities

        # 2. If no skill repository is present, effective capabilities are declared capabilities
        if not self.skill_repo:
            return declared

        cache_key = (descriptor.agent_id, product_id, workspace_id)
        if cache_key in self._cache:
            return self._cache[cache_key]

        dynamic_caps: set[str] = set()

        # 3. Retrieve activated skills
        try:
            active_skills = self.skill_repo.list_skills(status="activated", product_id=product_id)
        except Exception as e:
            logger.warning("Failed to list active skills for capability resolution: %s", e)
            active_skills = []

        for skill in active_skills:
            # Lifecycle status must be ACTIVATED
            if skill.lifecycle_status != LifecycleStatus.ACTIVATED:
                continue

            # Trust level must not be QUARANTINED or REJECTED
            if skill.trust_level in (SkillTrustLevel.QUARANTINED, SkillTrustLevel.REJECTED):
                continue

            # Security status must be VALIDATED
            if skill.security_status != SecurityStatus.VALIDATED:
                continue

            # Product isolation check
            if skill.product_id is not None and skill.product_id != product_id:
                continue

            # Workspace isolation check
            if skill.workspace_id is not None and skill.workspace_id != workspace_id:
                continue

            # Role restriction check from skill metadata
            meta = skill.metadata if isinstance(skill.metadata, dict) else {}
            allowed_roles = meta.get("allowed_roles")
            if allowed_roles:
                role_vals = {r.value if isinstance(r, AgentRole) else str(r) for r in allowed_roles}
                if descriptor.role.value not in role_vals:
                    continue

            target_role = meta.get("target_role")
            if target_role:
                tr_val = target_role.value if isinstance(target_role, AgentRole) else str(target_role)
                if descriptor.role.value != tr_val:
                    continue

            # Policy engine rule evaluation for each capability
            for cap in skill.capabilities:
                if self.policy_engine and hasattr(self.policy_engine, "_rules"):
                    rule = self.policy_engine._rules.get(cap)
                    if rule is not None:
                        # If a policy rule exists, check if agent role is denied
                        if descriptor.role.value in rule.denied_roles:
                            continue
                        if rule.allowed_roles and descriptor.role.value not in rule.allowed_roles:
                            continue

                dynamic_caps.add(cap)

        effective = declared | frozenset(dynamic_caps)
        self._cache[cache_key] = effective
        return effective

    def get_effective_descriptor(
        self,
        descriptor: AgentDescriptor,
        product_id: str | None = None,
        workspace_id: str | None = None,
        task_context: Mapping[str, Any] | None = None,
    ) -> AgentDescriptor:
        """Returns a non-mutated copy of the descriptor with effective capabilities."""
        effective_caps = self.get_effective_capabilities(
            descriptor,
            product_id=product_id,
            workspace_id=workspace_id,
            task_context=task_context,
        )
        return replace(descriptor, capabilities=effective_caps)
