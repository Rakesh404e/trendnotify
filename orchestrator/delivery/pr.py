"""Provider-agnostic pull request management and safe PR creation tool."""

from __future__ import annotations

import logging
from typing import Mapping, Protocol

from orchestrator.delivery.models import PRDetails

logger = logging.getLogger(__name__)


class PRProvider(Protocol):
    def create_pull_request(
        self,
        *,
        branch_name: str,
        target_branch: str,
        title: str,
        body: str,
        author_role: str,
    ) -> PRDetails: ...

    def get_pull_request(self, pr_id: str) -> PRDetails | None: ...


class MockPRProvider:
    """Deterministic in-memory PR provider for testing and offline execution."""

    def __init__(self) -> None:
        self._prs: dict[str, PRDetails] = {}

    def create_pull_request(
        self,
        *,
        branch_name: str,
        target_branch: str,
        title: str,
        body: str,
        author_role: str,
    ) -> PRDetails:
        pr_id = f"pr-{len(self._prs) + 1}"
        pr = PRDetails(
            pr_id=pr_id,
            branch_name=branch_name,
            target_branch=target_branch,
            title=title,
            body=body,
            author_role=author_role,
            status="open",
            html_url=f"https://github.com/Rakesh404e/trendnotify/pull/{len(self._prs) + 1}",
        )
        self._prs[pr_id] = pr
        return pr

    def get_pull_request(self, pr_id: str) -> PRDetails | None:
        return self._prs.get(pr_id)


class GitCreatePRTool:
    """Tool for creating pull requests with strict validation against protected branch rules."""

    def __init__(self, provider: PRProvider | None = None) -> None:
        self.provider = provider or MockPRProvider()

    def __call__(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        branch_name = str(arguments.get("branch_name", "")).strip()
        target_branch = str(arguments.get("target_branch", "main")).strip()
        title = str(arguments.get("title", "")).strip()
        body = str(arguments.get("body", "")).strip()
        author_role = str(arguments.get("author_role", "developer")).strip()

        if not branch_name:
            raise ValueError("branch_name is required to create a pull request")
        if branch_name in ("main", "master"):
            raise PermissionError("Cannot create a pull request where the source branch is main/master")
        if not title:
            raise ValueError("title is required for pull request")

        pr = self.provider.create_pull_request(
            branch_name=branch_name,
            target_branch=target_branch,
            title=title,
            body=body,
            author_role=author_role,
        )

        return {
            "success": True,
            "pr_id": pr.pr_id,
            "branch_name": pr.branch_name,
            "target_branch": pr.target_branch,
            "title": pr.title,
            "status": pr.status,
            "html_url": pr.html_url,
        }
