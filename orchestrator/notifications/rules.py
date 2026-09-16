"""Configurable notification rules, thresholding, and cooldown deduplication."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any

from orchestrator.notifications.models import NotificationChannel
from orchestrator.persistence.interfaces import NotificationRepository
from orchestrator.trends.detector import TrendSignal

logger = logging.getLogger(__name__)
UTC = timezone.utc


@dataclass(frozen=True, slots=True)
class NotificationRule:
    """User-configurable notification policy."""

    enabled: bool = True
    min_score: float = 2.0
    allowed_topics: tuple[str, ...] = ()
    blocked_topics: tuple[str, ...] = ()
    channel: NotificationChannel = NotificationChannel.WEBHOOK
    cooldown_seconds: float = 1800.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "min_score": self.min_score,
            "allowed_topics": list(self.allowed_topics),
            "blocked_topics": list(self.blocked_topics),
            "channel": self.channel.value if hasattr(self.channel, "value") else str(self.channel),
            "cooldown_seconds": self.cooldown_seconds,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NotificationRule:
        chan_raw = data.get("channel", "webhook")
        try:
            chan = NotificationChannel(chan_raw)
        except Exception:
            chan = NotificationChannel.WEBHOOK
        return cls(
            enabled=bool(data.get("enabled", True)),
            min_score=float(data.get("min_score", 2.0)),
            allowed_topics=tuple(str(t).strip().lower() for t in data.get("allowed_topics", []) if str(t).strip()),
            blocked_topics=tuple(str(t).strip().lower() for t in data.get("blocked_topics", []) if str(t).strip()),
            channel=chan,
            cooldown_seconds=float(data.get("cooldown_seconds", 1800.0)),
        )


class NotificationRuleEngine:
    """Enforces notification policies, score limits, topic gates, and cooldowns."""

    def __init__(self, notification_repo: NotificationRepository) -> None:
        self.notification_repo = notification_repo

    def should_notify(
        self,
        signal: TrendSignal,
        rule: NotificationRule | None = None,
        now: float | None = None,
    ) -> tuple[bool, str]:
        r = rule or NotificationRule()
        if not r.enabled:
            return False, "notification_rule_disabled"

        if signal.score < r.min_score:
            return False, f"score_below_rule_threshold: {signal.score:.2f} < {r.min_score:.2f}"

        topic_low = signal.topic.lower()
        if r.blocked_topics and topic_low in r.blocked_topics:
            return False, f"topic_blocked_by_rule: {signal.topic}"

        if r.allowed_topics and topic_low not in r.allowed_topics:
            return False, f"topic_not_in_rule_allowlist: {signal.topic}"

        # Cooldown check against historical notifications
        cur_time = now if now is not None else time.time()
        try:
            recent = self.notification_repo.list_recent(limit=50)
            for item in recent:
                metadata = item.get("metadata") or {}
                if isinstance(metadata, str):
                    try:
                        metadata = json.loads(metadata)
                    except Exception:
                        metadata = {}

                recorded_topic = str(metadata.get("topic") or "").lower()
                if recorded_topic == topic_low or item.get("title", "").lower().endswith(topic_low):
                    sent_at_str = item.get("sent_at") or item.get("created_at")
                    if sent_at_str:
                        try:
                            dt = datetime.fromisoformat(sent_at_str.replace("Z", "+00:00"))
                            elapsed = cur_time - dt.timestamp()
                            if elapsed < r.cooldown_seconds:
                                return False, f"cooldown_active: sent {int(elapsed)}s ago (< {int(r.cooldown_seconds)}s)"
                        except Exception:
                            pass
        except Exception as err:
            logger.warning("Notification cooldown query error: %s", err)

        return True, "approved"
