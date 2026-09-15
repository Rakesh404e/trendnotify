"""Composition root for the orchestrator foundation."""

from __future__ import annotations

from pathlib import Path

from .config import load_configuration
from .core.orchestrator import Orchestrator
from .core.policy import PolicyEngine
from .logging import configure_logging


def build_orchestrator(config_dir: Path | None = None) -> Orchestrator:
    """Build the coordinator from declarative configuration."""
    configure_logging()
    directory = config_dir or Path(__file__).resolve().parents[1] / "config"
    configuration = load_configuration(directory)
    return Orchestrator(policy=PolicyEngine(list(configuration.policy_rules)))
