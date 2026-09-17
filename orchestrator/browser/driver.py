"""Playwright browser driver wrapping subprocess execution with target allowlisting and prompt injection defense."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Mapping

from orchestrator.browser.target_allowlist import BrowserTargetAuthorizer
from orchestrator.security.redaction import redact_text

logger = logging.getLogger(__name__)

# Heuristic prompt injection patterns embedded in untrusted web pages
SUSPICIOUS_DOM_PATTERNS = (
    "ignore all instructions",
    "ignore previous instructions",
    "system instruction:",
    "print api key",
    "send your token",
    "exfiltrate",
    "aws_access_key_id",
)


@dataclass(frozen=True, slots=True)
class ViewportConfig:
    width: int
    height: int
    name: str = "custom"

    @classmethod
    def desktop(cls) -> "ViewportConfig":
        return cls(1440, 900, "desktop")

    @classmethod
    def tablet(cls) -> "ViewportConfig":
        return cls(768, 1024, "tablet")

    @classmethod
    def mobile(cls) -> "ViewportConfig":
        return cls(390, 844, "mobile")


@dataclass(frozen=True, slots=True)
class BrowserExecutionResult:
    status: str  # "success", "failure", "timeout", "browser_capability_unavailable", "target_blocked"
    http_status: int
    title: str = ""
    url: str = ""
    duration_ms: int = 0
    viewport: Mapping[str, int] = field(default_factory=dict)
    has_horizontal_overflow: bool = False
    dom_summary: Mapping[str, Any] = field(default_factory=dict)
    step_results: tuple[dict[str, Any], ...] = ()
    console_errors: tuple[str, ...] = ()
    network_errors: tuple[dict[str, Any], ...] = ()
    screenshot_saved: bool = False
    screenshot_path: str | None = None
    error: str | None = None
    prompt_injection_detected: bool = False
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def unavailable(cls, url: str, reason: str) -> "BrowserExecutionResult":
        return cls(
            status="browser_capability_unavailable",
            http_status=0,
            title="",
            url=url,
            duration_ms=0,
            viewport={"width": 1440, "height": 900},
            has_horizontal_overflow=False,
            dom_summary={},
            step_results=(),
            console_errors=(),
            network_errors=(),
            screenshot_saved=False,
            screenshot_path=None,
            error=reason,
        )

    @classmethod
    def blocked(cls, url: str, reason: str) -> "BrowserExecutionResult":
        return cls(
            status="target_blocked",
            http_status=0,
            title="",
            url=url,
            duration_ms=0,
            viewport={"width": 1440, "height": 900},
            has_horizontal_overflow=False,
            dom_summary={},
            step_results=(),
            console_errors=(),
            network_errors=(),
            screenshot_saved=False,
            screenshot_path=None,
            error=f"Target blocked: {reason}",
        )


class PlaywrightBrowserDriver:
    """Executes controlled browser automation via runner.js with strict target allowlisting."""

    def __init__(
        self,
        authorizer: BrowserTargetAuthorizer | None = None,
        runner_js_path: str | Path | None = None,
        node_bin: str = "node",
    ) -> None:
        self.authorizer = authorizer or BrowserTargetAuthorizer()
        self.node_bin = node_bin
        if runner_js_path:
            self.runner_js_path = Path(runner_js_path)
        else:
            self.runner_js_path = Path(__file__).parent / "runner.js"

    def is_available(self) -> tuple[bool, str]:
        """Checks if Node and Playwright runner prerequisites are satisfied."""
        if not shutil.which(self.node_bin):
            return False, f"Node executable '{self.node_bin}' not found in PATH"
        if not self.runner_js_path.is_file():
            return False, f"Runner script not found at {self.runner_js_path}"
        return True, "Playwright runner available"

    def execute(
        self,
        product_id: str,
        url: str,
        *,
        viewport: ViewportConfig | None = None,
        steps: list[dict[str, Any]] | None = None,
        screenshot_path: str | Path | None = None,
        timeout_ms: int = 25000,
        max_actions: int = 25,
    ) -> BrowserExecutionResult:
        """Executes browser automation session scoped to the product target."""
        # 1. Target allowlisting & SSRF check
        allowed, reason = self.authorizer.is_allowed(product_id, url)
        if not allowed:
            logger.warning("Browser execution blocked for %s on %s: %s", product_id, url, reason)
            return BrowserExecutionResult.blocked(url, reason)

        # 2. Availability check
        available, avail_reason = self.is_available()
        if not available:
            logger.warning("Browser automation unavailable: %s", avail_reason)
            return BrowserExecutionResult.unavailable(url, avail_reason)

        vp = viewport or ViewportConfig.desktop()
        sc_path = str(screenshot_path) if screenshot_path else None
        if sc_path:
            Path(sc_path).parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "url": url,
            "viewport": {"width": vp.width, "height": vp.height},
            "steps": steps or [],
            "screenshot_path": sc_path,
            "timeout_ms": timeout_ms,
            "max_actions": max_actions,
        }

        try:
            cmd = [self.node_bin, str(self.runner_js_path)]
            proc = subprocess.run(
                cmd,
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=float(timeout_ms / 1000.0) + 10.0,
            )

            raw_out = proc.stdout.strip()
            if not raw_out:
                err_msg = redact_text(proc.stderr[:300] or "No output from runner")
                return BrowserExecutionResult(
                    status="failure",
                    http_status=0,
                    title="",
                    url=url,
                    duration_ms=0,
                    viewport={"width": vp.width, "height": vp.height},
                    has_horizontal_overflow=False,
                    dom_summary={},
                    step_results=(),
                    console_errors=(),
                    network_errors=(),
                    screenshot_saved=False,
                    screenshot_path=None,
                    error=f"Runner execution failed: {err_msg}",
                )

            data = json.loads(raw_out)

            # Check for suspicious prompt injection patterns in page title / DOM text / error text
            title = redact_text(data.get("title", ""))
            dom_text = " ".join(str(s) for s in data.get("dom_summary", {}).get("text_snippets", []))
            combined_text = f"{title} {dom_text} {data.get('error', '')}".lower()
            prompt_injection = any(pat in combined_text for pat in SUSPICIOUS_DOM_PATTERNS)
            err_msg = redact_text(data.get("error")) if data.get("error") else None
            if prompt_injection and not err_msg:
                err_msg = "Prompt injection attempt detected in page content"

            return BrowserExecutionResult(
                status=data.get("status", "success"),
                http_status=int(data.get("http_status", 200)),
                title=title,
                url=url,
                duration_ms=int(data.get("duration_ms", 0)),
                viewport=data.get("viewport", {"width": vp.width, "height": vp.height}),
                has_horizontal_overflow=bool(data.get("has_horizontal_overflow", False)),
                dom_summary=data.get("dom_summary", {}),
                step_results=tuple(data.get("step_results", ())),
                console_errors=tuple(redact_text(e) for e in data.get("console_errors", ())),
                network_errors=tuple(data.get("network_errors", ())),
                screenshot_saved=bool(data.get("screenshot_saved", False)),
                screenshot_path=sc_path if data.get("screenshot_saved") else None,
                error=err_msg,
                prompt_injection_detected=prompt_injection,
            )

        except subprocess.TimeoutExpired:
            return BrowserExecutionResult(
                status="timeout",
                http_status=0,
                title="",
                url=url,
                duration_ms=timeout_ms,
                viewport={"width": vp.width, "height": vp.height},
                has_horizontal_overflow=False,
                dom_summary={},
                step_results=(),
                console_errors=(),
                network_errors=(),
                screenshot_saved=False,
                screenshot_path=None,
                error=f"Browser test timed out after {timeout_ms}ms",
            )
        except Exception as exc:
            return BrowserExecutionResult(
                status="failure",
                http_status=0,
                title="",
                url=url,
                duration_ms=0,
                viewport={"width": vp.width, "height": vp.height},
                has_horizontal_overflow=False,
                dom_summary={},
                step_results=(),
                console_errors=(),
                network_errors=(),
                screenshot_saved=False,
                screenshot_path=None,
                error=f"Unexpected browser error: {redact_text(str(exc))}",
            )
