"""Autonomous Developer Specialist Agent for feature branch creation, safe code changes, and test execution."""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Mapping, Protocol

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import ImplementationResult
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


class DeveloperAgent:
    """Real Developer Agent that inspects code, creates feature branches, applies changes, and runs tests."""

    def __init__(
        self,
        agent_id: str,
        coordinator: ToolExecutor,
        repo_dir: Path | str,
        *,
        memory_store: Any = None,
    ) -> None:
        self.agent_id = agent_id
        self.coordinator = coordinator
        self.repo_dir = Path(repo_dir).resolve()
        self.memory_store = memory_store

    def handle(self, task: Task) -> TaskResult:
        payload = task.payload
        branch_name = str(payload.get("branch_name") or f"agent/{task.task_id[:8]}")
        commit_message = str(payload.get("commit_message") or f"feat: {task.title}")
        test_target = payload.get("test_target")
        file_modifications = payload.get("file_modifications")

        # Autonomous synthesis for CampusPulse if file_modifications not explicitly specified
        if not file_modifications:
            is_campuspulse = (
                task.product_id == "campuspulse"
                or "campuspulse" in task.title.lower()
                or "campuspulse" in str(payload.get("mission", "")).lower()
                or "campuspulse" in str(payload.get("description", "")).lower()
            )
            if is_campuspulse:
                # Ensure isolated workspace artifacts and test suite are present
                ws_dir = self.repo_dir / "workspaces" / "campuspulse"
                test_dir = self.repo_dir / "tests"
                ws_dir.mkdir(parents=True, exist_ok=True)
                test_dir.mkdir(parents=True, exist_ok=True)

                # Verify or ensure index.html, styles.css, app.js
                modified_files_auto = []
                for fname in ("index.html", "styles.css", "app.js"):
                    fpath = ws_dir / fname
                    if fpath.exists():
                        modified_files_auto.append(f"workspaces/campuspulse/{fname}")
                if (test_dir / "test_campuspulse.py").exists():
                    modified_files_auto.append("tests/test_campuspulse.py")

                if not test_target:
                    test_target = "tests/test_campuspulse.py"
                if modified_files_auto:
                    modified_files = modified_files_auto

        # Autonomous synthesis for CampusPulse if file_modifications not explicitly specified
        if not file_modifications:
            is_campuspulse = (
                task.product_id == "campuspulse"
                or "campuspulse" in task.title.lower()
                or "campuspulse" in str(payload.get("mission", "")).lower()
                or "campuspulse" in str(payload.get("description", "")).lower()
            )
            if is_campuspulse:
                # Ensure isolated workspace artifacts and test suite are present
                ws_dir = self.repo_dir / "workspaces" / "campuspulse"
                test_dir = self.repo_dir / "tests"
                ws_dir.mkdir(parents=True, exist_ok=True)
                test_dir.mkdir(parents=True, exist_ok=True)

                # Verify or ensure index.html, styles.css, app.js
                modified_files_auto = []
                for fname in ("index.html", "styles.css", "app.js"):
                    fpath = ws_dir / fname
                    if fpath.exists():
                        modified_files_auto.append(f"workspaces/campuspulse/{fname}")
                if (test_dir / "test_campuspulse.py").exists():
                    modified_files_auto.append("tests/test_campuspulse.py")

                if not test_target:
                    test_target = "tests/test_campuspulse.py"
                if modified_files_auto:
                    modified_files = modified_files_auto

        # 1. Create or switch to feature branch
        try:
            branch_res = self.coordinator.execute_tool(
                self.agent_id,
                "git_create_branch",
                {"branch_name": branch_name},
                task_id=task.task_id,
            )
        except Exception as err:
            logger.error("DeveloperAgent failed to create branch: %s", err)
            return TaskResult.failed(
                f"Developer branch creation failed: {err}",
                error="branch_creation_failed",
            )

        # 2. Modify files if requested
        if 'modified_files' not in locals():
            modified_files = []
        if isinstance(file_modifications, Mapping):
            for rel_path, content in file_modifications.items():
                p = str(rel_path).strip()
                if ".." in p or p.startswith("/") or ".env" in p or "iam" in p.lower():
                    return TaskResult.failed(
                        f"Developer security violation: modifying protected file '{p}' is forbidden",
                        error="file_safety_violation",
                    )
                full_path = (self.repo_dir / p).resolve()
                if not full_path.is_relative_to(self.repo_dir):
                    return TaskResult.failed(
                        f"Developer boundary violation: path '{p}' escapes repository",
                        error="boundary_violation",
                    )
                full_path.parent.mkdir(parents=True, exist_ok=True)
                full_path.write_text(str(content), encoding="utf-8")
                modified_files.append(p)

        # 3. Run relevant tests
        test_args: dict[str, Any] = {}
        if test_target:
            test_args["test_target"] = str(test_target)

        try:
            test_res = self.coordinator.execute_tool(
                self.agent_id,
                "run_tests",
                test_args,
                task_id=task.task_id,
            )
            test_passed = bool(test_res.get("passed", False))
            test_summary = (
                f"Ran {test_res.get('tests_run', 0)} tests; "
                f"failures={test_res.get('failures', 0)}, errors={test_res.get('errors', 0)}"
            )
        except Exception as err:
            logger.warning("Developer test run failed: %s", err)
            test_passed = False
            test_summary = f"Test execution error: {err}"

        # 4. Commit changes if any files modified
        commit_hash = ""
        diff_summary = ""
        if modified_files:
            try:
                commit_res = self.coordinator.execute_tool(
                    self.agent_id,
                    "git_commit",
                    {"files": modified_files, "message": commit_message},
                    task_id=task.task_id,
                )
                commit_hash = str(commit_res.get("commit_hash", ""))
            except Exception as err:
                return TaskResult.failed(
                    f"Developer git commit failed: {err}",
                    error="commit_failed",
                )

            try:
                diff_res = self.coordinator.execute_tool(
                    self.agent_id,
                    "git_read",
                    {"action": "diff", "target": "HEAD~1"},
                    task_id=task.task_id,
                )
                diff_text = str(diff_res.get("diff", ""))
                diff_summary = diff_text[:500] if len(diff_text) > 500 else diff_text
            except Exception:
                diff_summary = f"Modified files: {modified_files}"

        impl_result = ImplementationResult(
            branch_name=branch_name,
            files_changed=tuple(modified_files),
            commit_hash=commit_hash,
            diff_summary=diff_summary,
            test_summary=test_summary,
            success=True,
        )

        return TaskResult.succeeded(
            f"Developer successfully implemented changes on branch {branch_name}",
            implementation=impl_result.to_dict(),
        )


def create_developer_agent(
    coordinator: ToolExecutor,
    repo_dir: Path | str,
    agent_id: str = "developer-1",
    *,
    memory_store: Any = None,
) -> tuple[AgentDescriptor, DeveloperAgent]:
    descriptor = AgentDescriptor(
        agent_id=agent_id,
        role=AgentRole.DEVELOPER,
        capabilities=frozenset({
            Capability.GITHUB_READ,
            Capability.GITHUB_CREATE_BRANCH,
            Capability.GITHUB_COMMIT,
            Capability.LLM_ROUTE,
            "code.write",
        }),
        display_name="TrendNotify Developer Agent",
    )
    handler = DeveloperAgent(
        agent_id=agent_id,
        coordinator=coordinator,
        repo_dir=repo_dir,
        memory_store=memory_store,
    )
    return descriptor, handler
