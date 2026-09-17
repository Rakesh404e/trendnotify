"""LLM Router tool sending inference requests to local OmniRoute gateway."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from orchestrator.security.capabilities import Capability
from orchestrator.tools.tool_registry import ToolDefinition


DEFAULT_OMNIROUTE_URL = os.environ.get("TRENDNOTIFY_OMNIROUTE_URL", "http://127.0.0.1:20128/v1/chat/completions")
DEFAULT_LLM_MODEL = os.environ.get("TRENDNOTIFY_LLM_MODEL", "openrouter/free")


def default_http_post(
    url: str,
    payload: dict[str, Any],
    timeout: float = 30.0,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read().decode("utf-8")
        return json.loads(body)


def create_llm_router_handler(
    endpoint_url: str = DEFAULT_OMNIROUTE_URL,
    http_poster: Callable[..., dict[str, Any]] | None = None,
    default_model: str = DEFAULT_LLM_MODEL,
) -> Callable[[Mapping[str, object]], Mapping[str, object]]:
    poster = http_poster or default_http_post

    def handler(arguments: Mapping[str, object]) -> Mapping[str, object]:
        messages = arguments.get("messages")
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages must be a non-empty list of message dicts")

        requested_model = arguments.get("model")
        if not requested_model:
            model = default_model
        else:
            model = str(requested_model)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }

        if "temperature" in arguments and arguments["temperature"] is not None:
            payload["temperature"] = float(arguments["temperature"])
        if "max_tokens" in arguments and arguments["max_tokens"] is not None:
            payload["max_tokens"] = int(arguments["max_tokens"])
        if "response_format" in arguments and arguments["response_format"] is not None:
            payload["response_format"] = arguments["response_format"]

        extra_headers: dict[str, str] = {}
        if "auth_token" in arguments and arguments["auth_token"]:
            extra_headers["Authorization"] = f"Bearer {arguments['auth_token']}"

        try:
            # Check if poster accepts headers argument
            try:
                raw_result = poster(endpoint_url, payload, headers=extra_headers)
            except TypeError:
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
    http_poster: Callable[..., dict[str, Any]] | None = None,
    default_model: str = DEFAULT_LLM_MODEL,
) -> ToolDefinition:
    return ToolDefinition(
        name="llm_router",
        capability=Capability.LLM_ROUTE,
        description="Route chat completion requests to the local OmniRoute gateway.",
        handler=create_llm_router_handler(endpoint_url, http_poster, default_model),
    )
