"""Autonomous QA Specialist Agent for test execution, behavioral validation, and failure diagnosis."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Protocol

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.engineering import QAResult, QAVerdict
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


class QAAgent:
    """Real QA Specialist Agent executing automated tests and evaluating code verification."""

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
        test_target = payload.get("test_target")
        if not test_target:
            pid_str = str(task.product_id or "").lower()
            title_str = task.title.lower()
            desc_str = str(payload.get("mission", "")).lower() + " " + str(payload.get("description", "")).lower()
            if "taskboard" in pid_str or "taskboard" in title_str or "taskboard" in desc_str:
                test_target = "tests/test_taskboard.py"
            elif "campuspulse" in pid_str or "campuspulse" in title_str or "campuspulse" in desc_str:
                test_target = "tests/test_campuspulse.py"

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
        except Exception as err:
            logger.error("QA agent failed to execute run_tests tool: %s", err)
            qa_res = QAResult(
                verdict=QAVerdict.BLOCKED,
                tests_run=0,
                failures=0,
                errors=1,
                output=str(err),
                summary=f"QA execution blocked: {err}",
            )
            return TaskResult.failed(
                "QA test execution was blocked",
                qa_result=qa_res.to_dict(),
                error="test_execution_blocked",
            )

        passed = bool(test_res.get("passed", False))
        tests_run = int(test_res.get("tests_run", 0))
        failures = int(test_res.get("failures", 0))
        errors = int(test_res.get("errors", 0))
        output = str(test_res.get("output", ""))

        if passed:
            verdict = QAVerdict.PASS
            summary = f"QA PASSED: All {tests_run} tests succeeded cleanly."
            qa_res = QAResult(
                verdict=verdict,
                tests_run=tests_run,
                failures=0,
                errors=0,
                output=output,
                summary=summary,
            )
            return TaskResult.succeeded(
                summary,
                qa_result=qa_res.to_dict(),
            )
        else:
            verdict = QAVerdict.FAIL
            summary = f"QA FAILED: {failures} failures, {errors} errors out of {tests_run} tests run."
            qa_res = QAResult(
                verdict=verdict,
                tests_run=tests_run,
                failures=failures,
                errors=errors,
                output=output,
                summary=summary,
            )
            return TaskResult.failed(
                summary,
                qa_result=qa_res.to_dict(),
                error=f"qa_failed: {failures} failures",
            )


def create_qa_agent(
    coordinator: ToolExecutor,
    agent_id: str = "qa-1",
    *,
    memory_store: Any = None,
) -> tuple[AgentDescriptor, QAAgent]:
    descriptor = AgentDescriptor(
        agent_id=agent_id,
        role=AgentRole.QA,
        capabilities=frozenset({
            Capability.GITHUB_READ,
            "test.run",
            Capability.LLM_ROUTE,
            Capability.RUNTIME_TEST,
        }),
        display_name="TrendNotify QA Specialist",
    )
    handler = QAAgent(
        agent_id=agent_id,
        coordinator=coordinator,
        memory_store=memory_store,
    )
    return descriptor, handler
