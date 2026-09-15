"""Specialist Research Agent for autonomous trend and market analysis."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Protocol

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.task import Task, TaskResult
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class ToolExecutor(Protocol):
    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
        approval_id: str | None = None,
        *,
        scope: Mapping[str, object] | None = None,
        task_id: str | None = None,
    ) -> Mapping[str, object]: ...


class ResearchAgent:
    """Autonomous research specialist calling llm_router without raw credentials."""

    def __init__(
        self,
        agent_id: str,
        coordinator: ToolExecutor,
        *,
        default_model: str = "openrouter/auto",
        system_prompt: str | None = None,
    ) -> None:
        self.agent_id = agent_id
        self.coordinator = coordinator
        self.default_model = default_model
        self.system_prompt = system_prompt or (
            "You are an autonomous research specialist for TrendNotify. "
            "Analyze market trends, extract key indicators, and provide structured insights."
        )

    def handle(self, task: Task) -> TaskResult:
        payload = task.payload
        topic = payload.get("topic") or payload.get("query")
        if not topic or not str(topic).strip():
            return TaskResult.failed(
                "Invalid research task: 'topic' or 'query' must not be empty",
                error="missing_topic",
            )

        instructions = payload.get("instructions") or self.system_prompt
        model = str(payload.get("model") or self.default_model)

        messages = [
            {"role": "system", "content": str(instructions)},
            {"role": "user", "content": str(topic)},
        ]

        tool_arguments: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        if "temperature" in payload and payload["temperature"] is not None:
            tool_arguments["temperature"] = payload["temperature"]
        if "max_tokens" in payload and payload["max_tokens"] is not None:
            tool_arguments["max_tokens"] = payload["max_tokens"]

        try:
            response = self.coordinator.execute_tool(
                self.agent_id,
                "llm_router",
                tool_arguments,
                scope={"endpoint": "omniroute-local"},
                task_id=task.task_id,
            )
        except Exception as error:
            logger.warning("ResearchAgent tool execution failed for task %s: %s", task.task_id, error)
            return TaskResult.failed(
                f"LLM router execution failed: {error}",
                error=type(error).__name__,
                topic=str(topic),
            )

        status = response.get("status")
        if status != "succeeded":
            error_message = str(response.get("message", "Unknown LLM router error"))
            return TaskResult.failed(
                f"Research query failed: {error_message}",
                error=response.get("error_type", "RouterError"),
                topic=str(topic),
            )

        choices = response.get("choices", [])
        if not choices or not isinstance(choices, list):
            return TaskResult.failed(
                "LLM response contained no choices",
                error="empty_choices",
                topic=str(topic),
            )

        first_choice = choices[0]
        if isinstance(first_choice, dict) and "message" in first_choice:
            content = first_choice["message"].get("content", "")
        else:
            content = str(first_choice)

        return TaskResult.succeeded(
            f"Research on '{topic}' completed successfully",
            topic=str(topic),
            findings=content,
            model=response.get("model", model),
            usage=response.get("usage", {}),
        )


def create_research_agent(
    coordinator: ToolExecutor,
    agent_id: str = "researcher-1",
    *,
    display_name: str = "TrendNotify Research Agent",
    default_model: str = "openrouter/auto",
) -> tuple[AgentDescriptor, ResearchAgent]:
    descriptor = AgentDescriptor(
        agent_id=agent_id,
        role=AgentRole.RESEARCH,
        capabilities=frozenset({Capability.LLM_ROUTE}),
        display_name=display_name,
    )
    handler = ResearchAgent(
        agent_id=agent_id,
        coordinator=coordinator,
        default_model=default_model,
    )
    return descriptor, handler
