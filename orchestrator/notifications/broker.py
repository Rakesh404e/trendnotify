"""Notification Broker enforcing authorization, rate limits, duplicate cooldown, bounded retries, and audit trails."""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from typing import Mapping
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.persistence.interfaces import NotificationRepository
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import CredentialBroker, CredentialRequest
from .dispatcher import DiscordWebhookSender, NotificationSender, TelegramSender, WebhookSender
from .models import NotificationChannel, NotificationRequest, NotificationResult

logger = logging.getLogger(__name__)


def redact_destination(destination: str) -> str:
    if not destination or not isinstance(destination, str):
        return ""
    cleaned = re.sub(r"(discord(?:app)?\.com/api/webhooks/\d+/)[^/?#\s]+", r"\1[REDACTED]", destination)
    cleaned = re.sub(r"(/bot)\d+:[^/?#\s]+/", r"\1[REDACTED]/", cleaned)
    return cleaned


class NotificationBroker:
    """Manages secure notification dispatching without leaking raw credentials."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        notification_repo: NotificationRepository,
        credential_broker: CredentialBroker | None = None,
        senders: Mapping[NotificationChannel, NotificationSender] | None = None,
        rate_limit_per_minute: int = 30,
        cooldown_seconds: int = 1800,
        max_retries: int = 2,
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.notification_repo = notification_repo
        self.credential_broker = credential_broker
        self.rate_limit_per_minute = rate_limit_per_minute
        self.cooldown_seconds = cooldown_seconds
        self.max_retries = max_retries

        self._channel_timestamps: dict[NotificationChannel, list[float]] = defaultdict(list)

        self.senders: dict[NotificationChannel, NotificationSender] = dict(senders or {})
        if NotificationChannel.WEBHOOK not in self.senders:
            self.senders[NotificationChannel.WEBHOOK] = WebhookSender()
        if NotificationChannel.DISCORD not in self.senders:
            self.senders[NotificationChannel.DISCORD] = DiscordWebhookSender()
        if NotificationChannel.TELEGRAM not in self.senders:
            self.senders[NotificationChannel.TELEGRAM] = TelegramSender()

    def _check_rate_limit(self, channel: NotificationChannel) -> bool:
        now = time.time()
        window = [ts for ts in self._channel_timestamps[channel] if now - ts < 60.0]
        self._channel_timestamps[channel] = window
        if len(window) >= self.rate_limit_per_minute:
            return False
        self._channel_timestamps[channel].append(now)
        return True

    def dispatch(
        self,
        request: NotificationRequest,
        *,
        actor_id: str,
        actor_role: str | AgentRole,
        secret_token: str | None = None,
        task_id: str | None = None,
    ) -> NotificationResult:
        role_enum = actor_role if isinstance(actor_role, AgentRole) else AgentRole(actor_role)
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role_enum,
            capabilities=frozenset({Capability.NOTIFICATION_SEND}),
        )

        sanitized_dest = redact_destination(request.destination)
        audit_meta = {
            "notification_id": request.request_id,
            "channel": request.channel.value,
            "destination": sanitized_dest,
            "title": request.title,
            "topic": request.topic,
        }

        # 1. Authorization
        decision = self.policy_engine.evaluate(
            agent=agent_desc,
            capability=Capability.NOTIFICATION_SEND,
            scope={"channel": request.channel.value},
        )
        if not decision.permitted:
            err = f"Authorization denied for notification.send: {decision.reason}"
            logger.warning("Actor %s blocked from notification: %s", actor_id, err)
            res = NotificationResult(
                notification_id=request.request_id,
                channel=request.channel,
                destination=sanitized_dest,
                status="failed",
                error=err,
            )
            self.audit_logger.record(
                actor_id=actor_id,
                action="notification.failed",
                result="denied",
                capability=Capability.NOTIFICATION_SEND,
                task_id=task_id,
                metadata={**audit_meta, "error": err},
            )
            self.notification_repo.save_notification(res, metadata=audit_meta)
            return res

        # 2. Duplicate prevention
        dedup_key = request.dedup_key or f"{request.channel.value}:{request.topic or request.title}:{sanitized_dest}"
        if self.notification_repo.is_duplicate_notification(dedup_key=dedup_key, window_seconds=self.cooldown_seconds):
            logger.info("Notification %s deduplicated within cooldown window", request.request_id)
            res = NotificationResult(
                notification_id=request.request_id,
                channel=request.channel,
                destination=sanitized_dest,
                status="deduplicated",
            )
            self.audit_logger.record(
                actor_id=actor_id,
                action="notification.requested",
                result="deduplicated",
                capability=Capability.NOTIFICATION_SEND,
                task_id=task_id,
                metadata={**audit_meta, "dedup_key": dedup_key},
            )
            return res

        # 3. Rate limiting
        if not self._check_rate_limit(request.channel):
            err = f"Rate limit exceeded for channel {request.channel.value} (limit: {self.rate_limit_per_minute}/min)"
            logger.warning("Notification %s rate limited: %s", request.request_id, err)
            res = NotificationResult(
                notification_id=request.request_id,
                channel=request.channel,
                destination=sanitized_dest,
                status="rate_limited",
                error=err,
            )
            self.audit_logger.record(
                actor_id=actor_id,
                action="notification.failed",
                result="rate_limited",
                capability=Capability.NOTIFICATION_SEND,
                task_id=task_id,
                metadata={**audit_meta, "error": err},
            )
            return res

        # 4. Audit requested
        self.audit_logger.record(
            actor_id=actor_id,
            action="notification.requested",
            result="requested",
            capability=Capability.NOTIFICATION_SEND,
            task_id=task_id,
            metadata=audit_meta,
        )

        sender = self.senders.get(request.channel)
        if not sender:
            err = f"No sender configured for channel: {request.channel.value}"
            res = NotificationResult(
                notification_id=request.request_id,
                channel=request.channel,
                destination=sanitized_dest,
                status="failed",
                error=err,
            )
            self.notification_repo.save_notification(res, metadata=audit_meta)
            return res

        # 5. Dispatch with bounded retry
        attempts = 0
        last_result: NotificationResult | None = None
        while attempts <= self.max_retries:
            attempts += 1
            try:
                res = sender.send(request, secret=secret_token)
                if res.status == "sent":
                    clean_res = NotificationResult(
                        notification_id=res.notification_id,
                        channel=res.channel,
                        destination=sanitized_dest,
                        status="sent",
                        timestamp=res.timestamp,
                    )
                    self.notification_repo.save_notification(clean_res, metadata={**audit_meta, "dedup_key": dedup_key})
                    self.audit_logger.record(
                        actor_id=actor_id,
                        action="notification.sent",
                        result="sent",
                        capability=Capability.NOTIFICATION_SEND,
                        task_id=task_id,
                        metadata=audit_meta,
                    )
                    return clean_res
                last_result = res
            except Exception as exc:
                last_result = NotificationResult(
                    notification_id=request.request_id,
                    channel=request.channel,
                    destination=sanitized_dest,
                    status="failed",
                    error=str(exc),
                )

        final_res = NotificationResult(
            notification_id=request.request_id,
            channel=request.channel,
            destination=sanitized_dest,
            status="failed",
            error=last_result.error if last_result else "Delivery failed after max retries",
        )
        self.notification_repo.save_notification(final_res, metadata=audit_meta)
        self.audit_logger.record(
            actor_id=actor_id,
            action="notification.failed",
            result="failed",
            capability=Capability.NOTIFICATION_SEND,
            task_id=task_id,
            metadata={**audit_meta, "error": final_res.error},
        )
        return final_res
