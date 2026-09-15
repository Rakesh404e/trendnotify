"""Security foundation tests using only opaque test fixtures."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import unittest

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import ApprovalRequired, Orchestrator
from orchestrator.core.policy import ApprovalStatus, CapabilityRule, PolicyEngine
from orchestrator.core.task import Task, TaskResult
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.credentials import CredentialRequest
from orchestrator.security.redaction import REDACTED, redact_text, redact_value
from orchestrator.tools.tool_registry import ToolDefinition


class SecurityFoundationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = [
            CapabilityRule("github.read", frozenset({"orchestrator"})),
            CapabilityRule(
                "aws.deploy",
                frozenset({"orchestrator"}),
                approval_required=True,
                constraints={"environment": frozenset({"staging"})},
            ),
            CapabilityRule(
                "secrets.read",
                frozenset({"security", "orchestrator"}),
                approval_required=True,
                denied_roles=frozenset({"developer"}),
            ),
        ]
        self.audit = InMemoryAuditLogger()
        self.coordinator = Orchestrator(
            policy=PolicyEngine(self.rules), audit=self.audit
        )
        self.agent = AgentDescriptor(
            "cto",
            AgentRole.ORCHESTRATOR,
            frozenset({"github.read", "aws.deploy", "secrets.read"}),
        )
        self.coordinator.register_agent(self.agent)

    def test_undeclared_capability_is_denied(self) -> None:
        decision = self.coordinator.policy.evaluate(self.agent, "unknown.operation")
        self.assertFalse(decision.permitted)
        self.assertIn("did not declare", decision.reason)

    def test_no_rule_default_deny(self) -> None:
        developer = AgentDescriptor(
            "developer", AgentRole.DEVELOPER, frozenset({"undeclared.cap"})
        )
        decision = self.coordinator.policy.evaluate(developer, "undeclared.cap")
        self.assertFalse(decision.permitted)
        self.assertIn("default deny", decision.reason)

    def test_unauthorized_and_explicitly_denied_roles_are_blocked(self) -> None:
        developer = AgentDescriptor(
            "developer", AgentRole.DEVELOPER, frozenset({"secrets.read"})
        )
        decision = self.coordinator.policy.evaluate(developer, "secrets.read")
        self.assertFalse(decision.permitted)
        self.assertIn("explicitly denied", decision.reason)

    def test_authorized_capability_is_allowed(self) -> None:
        decision = self.coordinator.policy.evaluate(self.agent, "github.read")
        self.assertTrue(decision.permitted)
        self.assertFalse(decision.approval_required)

    def test_scope_constraints_are_enforced(self) -> None:
        allowed = self.coordinator.policy.evaluate(
            self.agent, "aws.deploy", scope={"environment": "staging"}
        )
        denied = self.coordinator.policy.evaluate(
            self.agent, "aws.deploy", scope={"environment": "production"}
        )
        self.assertTrue(allowed.permitted)
        self.assertFalse(denied.permitted)

    def test_approval_required_capability_is_blocked_without_approval(self) -> None:
        self.coordinator.register_tool(
            ToolDefinition("deploy", "aws.deploy", "test tool", handler=lambda _: {})
        )
        with self.assertRaises(ApprovalRequired):
            self.coordinator.execute_tool(
                "cto", "deploy", {}, scope={"environment": "staging"}
            )

    def test_approved_capability_is_allowed(self) -> None:
        self.coordinator.register_tool(
            ToolDefinition("deploy", "aws.deploy", "test tool", handler=lambda _: {"ok": True})
        )
        request_id = self.coordinator.request_approval(
            "cto", "aws.deploy", reason="release", context={"environment": "staging"}
        )
        self.coordinator.approve_request(request_id, "reviewer", reason="approved")
        result = self.coordinator.execute_tool(
            "cto", "deploy", {}, request_id, scope={"environment": "staging"}
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(
            self.coordinator.approvals.get(request_id).status, ApprovalStatus.APPROVED
        )

    def test_rejected_and_expired_approvals_are_blocked(self) -> None:
        self.coordinator.register_tool(
            ToolDefinition("deploy", "aws.deploy", "test tool", handler=lambda _: {})
        )
        rejected = self.coordinator.request_approval(
            "cto", "aws.deploy", context={"environment": "staging"}
        )
        self.coordinator.reject_request(rejected, "reviewer", reason="not now")
        with self.assertRaises(ApprovalRequired):
            self.coordinator.execute_tool(
                "cto", "deploy", {}, rejected, scope={"environment": "staging"}
            )
        expired = self.coordinator.request_approval(
            "cto",
            "aws.deploy",
            context={"environment": "staging"},
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        self.assertEqual(
            self.coordinator.approvals.get(expired).status, ApprovalStatus.EXPIRED
        )
        with self.assertRaises(ApprovalRequired):
            self.coordinator.execute_tool(
                "cto", "deploy", {}, expired, scope={"environment": "staging"}
            )

    def test_credential_request_requires_authorization(self) -> None:
        limited = AgentDescriptor("limited", AgentRole.QA, frozenset())
        self.coordinator.register_agent(limited)
        request = CredentialRequest.create(
            agent_id="limited", capability="secrets.read", purpose="test"
        )
        with self.assertRaises(PermissionError):
            self.coordinator.request_credential("limited", request)

    def test_credential_grant_represents_scope_and_expiration(self) -> None:
        expiry = datetime.now(UTC) + timedelta(minutes=5)
        request = CredentialRequest.create(
            agent_id="cto",
            capability="aws.deploy",
            purpose="staging deployment",
            scope={"environment": "staging"},
            expires_at=expiry,
            task_id="task-1",
        )
        approval_id = self.coordinator.request_approval(
            "cto", "aws.deploy", context={"environment": "staging"}
        )
        self.coordinator.approve_request(approval_id, "reviewer")
        grant = self.coordinator.request_credential("cto", request, approval_id)
        self.assertEqual(grant.scope["environment"], "staging")
        self.assertEqual(grant.expires_at, expiry)
        self.assertFalse(grant.is_expired())
        self.assertEqual(grant.reference.provider, "unconfigured")

    def test_redaction_removes_sensitive_values_from_normal_data(self) -> None:
        fixture = "redaction-fixture-value"
        self.assertEqual(redact_value({"api_key": fixture})["api_key"], REDACTED)
        self.assertNotIn(fixture, redact_text(f"token={fixture}"))
        task = Task.create("safe", payload={"password": fixture})
        result = TaskResult.succeeded(f"secret={fixture}", token=fixture)
        self.assertNotIn(fixture, str(task.payload))
        self.assertNotIn(fixture, str(result))

    def test_audit_never_contains_sensitive_values_and_tool_is_audited(self) -> None:
        fixture = "redaction-fixture-value"
        self.coordinator.register_tool(
            ToolDefinition(
                "read",
                "github.read",
                "test tool",
                handler=lambda _: {"token": fixture, "status": "ok"},
            )
        )
        result = self.coordinator.execute_tool("cto", "read", {"password": fixture})
        self.assertEqual(result["token"], REDACTED)
        rendered = repr(self.audit.events)
        self.assertNotIn(fixture, rendered)
        actions = [event.action for event in self.audit.events]
        self.assertIn("tool.execution_attempt", actions)
        self.assertIn("tool.execution_result", actions)
        self.assertIn("authorization", actions)


if __name__ == "__main__":
    unittest.main()

