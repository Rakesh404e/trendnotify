"""Operational failure alerts with cooldown protection and loop prevention."""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import uuid4

from orchestrator.core.agent import AgentRole
from orchestrator.notifications.models import NotificationChannel, NotificationRequest

logger = logging.getLogger(__name__)


class OperationalAlertManager:
    """Dispatches high-severity operational alerts via NotificationBroker with anti-loop protection."""

    def __init__(
        self,
        notification_broker: Any = None,
        destination: str = "https://internal-webhook.example.com/operational-alerts",
        channel: NotificationChannel = NotificationChannel.WEBHOOK,
        cooldown_seconds: float = 1800.0,
    ) -> None:
        self.broker = notification_broker
        self.destination = destination
        self.channel = channel
        self.cooldown_seconds = cooldown_seconds
        self._last_alert_times: dict[str, float] = {}
        self._circuit_open: bool = False

    def emit_alert(self, alert_type: str, title: str, details: str, now: float | None = None) -> bool:
        """Emits an operational alert if not within cooldown and circuit is closed."""
        if self._circuit_open:
            logger.warning("OperationalAlertManager circuit breaker is OPEN; suppressing alert: %s", alert_type)
            return False

        t = now if now is not None else time.time()
        last_t = self._last_alert_times.get(alert_type, 0.0)
        if (t - last_t) < self.cooldown_seconds:
            logger.info("Operational alert '%s' suppressed by cooldown (%ds remaining)", alert_type, int(self.cooldown_seconds - (t - last_t)))
            return False

        if not self.broker:
            logger.info("No notification broker configured for operational alert: %s - %s", title, details)
            self._last_alert_times[alert_type] = t
            return True

        req = NotificationRequest(
            request_id=f"opalert-{uuid4().hex[:8]}",
            channel=self.channel,
            destination=self.destination,
            title=f"[OPERATIONAL ALERT] {title}",
            message=details,
            topic="operational-alert",
            metadata={"alert_type": alert_type},
            dedup_key=f"opalert:{alert_type}",
        )

        try:
            res = self.broker.dispatch(req, actor_id="telemetry", actor_role=AgentRole.ORCHESTRATOR)
            self._last_alert_times[alert_type] = t
            if res.status != "sent":
                logger.warning("Operational alert dispatch returned status: %s", res.status)
                self._circuit_open = True
            else:
                self._circuit_open = False
            return res.status == "sent"
        except Exception as err:
            logger.error("Failed to dispatch operational alert: %s", err)
            self._circuit_open = True
            return False
