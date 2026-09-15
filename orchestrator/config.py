"""Configuration loading with no runtime dependency on a YAML parser.

Configuration files use JSON syntax, which is valid YAML 1.2, while retaining
the project's existing .yaml filenames.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .core.policy import CapabilityRule


@dataclass(frozen=True, slots=True)
class ApplicationConfig:
    policy_rules: tuple[CapabilityRule, ...]
    agents: tuple[dict[str, Any], ...]


def _load_document(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} must contain JSON-compatible YAML") from error
    if not isinstance(document, dict):
        raise ValueError(f"{path} must contain an object")
    return document


def load_configuration(config_dir: Path) -> ApplicationConfig:
    policies = _load_document(config_dir / "policies.yaml")
    agents = _load_document(config_dir / "agents.yaml")
    rules = tuple(
        CapabilityRule(
            capability=item["capability"],
            allowed_roles=frozenset(item["allowed_roles"]),
            denied_roles=frozenset(item.get("denied_roles", [])),
            approval_required=bool(item.get("approval_required", False)),
            constraints={key: frozenset(values) for key, values in item.get("constraints", {}).items()},
        )
        for item in policies.get("policies", [])
    )
    configured_agents = agents.get("agents", [])
    if not isinstance(configured_agents, list):
        raise ValueError("agents must be a list")
    return ApplicationConfig(rules, tuple(configured_agents))
