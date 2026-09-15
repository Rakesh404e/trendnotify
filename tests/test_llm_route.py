"""Tests for LLM routing capability, OmniRouteCredentialBroker, and LLM router tool."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import unittest
from typing import Any

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import (
    CredentialRequest,
    OmniRouteCredentialBroker,
)
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry


class LLMRouteSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = [
            CapabilityRule(
                Capability.LLM_ROUTE,
                frozenset({"orchestrator", "research", "developer", "qa"}),
                approval_required=False,
                constraints={"endpoint": frozenset({"omniroute-local"})},
            ),
        ]
        self.audit = InMemoryAuditLogger()
        self.broker = OmniRouteCredentialBroker(endpoint="http://127.0.0.1:20128/v1")
        self.coordinator = Orchestrator(
            policy=PolicyEngine(self.rules),
            audit=self.audit,
            credentials=self.broker,
        )
        self.researcher = AgentDescriptor(
            "researcher-1",
            AgentRole.RESEARCH,
            frozenset({Capability.LLM_ROUTE}),
        )
        self.unauthorized_agent = AgentDescriptor(
            "social-agent",
            AgentRole.SOCIAL,
            frozenset({Capability.LLM_ROUTE}),
        )
        self.coordinator.register_agent(self.researcher)
        self.coordinator.register_agent(self.unauthorized_agent)

    def test_authorized_agent_receives_opaque_omniroute_grant(self) -> None:
        request = CredentialRequest.create(
            agent_id=self.researcher.agent_id,
            capability=Capability.LLM_ROUTE,
            purpose="Inference for market trend analysis",
            scope={"endpoint": "omniroute-local"},
        )
        grant = self.coordinator.request_credential(self.researcher.agent_id, request)

        self.assertEqual(grant.reference.provider, "omniroute")
        self.assertTrue(grant.reference.reference_id.startswith("omniroute/local-v1/"))
        self.assertNotIn("api_key", grant.reference.reference_id)
        self.assertNotIn("sk-", grant.reference.reference_id)
        self.assertFalse(grant.is_expired())

    def test_unauthorized_role_is_denied_credential(self) -> None:
        request = CredentialRequest.create(
            agent_id=self.unauthorized_agent.agent_id,
            capability=Capability.LLM_ROUTE,
            purpose="Generate social text",
            scope={"endpoint": "omniroute-local"},
        )
        with self.assertRaises(PermissionError):
            self.coordinator.request_credential(self.unauthorized_agent.agent_id, request)

    def test_invalid_scope_constraint_is_denied(self) -> None:
        request = CredentialRequest.create(
            agent_id=self.researcher.agent_id,
            capability=Capability.LLM_ROUTE,
            purpose="External direct call attempt",
            scope={"endpoint": "remote-untrusted"},
        )
        with self.assertRaises(PermissionError):
            self.coordinator.request_credential(self.researcher.agent_id, request)

    def test_audit_logs_contain_no_secret_values(self) -> None:
        request = CredentialRequest.create(
            agent_id=self.researcher.agent_id,
            capability=Capability.LLM_ROUTE,
            purpose="Analyze trending tokens with bearer token=sk-fake12345",
            scope={"endpoint": "omniroute-local", "api_key": "sk-secret9999"},
        )
        self.coordinator.request_credential(self.researcher.agent_id, request)

        for event in self.audit.events:
            event_str = str(event)
            self.assertNotIn("sk-fake12345", event_str)
            self.assertNotIn("sk-secret9999", event_str)


class LLMRouterToolTests(unittest.TestCase):
    def test_llm_router_tool_execution_mocked(self) -> None:
        mock_response = {
            "id": "gen-12345",
            "model": "openrouter/auto",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "Simulated AI completion via OmniRoute",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
        }

        posted_requests: list[tuple[str, dict[str, Any]]] = []

        def mock_poster(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            posted_requests.append((url, payload))
            return mock_response

        tool = create_llm_router_tool(
            endpoint_url="http://127.0.0.1:20128/v1/chat/completions",
            http_poster=mock_poster,
        )

        coordinator = Orchestrator(
            policy=PolicyEngine([
                CapabilityRule(
                    Capability.LLM_ROUTE,
                    frozenset({"research"}),
                    constraints={"endpoint": frozenset({"omniroute-local"})},
                )
            ]),
            tools=ToolRegistry(),
        )
        coordinator.tools.register(tool)
        agent = AgentDescriptor("researcher", AgentRole.RESEARCH, frozenset({Capability.LLM_ROUTE}))
        coordinator.register_agent(agent)

        args = {
            "messages": [{"role": "user", "content": "Analyze SOL trend"}],
            "model": "openrouter/auto",
            "temperature": 0.7,
        }
        result = coordinator.execute_tool(
            agent.agent_id,
            "llm_router",
            args,
            scope={"endpoint": "omniroute-local"},
        )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["model"], "openrouter/auto")
        self.assertEqual(len(result["choices"]), 1)
        self.assertEqual(
            result["choices"][0]["message"]["content"],
            "Simulated AI completion via OmniRoute",
        )
        self.assertEqual(posted_requests[0][0], "http://127.0.0.1:20128/v1/chat/completions")
        self.assertEqual(posted_requests[0][1]["model"], "openrouter/auto")

    def test_llm_router_tool_validation_error(self) -> None:
        tool = create_llm_router_tool()
        with self.assertRaises(RuntimeError):
            # Orchestrator catches handler ValueError and raises RuntimeError("tool execution failed")
            coordinator = Orchestrator(
                policy=PolicyEngine([
                    CapabilityRule(Capability.LLM_ROUTE, frozenset({"research"}))
                ]),
                tools=ToolRegistry(),
            )
            coordinator.tools.register(tool)
            agent = AgentDescriptor("researcher", AgentRole.RESEARCH, frozenset({Capability.LLM_ROUTE}))
            coordinator.register_agent(agent)
            coordinator.execute_tool(agent.agent_id, "llm_router", {"messages": "not-a-list"})
