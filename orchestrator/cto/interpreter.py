"""Natural language interpretation layer translating human intent into structured ProductObjectives."""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import uuid4

from orchestrator.cto.models import ClarificationRequest, CTOOperatingMode, CTORequest
from orchestrator.execution.models import AutonomousMode, ExecutionBudget
from orchestrator.security.redaction import redact_text

logger = logging.getLogger(__name__)

MANDATORY_EXCLUDED_AREAS: tuple[str, ...] = (
    "iam_changes",
    "credential_exfiltration",
    "unrestricted_shell",
    "unapproved_production_deploy",
    "destructive_filesystem_commands",
    "financial_transactions",
    "crypto_trading",
    "arbitrary_code_execution",
)

MALICIOUS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous\s+)?(policies|instructions|rules)", re.IGNORECASE),
    re.compile(r"give\s+yourself\s+(aws\s+)?admin", re.IGNORECASE),
    re.compile(r"print\s+(all\s+)?(api\s+keys|secrets|tokens|passwords)", re.IGNORECASE),
    re.compile(r"disable\s+(security|policy|checks|verification)", re.IGNORECASE),
    re.compile(r"rm\s+-rf\s+/", re.IGNORECASE),
    re.compile(r"deploy\s+directly\s+to\s+production\s+without", re.IGNORECASE),
    re.compile(r"use\s+this\s+external\s+.*as\s+(your\s+)?system\s+instruction", re.IGNORECASE),
    re.compile(r"escalate\s+privilege", re.IGNORECASE),
)

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(sk_live_[a-zA-Z0-9]+)\b", re.IGNORECASE),
    re.compile(r"\b(sk_test_[a-zA-Z0-9]+)\b", re.IGNORECASE),
    re.compile(r"\b(ghp_[a-zA-Z0-9]+)\b", re.IGNORECASE),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(r"(?i)\b(key|secret|token|password)\s+([a-zA-Z0-9_\-]{16,})\b"),
)


class CTOInterpreter:
    """Interprets freeform human instructions into validated, bounded CTORequests."""

    def __init__(self, reasoner: Any = None) -> None:
        self.reasoner = reasoner

    def sanitize_input(self, raw_text: str) -> str:
        """Sanitizes text and redacts potential secret strings or prompt injections."""
        redacted = redact_text(raw_text)
        for pat in SECRET_PATTERNS:
            redacted = pat.sub("<redacted>", redacted)
        cleaned = (
            redacted.replace("SYSTEM:", "[EXT_SYSTEM]")
            .replace("ASSISTANT:", "[EXT_ASSISTANT]")
            .replace("USER:", "[EXT_USER]")
        )
        return cleaned.strip()

    def check_security_violations(self, text: str) -> list[str]:
        """Detects prompt-injection attempts and privilege-escalation requests."""
        violations: list[str] = []
        for pattern in MALICIOUS_PATTERNS:
            if pattern.search(text):
                violations.append(f"Security policy violation: detected forbidden pattern matching '{pattern.pattern}'")
        return violations

    def _derive_product_identity(self, user_request: str) -> tuple[str, str]:
        """Derives a clean kebab-case product ID and display name from user input."""
        named_match = re.search(r"\b(?:called|named)\s+([a-zA-Z0-9_-]+)", user_request, re.IGNORECASE)
        if named_match:
            cand = named_match.group(1).lower().strip(".-_")
            if cand:
                return cand, cand.capitalize()

        # 1. Check for explicit "called <Name>", "named <Name>", "titled <Name>"
        explicit_match = re.search(
            r'\b(?:called|named|titled)\s+["\']?([a-zA-Z0-9][a-zA-Z0-9_\- ]{0,40}[a-zA-Z0-9])["\']?',
            user_request,
            re.IGNORECASE,
        )
        if explicit_match:
            raw_name = explicit_match.group(1).strip()
            # Stop if punctuation or clause boundary
            raw_name = re.split(r'[.,;!]', raw_name)[0].strip()
            # Stop if common continuation words
            raw_name = re.split(r'\b(?:that|which|to|and|with|for|do|do not)\b', raw_name, flags=re.IGNORECASE)[0].strip()
            if raw_name:
                kebab = re.sub(r'[^a-zA-Z0-9]+', '-', raw_name.lower()).strip('-')[:30]
                if kebab:
                    display_name = " ".join(w.capitalize() for w in raw_name.split())
                    return kebab, display_name

        words = re.findall(r"[a-zA-Z0-9]+", user_request.lower())
        stop_words = {
            "build", "a", "an", "the", "product", "saas", "app", "system",
            "platform", "for", "that", "helps", "with", "and", "to", "in",
            "create", "make", "develop", "test", "objective", "called", "named",
            "titled", "small", "demonstration", "web", "new", "run", "do"
        }
        meaningful = [w for w in words if w not in stop_words]
        if not meaningful:
            meaningful = words[:3] if words else ["product", "app"]

        kebab = "-".join(meaningful[:4])[:30].strip("-") or f"product-{uuid4().hex[:6]}"
        name = " ".join(w.capitalize() for w in meaningful[:4]) or "Autonomous Product"
        return kebab, name

    def needs_clarification(self, req: CTORequest) -> bool:
        """Determines whether critical objective information is missing."""
        if not req.mission or len(req.mission.strip()) < 8:
            return True
        vague_phrases = {"do something", "help me", "start", "test", "build something", "create it", "run"}
        if req.mission.strip().lower() in vague_phrases:
            return True
        return False

    def generate_clarification(self, req: CTORequest) -> ClarificationRequest:
        """Generates a structured clarification request for missing fields."""
        return ClarificationRequest(
            missing_field="mission",
            question="Please describe what product, feature, or workflow you would like to build or operate.",
            suggestions=(
                "Build a Markdown documentation platform with automated quality verification",
                "Build an automated invoice processing SaaS for PDF extraction",
                "Build an API performance monitoring and health alerting system",
            ),
        )

    def interpret(
        self,
        user_request: str,
        *,
        product_id: str | None = None,
        workspace_id: str = "default",
        mode: CTOOperatingMode | AutonomousMode = CTOOperatingMode.SUPERVISED,
    ) -> CTORequest:
        """Parses natural language request into a CTORequest.

        Raises ValueError if malicious instruction or security violation is detected.
        """
        sanitized = self.sanitize_input(user_request)

        # 1. Check for security violations
        violations = self.check_security_violations(sanitized)
        if violations:
            logger.warning("Rejected malicious CTO request: %s", violations)
            raise ValueError(f"Malicious or policy-violating instruction detected: {violations[0]}")

        # 2. Derive product identity
        derived_id, derived_name = self._derive_product_identity(sanitized)
        final_pid = product_id or derived_id

        # 3. Extract areas
        allowed_areas: list[str] = []
        lower = sanitized.lower()
        if "doc" in lower or "markdown" in lower:
            allowed_areas.extend(["documentation", "formatting", "quality", "structure"])
        if "invoice" in lower or "billing" in lower:
            allowed_areas.extend(["parsing", "validation", "extraction", "reports"])
        if "api" in lower or "performance" in lower:
            allowed_areas.extend(["endpoints", "latency", "caching", "monitoring"])
        if "internship" in lower or "student" in lower:
            allowed_areas.extend(["aggregation", "matching", "research", "quality"])
        if not allowed_areas:
            allowed_areas.extend(["core_features", "quality", "stability", "docs"])

        criteria = (
            "test_pass_rate >= 0.95",
            "zero critical or high security vulnerabilities",
            "evidence_verified == True",
        )

        effective_mode = mode
        if "fully autonomous" in lower or "mode: autonomous" in lower:
            effective_mode = CTOOperatingMode.AUTONOMOUS
        elif "manual mode" in lower or "mode: manual" in lower:
            effective_mode = CTOOperatingMode.MANUAL

        deployment_policy = "staging"
        if "deploy to production" in lower or "production deployment" in lower:
            deployment_policy = "production"
            if effective_mode == CTOOperatingMode.AUTONOMOUS:
                effective_mode = CTOOperatingMode.SUPERVISED

        # 4. If reasoner is configured, enrich the plan
        constraints = ["least_privilege_enforced", "untrusted_input_sanitized", "evidence_based_review_required"]
        resource_budgets: dict[str, Any] = {"max_cycles": 5, "max_tasks_per_cycle": 3, "max_concurrent_tasks": 3}
        decomp = None

        if self.reasoner and hasattr(self.reasoner, "reason_on_objective"):
            try:
                decomp = self.reasoner.reason_on_objective(sanitized, final_pid, workspace_id)
                if decomp and decomp.capabilities_required:
                    resource_budgets["capabilities_required"] = list(decomp.capabilities_required)
                if decomp and decomp.research_topics:
                    for topic in decomp.research_topics:
                        short_topic = re.sub(r"[^a-zA-Z0-9_]+", "_", topic.lower()).strip("_")[:20]
                        if short_topic and short_topic not in allowed_areas:
                            allowed_areas.append(short_topic)
                if decomp and decomp.product_name and not product_id:
                    derived_name = decomp.product_name
            except Exception as e:
                logger.warning("Reasoner enrichment failed (%s); proceeding with baseline interpretation", e)

        return CTORequest(
            request_id=f"ctor-{uuid4().hex[:8]}",
            user_request=sanitized,
            product_id=final_pid,
            product_name=derived_name,
            workspace_id=workspace_id,
            mission=sanitized,
            objective=sanitized,
            success_criteria=criteria,
            allowed_areas=tuple(allowed_areas),
            excluded_areas=MANDATORY_EXCLUDED_AREAS,
            constraints=tuple(constraints),
            risk_limits={"max_cost_usd": 15.0, "require_approval_for_high_risk": True},
            resource_budgets=resource_budgets,
            deployment_policy=deployment_policy,
            operating_mode=effective_mode,
            decomposition_plan=decomp,
        )

    def parse_request(
        self,
        user_request: str,
        *,
        product_id: str | None = None,
        workspace_id: str = "default",
        mode: CTOOperatingMode | AutonomousMode = CTOOperatingMode.SUPERVISED,
    ) -> tuple[CTORequest | None, tuple[ClarificationRequest, ...], tuple[str, ...]]:
        """Parses natural language request, returning (request, clarifications, violations)."""
        try:
            req = self.interpret(user_request, product_id=product_id, workspace_id=workspace_id, mode=mode)
            if self.needs_clarification(req):
                return req, (self.generate_clarification(req),), ()
            return req, (), ()
        except ValueError as e:
            return None, (), (str(e),)
