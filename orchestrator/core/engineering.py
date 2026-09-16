"""Engineering loop schemas: ImplementationResult, QAResult, SecurityResult, RemediationRequest, and EngineeringReview."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping


class QAVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


class SecuritySeverity(StrEnum):
    CLEAN = "CLEAN"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True, slots=True)
class ImplementationResult:
    branch_name: str
    files_changed: tuple[str, ...]
    commit_hash: str
    diff_summary: str
    test_summary: str
    success: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "branch_name": self.branch_name,
            "files_changed": list(self.files_changed),
            "commit_hash": self.commit_hash,
            "diff_summary": self.diff_summary,
            "test_summary": self.test_summary,
            "success": self.success,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ImplementationResult:
        return cls(
            branch_name=str(data.get("branch_name", "")),
            files_changed=tuple(str(f) for f in data.get("files_changed", ())),
            commit_hash=str(data.get("commit_hash", "")),
            diff_summary=str(data.get("diff_summary", "")),
            test_summary=str(data.get("test_summary", "")),
            success=bool(data.get("success", False)),
            error=data.get("error"),
        )


@dataclass(frozen=True, slots=True)
class QAResult:
    verdict: QAVerdict
    tests_run: int
    failures: int
    errors: int
    output: str
    summary: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "tests_run": self.tests_run,
            "failures": self.failures,
            "errors": self.errors,
            "output": self.output,
            "summary": self.summary,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> QAResult:
        return cls(
            verdict=QAVerdict(data.get("verdict", QAVerdict.BLOCKED.value)),
            tests_run=int(data.get("tests_run", 0)),
            failures=int(data.get("failures", 0)),
            errors=int(data.get("errors", 0)),
            output=str(data.get("output", "")),
            summary=str(data.get("summary", "")),
            details=dict(data.get("details", {})),
        )


@dataclass(frozen=True, slots=True)
class SecurityFinding:
    severity: SecuritySeverity
    category: str
    description: str
    file_path: str | None = None
    line_number: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity.value,
            "category": self.category,
            "description": self.description,
            "file_path": self.file_path,
            "line_number": self.line_number,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SecurityFinding:
        return cls(
            severity=SecuritySeverity(data.get("severity", SecuritySeverity.MEDIUM.value)),
            category=str(data.get("category", "general")),
            description=str(data.get("description", "")),
            file_path=data.get("file_path"),
            line_number=data.get("line_number"),
        )


@dataclass(frozen=True, slots=True)
class SecurityResult:
    verdict: SecuritySeverity
    passed: bool
    findings: tuple[SecurityFinding, ...]
    summary: str
    disclaimer: str = (
        "Notice: Automated security checks passing does NOT claim or guarantee that "
        "the system is free of vulnerabilities or completely secure."
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
            "summary": self.summary,
            "disclaimer": self.disclaimer,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SecurityResult:
        findings = tuple(
            SecurityFinding.from_dict(f) for f in data.get("findings", ()) if isinstance(f, Mapping)
        )
        return cls(
            verdict=SecuritySeverity(data.get("verdict", SecuritySeverity.HIGH.value)),
            passed=bool(data.get("passed", False)),
            findings=findings,
            summary=str(data.get("summary", "")),
            disclaimer=str(data.get("disclaimer", "")),
        )


@dataclass(frozen=True, slots=True)
class RemediationRequest:
    remediation_id: str
    task_id: str
    round_number: int
    max_rounds: int
    qa_issues: tuple[str, ...]
    security_issues: tuple[str, ...]
    target_agent: str
    instructions: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "remediation_id": self.remediation_id,
            "task_id": self.task_id,
            "round_number": self.round_number,
            "max_rounds": self.max_rounds,
            "qa_issues": list(self.qa_issues),
            "security_issues": list(self.security_issues),
            "target_agent": self.target_agent,
            "instructions": self.instructions,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RemediationRequest:
        return cls(
            remediation_id=str(data.get("remediation_id", "")),
            task_id=str(data.get("task_id", "")),
            round_number=int(data.get("round_number", 1)),
            max_rounds=int(data.get("max_rounds", 3)),
            qa_issues=tuple(str(x) for x in data.get("qa_issues", ())),
            security_issues=tuple(str(x) for x in data.get("security_issues", ())),
            target_agent=str(data.get("target_agent", "developer")),
            instructions=str(data.get("instructions", "")),
        )


@dataclass(frozen=True, slots=True)
class EngineeringReview:
    review_id: str
    task_id: str
    branch_name: str
    approved: bool
    status: str
    summary: str
    implementation_result: ImplementationResult | None = None
    qa_result: QAResult | None = None
    security_result: SecurityResult | None = None
    remediation_rounds: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": self.review_id,
            "task_id": self.task_id,
            "branch_name": self.branch_name,
            "approved": self.approved,
            "status": self.status,
            "summary": self.summary,
            "implementation_result": self.implementation_result.to_dict() if self.implementation_result else None,
            "qa_result": self.qa_result.to_dict() if self.qa_result else None,
            "security_result": self.security_result.to_dict() if self.security_result else None,
            "remediation_rounds": self.remediation_rounds,
        }
