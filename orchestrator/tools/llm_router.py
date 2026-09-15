"""LLM Router tool sending inference requests to local OmniRoute gateway."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from orchestrator.security.capabilities import Capability
from orchestrator.tools.tool_registry import ToolDefinition


DEFAULT_OMNIROUTE_URL = "http://127.0.0.1:20128/v1/chat/completions"


def default_http_post(url: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read().decode("utf-8")
        return json.loads(body)


def create_llm_router_handler(
    endpoint_url: str = DEFAULT_OMNIROUTE_URL,
    http_poster: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
) -> Callable[[Mapping[str, object]], Mapping[str, object]]:
    poster = http_poster or default_http_post

    def handler(arguments: Mapping[str, object]) -> Mapping[str, object]:
        messages = arguments.get("messages")
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages must be a non-empty list of message dicts")

        model = str(arguments.get("model", "openrouter/auto"))
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }

        if "temperature" in arguments and arguments["temperature"] is not None:
            payload["temperature"] = float(arguments["temperature"])
        if "max_tokens" in arguments and arguments["max_tokens"] is not None:
            payload["max_tokens"] = int(arguments["max_tokens"])

        try:
            raw_result = poster(endpoint_url, payload)
        except urllib.error.HTTPError as error:
            error_body = error.read().decode("utf-8", errors="replace") if hasattr(error, "read") else ""
            return {
                "status": "error",
                "error_type": "HTTPError",
                "status_code": error.code,
                "message": f"OmniRoute returned HTTP {error.code}: {error.reason}",
                "body": error_body,
            }
        except Exception as error:
            return {
                "status": "error",
                "error_type": type(error).__name__,
                "message": f"Failed to connect to OmniRoute: {error}",
            }

        choices = raw_result.get("choices", [])
        usage = raw_result.get("usage", {})
        return {
            "status": "succeeded",
            "model": raw_result.get("model", model),
            "choices": choices,
            "usage": usage,
        }

    return handler


def create_llm_router_tool(
    endpoint_url: str = DEFAULT_OMNIROUTE_URL,
    http_poster: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
) -> ToolDefinition:
    return ToolDefinition(
        name="llm_router",
        capability=Capability.LLM_ROUTE,
        description="Route chat completion requests to the local OmniRoute gateway.",
        handler=create_llm_router_handler(endpoint_url, http_poster),
    )
