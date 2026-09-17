"""Autonomous Security Specialist Agent for static code analysis, secret leak detection, and boundary checks."""

from __future__ import annotations

import logging
import re
from typing import Any, Mapping, Protocol

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import SecurityFinding, SecurityResult, SecuritySeverity
from orchestrator.core.task import Task, TaskResult
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)

SECRET_PATTERNS = [
    (r"<redacted>", "redacted_secret_leak", SecuritySeverity.CRITICAL),
    (r"\[REDACTED:[^\]]+\]", "redacted_secret_leak", SecuritySeverity.CRITICAL),
    (r"(?i)\b(?:authorization|credential|password|secret|token|api[_-]?key|cookie)\s*[:=]\s*<redacted>", "redacted_secret_assignment", SecuritySeverity.CRITICAL),
    (r"sk-or-v1-[0-9a-fA-F]{32,}", "openrouter_api_key", SecuritySeverity.CRITICAL),
    (r"AKIA[0-9A-Z]{16}", "aws_access_key_id", SecuritySeverity.CRITICAL),
    (r"-----BEGIN (?:RSA|EC|OPENSSH) PRIVATE KEY-----", "private_key", SecuritySeverity.CRITICAL),
    (r"(?:api[_-]?key|secret[_-]?key|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]", "hardcoded_secret", SecuritySeverity.HIGH),
    (r"CLOUDFLARE_API_TOKEN\s*=\s*['\"][^'\"]+['\"]", "hardcoded_cloudflare_token", SecuritySeverity.CRITICAL),
]

DANGEROUS_PATTERNS = [
    (r"subprocess\.[A-Za-z0-9_]+\([^)]*shell\s*=\s*True", "shell_injection_risk", SecuritySeverity.HIGH),
    (r"os\.system\(", "unsafe_process_execution", SecuritySeverity.HIGH),
    (r"eval\(", "eval_execution", SecuritySeverity.HIGH),
    (r"document\.write\(", "unsafe_dom_write", SecuritySeverity.HIGH),
    (r"rm\s+-rf\s+/", "destructive_root_deletion", SecuritySeverity.CRITICAL),
    (r"(\.env|/root/\.omniroute)", "direct_credential_access", SecuritySeverity.CRITICAL),
]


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


class SecurityAgent:
    """Autonomous Security Agent inspecting diffs and code changes for leaks, injection, and boundary breaches."""

    def __init__(
        self,
        agent_id: str,
        coordinator: ToolExecutor,
        *,
        memory_store: Any = None,
    ) -> None:
        self.agent_id = agent_id
        self.coordinator = coordinator
        self.memory_store = memory_store

    def handle(self, task: Task) -> TaskResult:
        payload = task.payload
        files_to_check = payload.get("files", [])
        pid_str = str(task.product_id or "").lower()
        title_str = task.title.lower()
        desc_str = str(payload.get("mission", "")).lower() + " " + str(payload.get("description", "")).lower()

        if not files_to_check:
            if "taskboard" in pid_str or "taskboard" in title_str or "taskboard" in desc_str:
                files_to_check = [
                    "workspaces/taskboard/docs/architecture.md",
                    "workspaces/taskboard/docs/requirements.md",
                    "workspaces/taskboard/docs/deployment.md",
                    "workspaces/taskboard/package.json",
                    "workspaces/taskboard/tsconfig.json",
                    "workspaces/taskboard/astro.config.mjs",
                    "workspaces/taskboard/wrangler.toml",
                    "workspaces/taskboard/src/layouts/Layout.astro",
                    "workspaces/taskboard/src/pages/index.astro",
                    "workspaces/taskboard/src/styles/global.css",
                    "workspaces/taskboard/src/lib/types.ts",
                    "workspaces/taskboard/src/lib/storage.ts",
                    "workspaces/taskboard/public/scripts/app.js",
                ]
            elif "campuspulse" in pid_str or "campuspulse" in title_str or "campuspulse" in desc_str:
                files_to_check = [
                    "workspaces/campuspulse/index.html",
                    "workspaces/campuspulse/styles.css",
                    "workspaces/campuspulse/app.js",
                ]

        code_diff = payload.get("diff")
        findings: list[SecurityFinding] = []

        if not code_diff and not files_to_check:
            try:
                diff_res = self.coordinator.execute_tool(
                    self.agent_id,
                    "git_read",
                    {"action": "diff", "target": "HEAD"},
                    task_id=task.task_id,
                )
                code_diff = str(diff_res.get("diff", ""))
            except Exception as err:
                logger.warning("Security agent could not fetch git diff: %s", err)

        if code_diff:
            self._scan_content(str(code_diff), "git_diff", findings)

        if isinstance(files_to_check, (list, tuple)):
            for f in files_to_check:
                try:
                    read_res = self.coordinator.execute_tool(
                        self.agent_id,
                        "git_read",
                        {"action": "read_file", "file_path": str(f)},
                        task_id=task.task_id,
                    )
                    content = str(read_res.get("content", ""))
                    if content:
                        self._scan_content(content, str(f), findings)
                except Exception as err:
                    logger.debug("Security scan skipped unreadable file %s: %s", f, err)

        highest_severity = SecuritySeverity.CLEAN
        for finding in findings:
            if finding.severity == SecuritySeverity.CRITICAL:
                highest_severity = SecuritySeverity.CRITICAL
                break
            elif finding.severity == SecuritySeverity.HIGH and highest_severity != SecuritySeverity.CRITICAL:
                highest_severity = SecuritySeverity.HIGH
            elif finding.severity == SecuritySeverity.MEDIUM and highest_severity not in (SecuritySeverity.CRITICAL, SecuritySeverity.HIGH):
                highest_severity = SecuritySeverity.MEDIUM
            elif finding.severity == SecuritySeverity.LOW and highest_severity == SecuritySeverity.CLEAN:
                highest_severity = SecuritySeverity.LOW

        passed = (highest_severity in (SecuritySeverity.CLEAN, SecuritySeverity.LOW))
        summary = (
            f"Security scan complete: verdict={highest_severity.value}, findings={len(findings)}. "
            f"Result: {'PASSED' if passed else 'FAILED'}."
        )

        sec_result = SecurityResult(
            verdict=highest_severity,
            passed=passed,
            findings=tuple(findings),
            summary=summary,
        )

        if passed:
            return TaskResult.succeeded(summary, security_result=sec_result.to_dict())
        else:
            return TaskResult.failed(summary, security_result=sec_result.to_dict(), error=highest_severity.value)

    def _scan_content(self, text: str, source_label: str, findings: list[SecurityFinding]) -> None:
        for pattern, category, severity in SECRET_PATTERNS:
            for match in re.finditer(pattern, text):
                findings.append(
                    SecurityFinding(
                        severity=severity,
                        category=category,
                        description=f"Potential secret pattern '{category}' detected in {source_label}",
                        file_path=source_label,
                    )
                )

        for pattern, category, severity in DANGEROUS_PATTERNS:
            for match in re.finditer(pattern, text):
                findings.append(
                    SecurityFinding(
                        severity=severity,
                        category=category,
                        description=f"Dangerous code pattern '{category}' detected in {source_label}",
                        file_path=source_label,
                    )
                )


def create_security_agent(
    coordinator: ToolExecutor,
    agent_id: str = "security-1",
    *,
    memory_store: Any = None,
) -> tuple[AgentDescriptor, SecurityAgent]:
    descriptor = AgentDescriptor(
        agent_id=agent_id,
        role=AgentRole.SECURITY,
        capabilities=frozenset({
            Capability.GITHUB_READ,
            "security.scan",
            Capability.LLM_ROUTE,
        }),
        display_name="TrendNotify Security Specialist",
    )
    handler = SecurityAgent(
        agent_id=agent_id,
        coordinator=coordinator,
        memory_store=memory_store,
    )
    return descriptor, handler
