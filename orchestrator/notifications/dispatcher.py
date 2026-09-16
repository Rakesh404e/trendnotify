"""Channel transport dispatchers for Webhook, Discord, and Telegram."""

from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from typing import Any, Callable, Protocol

from .models import NotificationChannel, NotificationRequest, NotificationResult

logger = logging.getLogger(__name__)


class NotificationSender(Protocol):
    channel: NotificationChannel

    def send(self, request: NotificationRequest, secret: str | None = None) -> NotificationResult: ...


class WebhookSender:
    channel = NotificationChannel.WEBHOOK

    def __init__(self, transport: Callable[[str, bytes, dict[str, str]], tuple[int, str]] | None = None) -> None:
        self.transport = transport or self._default_transport

    def _default_transport(self, url: str, data: bytes, headers: dict[str, str]) -> tuple[int, str]:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def send(self, request: NotificationRequest, secret: str | None = None) -> NotificationResult:
        payload = {
            "title": request.title,
            "message": request.message,
            "topic": request.topic,
            "metadata": dict(request.metadata),
        }
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "TrendNotify-Notifier/1.0"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"

        try:
            status_code, text = self.transport(request.destination, data, headers)
            if 200 <= status_code < 300:
                return NotificationResult(
                    notification_id=request.request_id,
                    channel=self.channel,
                    destination=request.destination,
                    status="sent",
                )
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=f"HTTP {status_code}: {text[:200]}",
            )
        except Exception as exc:
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=str(exc),
            )


class DiscordWebhookSender:
    channel = NotificationChannel.DISCORD

    def __init__(self, transport: Callable[[str, bytes, dict[str, str]], tuple[int, str]] | None = None) -> None:
        self.transport = transport or self._default_transport

    def _default_transport(self, url: str, data: bytes, headers: dict[str, str]) -> tuple[int, str]:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def send(self, request: NotificationRequest, secret: str | None = None) -> NotificationResult:
        embed = {
            "title": f"🚨 Trend Alert: {request.title}",
            "description": request.message[:2000],
            "color": 3447003,
            "footer": {"text": "TrendNotify Autonomous Intelligence"},
        }
        payload = {"username": "TrendNotify", "embeds": [embed]}
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "TrendNotify-Notifier/1.0"}

        try:
            status_code, text = self.transport(request.destination, data, headers)
            if 200 <= status_code < 300 or status_code == 204:
                return NotificationResult(
                    notification_id=request.request_id,
                    channel=self.channel,
                    destination=request.destination,
                    status="sent",
                )
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=f"Discord error HTTP {status_code}: {text[:200]}",
            )
        except Exception as exc:
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=str(exc),
            )


class TelegramSender:
    channel = NotificationChannel.TELEGRAM

    def __init__(self, transport: Callable[[str, bytes, dict[str, str]], tuple[int, str]] | None = None) -> None:
        self.transport = transport or self._default_transport

    def _default_transport(self, url: str, data: bytes, headers: dict[str, str]) -> tuple[int, str]:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def send(self, request: NotificationRequest, secret: str | None = None) -> NotificationResult:
        chat_id = request.destination.strip()
        bot_token = secret or "unconfigured"
        endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"

        text = f"🚨 *{request.title}*\n\n{request.message}"
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "TrendNotify-Notifier/1.0"}

        try:
            status_code, text_resp = self.transport(endpoint, data, headers)
            if 200 <= status_code < 300:
                return NotificationResult(
                    notification_id=request.request_id,
                    channel=self.channel,
                    destination=request.destination,
                    status="sent",
                )
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=f"Telegram error HTTP {status_code}: {text_resp[:200]}",
            )
        except Exception as exc:
            return NotificationResult(
                notification_id=request.request_id,
                channel=self.channel,
                destination=request.destination,
                status="failed",
                error=str(exc),
            )
