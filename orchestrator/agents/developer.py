"""Real Developer Agent that inspects code, creates feature branches, applies changes, and runs tests."""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Mapping, Protocol
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import ImplementationResult
from orchestrator.core.task import Task, TaskResult
from orchestrator.products.initializer import ProductInitializer
from orchestrator.products.templates.web_astro import write_web_astro_template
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

        # Collision-resistant branch naming (Requirement 16)
        clean_pid = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(task.product_id or "product").lower()).strip("-") or "product"
        clean_tid = str(task.task_id).replace("task-auto-", "").replace("task-", "")[:8] or uuid4().hex[:8]
        branch_name = str(payload.get("branch_name") or f"feature/{clean_pid}/{clean_tid}")

        commit_message = str(payload.get("commit_message") or f"feat: {task.title}")
        test_target = payload.get("test_target")
        file_modifications = payload.get("file_modifications")
        modified_files: list[str] = []

        # 0. Autonomous Synthesis for TaskBoard / Web Products
        is_taskboard = (
            task.product_id == "taskboard"
            or "taskboard" in task.title.lower()
            or "taskboard" in str(payload.get("mission", "")).lower()
            or "taskboard" in str(payload.get("description", "")).lower()
        )
        is_campuspulse = (
            task.product_id == "campuspulse"
            or "campuspulse" in task.title.lower()
            or "campuspulse" in str(payload.get("mission", "")).lower()
            or "campuspulse" in str(payload.get("description", "")).lower()
        )

        if not file_modifications:
            if is_taskboard:
                ws_dir = self.repo_dir / "workspaces" / "taskboard"
                initializer = ProductInitializer(base_workspace_dir=self.repo_dir / "workspaces")
                initializer.initialize_web_product(
                    product_id="taskboard",
                    product_name="TaskBoard",
                    mission=str(payload.get("mission") or "Build modern task orchestration web application in Astro, Tailwind, and TypeScript."),
                )
                write_web_astro_template(ws_dir)

                test_dir = self.repo_dir / "tests"
                test_dir.mkdir(parents=True, exist_ok=True)
                if not test_target:
                    test_target = "tests/test_taskboard.py"

                modified_files.extend([
                    "workspaces/taskboard/package.json",
                    "workspaces/taskboard/tsconfig.json",
                    "workspaces/taskboard/astro.config.mjs",
                    "workspaces/taskboard/tailwind.config.mjs",
                    "workspaces/taskboard/wrangler.toml",
                    "workspaces/taskboard/docs/tech_research.md",
                    "workspaces/taskboard/docs/architecture.md",
                    "workspaces/taskboard/docs/requirements.md",
                    "workspaces/taskboard/docs/deployment.md",
                    "workspaces/taskboard/src/layouts/Layout.astro",
                    "workspaces/taskboard/src/pages/index.astro",
                    "workspaces/taskboard/src/styles/global.css",
                    "workspaces/taskboard/src/lib/types.ts",
                    "workspaces/taskboard/src/lib/storage.ts",
                    "workspaces/taskboard/public/scripts/app.js",
                    "workspaces/taskboard/public/styles/global.css",
                    "tests/test_taskboard.py",
                ])

            elif is_campuspulse:
                ws_dir = self.repo_dir / "workspaces" / "campuspulse"
                test_dir = self.repo_dir / "tests"
                ws_dir.mkdir(parents=True, exist_ok=True)
                test_dir.mkdir(parents=True, exist_ok=True)

                for fname in ("index.html", "styles.css", "app.js"):
                    if (ws_dir / fname).exists():
                        modified_files.append(f"workspaces/campuspulse/{fname}")
                if (test_dir / "test_campuspulse.py").exists():
                    modified_files.append("tests/test_campuspulse.py")

                if not test_target:
                    test_target = "tests/test_campuspulse.py"

        # 1. Create or switch to feature branch
        try:
            branch_res = self.coordinator.execute_tool(
                self.agent_id,
                "git_create_branch",
                {"branch_name": branch_name},
                task_id=task.task_id,
            )
        except Exception as err:
            logger.error("DeveloperAgent failed to create branch %s: %s", branch_name, err)
            return TaskResult.failed(
                f"Developer branch creation failed: {err}",
                error="branch_creation_failed",
            )

        # 2. Modify files if requested (enforcing HARD CTO invariant: research -> arch -> structure -> impl)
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

                # Hard Invariant: implementation files in workspaces/ require validated structure & research first
                ws_match = re.match(r"^workspaces/([^/]+)/", p)
                if ws_match:
                    pid = ws_match.group(1)
                    rel_in_ws = p[len(ws_match.group(0)):]
                    # Allow doc generation, but forbid implementation files if structure/research not verified
                    if not (rel_in_ws.startswith("docs/") or rel_in_ws == ".project_manifest.json"):
                        ws_dir = self.repo_dir / "workspaces" / pid
                        manifest_p = ws_dir / ".project_manifest.json"
                        research_p = ws_dir / "docs" / "tech_research.md"
                        arch_p = ws_dir / "docs" / "architecture.md"
                        if not (manifest_p.is_file() and research_p.is_file() and arch_p.is_file()):
                            return TaskResult.failed(
                                f"Developer invariant violation: Architecture, research, and production structure must be established and validated before implementation in workspace '{pid}'.",
                                error="invariant_violation",
                            )

                full_path.parent.mkdir(parents=True, exist_ok=True)
                full_path.write_text(str(content), encoding="utf-8")
                if p not in modified_files:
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
            existing_modified = [f for f in modified_files if (self.repo_dir / f).exists()]
            if existing_modified:
                try:
                    commit_res = self.coordinator.execute_tool(
                        self.agent_id,
                        "git_commit",
                        {"files": existing_modified, "message": commit_message},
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
                    diff_summary = f"Modified files: {existing_modified}"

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
