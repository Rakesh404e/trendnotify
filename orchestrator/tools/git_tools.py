"""Safe Git and test execution tools for autonomous developer, QA, and security agents."""

from __future__ import annotations

import logging
from pathlib import Path
import re
import subprocess
from typing import Any, Mapping

from orchestrator.security.capabilities import Capability
from orchestrator.tools.tool_registry import ToolDefinition, ToolRegistry

logger = logging.getLogger(__name__)

ALLOWED_BRANCH_PREFIXES = ("agent/", "feat/", "fix/", "test/")
FORBIDDEN_BRANCHES = ("main", "master", "HEAD", "origin/main", "origin/master")
SENSITIVE_FILES = (".env", ".omniroute", "secrets.json", "id_rsa", "id_ed25519")


def _is_safe_repo_path(repo_dir: Path, target_path: str | Path) -> bool:
    try:
        resolved_repo = repo_dir.resolve()
        resolved_target = (repo_dir / target_path).resolve()
        return resolved_target.is_relative_to(resolved_repo)
    except Exception:
        return False


def _get_current_branch(repo_dir: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.strip()


class GitReadTool:
    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()

    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        action = str(arguments.get("action", "status"))

        if action == "status":
            res = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            branch = _get_current_branch(self.repo_dir)
            return {
                "action": "status",
                "branch": branch,
                "status": res.stdout,
                "clean": len(res.stdout.strip()) == 0,
            }

        elif action == "current_branch":
            branch = _get_current_branch(self.repo_dir)
            return {"action": "current_branch", "branch": branch}

        elif action == "diff":
            target = str(arguments.get("target", "HEAD"))
            args = ["git", "diff"]
            if target != "HEAD":
                args.append(target)
            res = subprocess.run(
                args,
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            return {"action": "diff", "diff": res.stdout}

        elif action == "log":
            count = min(int(arguments.get("count", 5)), 20)
            res = subprocess.run(
                ["git", "log", f"-n{count}", "--oneline"],
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            return {"action": "log", "log": res.stdout}

        elif action == "read_file":
            file_path = str(arguments.get("file_path", ""))
            if not file_path or not _is_safe_repo_path(self.repo_dir, file_path):
                raise PermissionError("Access denied: file path is outside repository boundaries")

            target = (self.repo_dir / file_path).resolve()
            for sensitive in SENSITIVE_FILES:
                if sensitive in target.name:
                    raise PermissionError(f"Access denied: reading sensitive file {target.name} is forbidden")

            if not target.exists():
                return {"action": "read_file", "found": False, "content": ""}

            content = target.read_text(encoding="utf-8", errors="replace")
            return {"action": "read_file", "found": True, "content": content}

        else:
            raise ValueError(f"Unknown git_read action: {action}")


class GitCreateBranchTool:
    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()

    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        branch_name = str(arguments.get("branch_name", "")).strip()
        if not branch_name:
            raise ValueError("branch_name must not be empty")

        if branch_name in FORBIDDEN_BRANCHES or branch_name.lower().startswith("main"):
            raise PermissionError(f"Branch safety violation: cannot create or switch to protected branch '{branch_name}'")

        if not any(branch_name.startswith(p) for p in ALLOWED_BRANCH_PREFIXES):
            raise PermissionError(
                f"Branch safety violation: branch '{branch_name}' must start with one of {ALLOWED_BRANCH_PREFIXES}"
            )

        res = subprocess.run(
            ["git", "checkout", "-b", branch_name],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            res = subprocess.run(
                ["git", "checkout", branch_name],
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                raise RuntimeError(f"Failed to create or switch to branch '{branch_name}': {res.stderr}")

        return {
            "status": "succeeded",
            "branch": branch_name,
            "message": f"Switched to feature branch {branch_name}",
        }


class GitCommitTool:
    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()

    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        branch = _get_current_branch(self.repo_dir)
        if branch in FORBIDDEN_BRANCHES:
            raise PermissionError(f"Main branch protection: direct commits to '{branch}' are strictly forbidden")

        files = arguments.get("files", [])
        if not files or not isinstance(files, (list, tuple)):
            raise ValueError("'files' list must not be empty")

        message = str(arguments.get("message", "")).strip()
        if not message:
            raise ValueError("commit message must not be empty")

        safe_files: list[str] = []
        for file_path in files:
            p = str(file_path)
            if not _is_safe_repo_path(self.repo_dir, p):
                raise PermissionError(f"Repository boundary violation: file '{p}' is outside repository root")
            for sensitive in SENSITIVE_FILES:
                if sensitive in p:
                    raise PermissionError(f"Security violation: committing credential/sensitive file '{p}' is forbidden")
            safe_files.append(p)

        subprocess.run(["git", "add", "--"] + safe_files, cwd=self.repo_dir, check=True)

        res = subprocess.run(
            ["git", "commit", "-m", message],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            out_lower = (res.stdout + " " + res.stderr).lower()
            if "nothing to commit" not in out_lower and "nothing added to commit" not in out_lower:
                raise RuntimeError(f"git commit failed: {res.stderr or res.stdout}")

        hash_res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        commit_hash = hash_res.stdout.strip()

        return {
            "status": "succeeded",
            "commit_hash": commit_hash,
            "branch": branch,
            "files_committed": safe_files,
            "message": message,
        }


class RunTestsTool:
    def __init__(self, repo_dir: Path | str) -> None:
        self.repo_dir = Path(repo_dir).resolve()

    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        test_target = str(arguments.get("test_target", "")).strip()
        cmd = ["python3", "-m", "unittest"]
        if test_target:
            if not _is_safe_repo_path(self.repo_dir, test_target):
                raise PermissionError("Access denied: test_target is outside repository root")
            cmd.append(test_target)
        else:
            cmd.extend(["discover", "-s", "tests", "-v"])

        res = subprocess.run(
            cmd,
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

        output = res.stderr + "\n" + res.stdout
        passed = (res.returncode == 0)

        ran_match = re.search(r"Ran (\d+) tests?", output)
        tests_run = int(ran_match.group(1)) if ran_match else 0

        fail_match = re.search(r"FAILED \((?:failures=(\d+))?(?:, )?(?:errors=(\d+))?\)", output)
        failures = int(fail_match.group(1)) if (fail_match and fail_match.group(1)) else 0
        errors = int(fail_match.group(2)) if (fail_match and fail_match.group(2)) else 0

        if not passed and failures == 0 and errors == 0:
            errors = 1

        return {
            "passed": passed,
            "returncode": res.returncode,
            "tests_run": tests_run,
            "failures": failures,
            "errors": errors,
            "output": output,
        }


def register_git_tools(registry: ToolRegistry, repo_dir: Path | str) -> None:
    path = Path(repo_dir).resolve()
    registry.register(
        ToolDefinition(
            name="git_read",
            capability=Capability.GITHUB_READ.value,
            description="Inspect git status, diffs, logs, and files safely within repo boundaries",
            handler=GitReadTool(path),
        )
    )
    registry.register(
        ToolDefinition(
            name="git_create_branch",
            capability=Capability.GITHUB_CREATE_BRANCH.value,
            description="Safely create isolated feature branches (agent/*, feat/*, fix/*)",
            handler=GitCreateBranchTool(path),
        )
    )
    registry.register(
        ToolDefinition(
            name="git_commit",
            capability=Capability.GITHUB_COMMIT.value,
            description="Commit staged files to current feature branch with safety checks",
            handler=GitCommitTool(path),
        )
    )
    registry.register(
        ToolDefinition(
            name="run_tests",
            capability=Capability.GITHUB_READ.value,
            description="Execute automated unittest suite or specific test file within repository",
            handler=RunTestsTool(path),
        )
    )
