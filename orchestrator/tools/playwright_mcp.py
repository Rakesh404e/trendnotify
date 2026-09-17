"""Playwright MCP agent tool for browser interaction during development and debugging.

Coexists with the platform's BrowserQAEngine (which is the controlled verification layer).
Enforces BrowserTargetAuthorizer and SSRF prevention.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from orchestrator.browser.driver import PlaywrightBrowserDriver
from orchestrator.browser.target_allowlist import BrowserTargetAuthorizer
from orchestrator.security.capabilities import Capability
from orchestrator.tools.tool_registry import ToolDefinition

logger = logging.getLogger(__name__)


class PlaywrightMCPTool:
    """Agent tool providing safe Playwright browser automation workflows."""

    def __init__(
        self,
        driver: PlaywrightBrowserDriver | None = None,
        authorizer: BrowserTargetAuthorizer | None = None,
    ) -> None:
        self.driver = driver or PlaywrightBrowserDriver()
        self.authorizer = authorizer or BrowserTargetAuthorizer()

    def execute_action(self, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        """Executes a browser workflow step with strict SSRF authorization."""
        url = str(arguments.get("url") or "")
        action = str(arguments.get("action") or "navigate").lower()
        product_id = str(arguments.get("product_id") or "default")

        # 1. Authorize Target URL if navigating or opening
        if url:
            auth_res = self.authorizer.is_authorized(url, product_id)
            if not auth_res.permitted:
                logger.warning("PlaywrightMCP: blocked unauthorized target %s (%s)", url, auth_res.reason)
                return {
                    "success": False,
                    "error": "unauthorized_target",
                    "reason": auth_res.reason,
                    "url": url,
                }

        # 2. Map Action to Driver Steps
        steps: list[dict[str, Any]] = []
        if action in ("navigate", "open"):
            steps.append({"action": "wait", "timeout": 500})
        elif action == "click":
            selector = str(arguments.get("selector") or "button")
            steps.append({"action": "click", "selector": selector})
        elif action == "type":
            selector = str(arguments.get("selector") or "input")
            text = str(arguments.get("text") or "")
            steps.append({"action": "type", "selector": selector, "text": text})
        elif action == "scroll":
            steps.append({"action": "scroll", "direction": arguments.get("direction", "down")})
        elif action == "inspect_dom":
            steps.append({"action": "wait", "timeout": 200})

        # 3. Execute with driver
        res = self.driver.execute_session(
            target_url=url,
            product_id=product_id,
            viewport="desktop",
            steps=steps,
            capture_screenshot=bool(arguments.get("screenshot", False)),
        )

        return {
            "success": res.status in ("success", "verified", "issues_detected"),
            "status": res.status,
            "url": res.final_url or url,
            "title": res.page_title,
            "dom_summary": {
                "buttons": res.buttons_count,
                "inputs": res.inputs_count,
                "modals": res.modals_count,
                "links": res.links_count,
            },
            "console_errors": list(res.console_errors),
            "network_errors": list(res.network_errors),
            "screenshot_path": res.screenshot_path,
        }


def create_playwright_mcp_tool(
    driver: PlaywrightBrowserDriver | None = None,
    authorizer: BrowserTargetAuthorizer | None = None,
) -> ToolDefinition:
    """Creates the Playwright MCP ToolDefinition for registration in ToolRegistry."""
    tool_impl = PlaywrightMCPTool(driver, authorizer)

    def handler(arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        return tool_impl.execute_action(arguments)

    return ToolDefinition(
        name="browser_action",
        capability=Capability.PLAYWRIGHT_EXEC.value,
        description="Interact with authorized web application in headless browser (navigate, click, type, screenshot, inspect)",
        handler=handler,
    )
