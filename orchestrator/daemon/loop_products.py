"""Continuous Autonomous Product Operation Loop for TrendNotify Daemon.

Monitors active products in SQLite, evaluates autonomous operating policies,
and drives continuous bounded improvement cycles in the background.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Mapping

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.models import AutonomousMode, ExecutionPhase, ExecutionState
from orchestrator.products.base import Product, ProductStatus
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class AutonomousProductLoop:
    """Supervises active product lifecycles 24/7 in the background daemon."""

    def __init__(
        self,
        *,
        execution_manager: AutonomousExecutionManager,
        product_repo: Any,
        execution_repo: Any,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        tick_interval: float = 10.0,
        cooldown_seconds: float = 30.0,
        max_cycles_per_product: int = 10,
    ) -> None:
        self.execution_manager = execution_manager
        self.product_repo = product_repo
        self.execution_repo = execution_repo
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.tick_interval = tick_interval
        self.cooldown_seconds = cooldown_seconds
        self.max_cycles_per_product = max_cycles_per_product

        self._product_last_cycle: dict[str, float] = {}
        self._product_cycle_count: dict[str, int] = {}
        self._consecutive_errors: dict[str, int] = {}
        self._total_ticks = 0

    @property
    def total_ticks(self) -> int:
        return self._total_ticks

    def tick(self) -> list[str]:
        """Runs a single supervisory pass across all active products."""
        self._total_ticks += 1
        executed_products: list[str] = []

        try:
            products = self.product_repo.list_products(status=ProductStatus.ACTIVE)
        except Exception as err:
            logger.warning("AutonomousProductLoop failed to list products: %s", err)
            return executed_products

        now = time.monotonic()

        for product in products:
            pid = product.product_id
            try:
                state = self.execution_repo.get_execution_state(pid, "default")
                if not state:
                    continue

                # Only run autonomous cycles for products explicitly in AUTONOMOUS mode
                if state.mode != AutonomousMode.AUTONOMOUS:
                    continue

                # Skip if paused, blocked, completed, or waiting for human authorization
                if state.phase in (
                    ExecutionPhase.PAUSED,
                    ExecutionPhase.BLOCKED,
                    ExecutionPhase.WAITING_FOR_AUTHORIZATION,
                ):
                    continue

                # Check cycle budget limit
                cycle_count = self._product_cycle_count.get(pid, 0)
                if cycle_count >= self.max_cycles_per_product:
                    continue

                # Check cooldown and exponential backoff on errors
                last_time = self._product_last_cycle.get(pid, 0.0)
                consecutive_errs = self._consecutive_errors.get(pid, 0)
                backoff_multiplier = 2 ** min(consecutive_errs, 4)
                effective_cooldown = self.cooldown_seconds * backoff_multiplier

                if now - last_time < effective_cooldown:
                    continue

                # Authorize trigger via PolicyEngine
                agent_desc = AgentDescriptor(
                    agent_id="daemon-product-loop",
                    role=AgentRole.OPERATOR,
                    capabilities=frozenset({Capability.OPERATOR_TRIGGER, Capability.PRODUCT_READ}),
                )
                decision = self.policy_engine.evaluate(
                    agent=agent_desc,
                    capability=Capability.OPERATOR_TRIGGER,
                    scope={"product_id": pid, "workspace_id": "default"},
                )
                if not decision.permitted:
                    logger.warning("AutonomousProductLoop trigger denied for %s: %s", pid, decision.reason)
                    continue

                logger.info(
                    "AutonomousProductLoop: executing autonomous cycle for product %s (cycle %d/%d)",
                    pid, cycle_count + 1, self.max_cycles_per_product
                )

                new_state = self.execution_manager.run_cycle(
                    product_id=pid,
                    workspace_id="default",
                    actor_id="daemon-product-loop",
                    actor_role=AgentRole.OPERATOR,
                )

                self._product_last_cycle[pid] = now
                self._product_cycle_count[pid] = cycle_count + 1
                self._consecutive_errors[pid] = 0
                executed_products.append(pid)

                self.audit_logger.record(
                    actor_id="daemon-product-loop",
                    action="product_loop.cycle_executed",
                    result="succeeded",
                    metadata={
                        "product_id": pid,
                        "cycle_count": self._product_cycle_count[pid],
                        "phase": new_state.phase.value if new_state else "unknown",
                    },
                )

            except Exception as loop_err:
                logger.error("AutonomousProductLoop error executing cycle for %s: %s", pid, loop_err)
                self._consecutive_errors[pid] = self._consecutive_errors.get(pid, 0) + 1
                self._product_last_cycle[pid] = now

        return executed_products

    def run_continuous(self, stop_event: threading.Event, tick_interval: float | None = None) -> None:
        """Runs the product loop continuously until stop_event is signaled."""
        interval = tick_interval if tick_interval is not None else self.tick_interval
        logger.info("AutonomousProductLoop continuous execution started (interval=%.1fs).", interval)

        while not stop_event.is_set():
            try:
                self.tick()
            except Exception as unhandled:
                logger.error("AutonomousProductLoop encountered unhandled exception in tick: %s", unhandled)

            stop_event.wait(interval)

        logger.info("AutonomousProductLoop continuous execution stopped.")
