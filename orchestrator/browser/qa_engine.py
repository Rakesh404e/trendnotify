"""Autonomous Browser QA Engine performing functional, visual, responsive, and console/network QA."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from orchestrator.browser.driver import BrowserExecutionResult, PlaywrightBrowserDriver, ViewportConfig
from orchestrator.operator.models import Opportunity, OpportunityType

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BrowserTestResult:
    """Individual browser test interaction outcome and evidence."""

    test_id: str
    product_id: str
    deployment_id: str
    url: str
    action: str
    expected: str
    actual: str
    status: str  # "passed", "failed", "error", "skipped"
    duration_ms: int
    console_errors: tuple[str, ...] = ()
    network_errors: tuple[dict[str, Any], ...] = ()
    screenshot_reference: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "product_id": self.product_id,
            "deployment_id": self.deployment_id,
            "url": self.url,
            "action": self.action,
            "expected": self.expected,
            "actual": self.actual,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "console_errors": list(self.console_errors),
            "network_errors": list(self.network_errors),
            "screenshot_reference": self.screenshot_reference,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class VisualObservation:
    """Visual rendered layout inspection finding with evidence classification."""

    viewport_name: str
    evidence_class: str  # "OBSERVED", "INFERRED", "POSSIBLE"
    description: str
    has_horizontal_overflow: bool = False
    screenshot_path: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "viewport_name": self.viewport_name,
            "evidence_class": self.evidence_class,
            "description": self.description,
            "has_horizontal_overflow": self.has_horizontal_overflow,
            "screenshot_path": self.screenshot_path,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class BrowserQAReport:
    """Comprehensive post-deployment browser QA evaluation."""

    product_id: str
    deployment_id: str
    target_url: str
    status: str  # "verified", "issues_detected", "failed", "unavailable"
    pass_rate: float
    test_count: int
    passed_count: int
    failed_count: int
    results: tuple[BrowserTestResult, ...]
    visual_findings: tuple[VisualObservation, ...]
    console_errors: tuple[str, ...]
    network_errors: tuple[dict[str, Any], ...]
    performance_metrics: Mapping[str, Any]
    opportunities: tuple[Opportunity, ...] = ()
    duration_ms: int = 0
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "deployment_id": self.deployment_id,
            "target_url": self.target_url,
            "status": self.status,
            "pass_rate": self.pass_rate,
            "test_count": self.test_count,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "results": [r.to_dict() for r in self.results],
            "visual_findings": [v.to_dict() for v in self.visual_findings],
            "console_errors": list(self.console_errors),
            "network_errors": list(self.network_errors),
            "performance_metrics": dict(self.performance_metrics),
            "duration_ms": self.duration_ms,
            "timestamp": self.timestamp.isoformat(),
        }


class BrowserQAEngine:
    """Orchestrates comprehensive post-deployment browser QA."""

    def __init__(
        self,
        driver: PlaywrightBrowserDriver | None = None,
        artifact_dir: Path | str = "artifacts/browser_qa",
    ) -> None:
        self.driver = driver or PlaywrightBrowserDriver()
        self.artifact_dir = Path(artifact_dir)

    def run_smoke_suite(
        self,
        target_url: str,
        product_id: str = "default",
        *,
        deployment_id: str = "dep-smoke",
        workspace_id: str = "default",
    ) -> BrowserQAReport:
        """Lightweight smoke suite checking page load, DOM presence, and responsive layout."""
        return self.run_qa_suite(
            product_id=product_id,
            target_url=target_url,
            deployment_id=deployment_id,
            workspace_id=workspace_id,
            test_responsive=True,
        )

    def run_qa_suite(
        self,
        product_id: str,
        target_url: str,
        *,
        deployment_id: str = "dep-default",
        workspace_id: str = "default",
        interactive_steps: list[dict[str, Any]] | None = None,
        test_responsive: bool = True,
    ) -> BrowserQAReport:
        """Executes full autonomous browser QA suite against the target URL."""
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        results: list[BrowserTestResult] = []
        visual_findings: list[VisualObservation] = []
        all_console_errors: list[str] = []
        all_network_errors: list[dict[str, Any]] = []
        opportunities: list[Opportunity] = []
        start_time = datetime.now(UTC)

        # ---------------------------------------------------------
        # TEST 1: Page Load & DOM Smoke Check (Desktop Viewport)
        # ---------------------------------------------------------
        desktop_sc = self.artifact_dir / f"{product_id}_desktop_{deployment_id[:8]}.png"
        desktop_res = self.driver.execute(
            product_id=product_id,
            url=target_url,
            viewport=ViewportConfig.desktop(),
            screenshot_path=desktop_sc,
        )

        if desktop_res.status == "browser_capability_unavailable":
            return BrowserQAReport(
                product_id=product_id,
                deployment_id=deployment_id,
                target_url=target_url,
                status="unavailable",
                pass_rate=0.0,
                test_count=0,
                passed_count=0,
                failed_count=0,
                results=(),
                visual_findings=(),
                console_errors=(),
                network_errors=(),
                performance_metrics={"status": "browser_capability_unavailable", "reason": desktop_res.error},
            )

        if desktop_res.status == "target_blocked":
            results.append(
                BrowserTestResult(
                    test_id=f"test-load-{uuid4().hex[:6]}",
                    product_id=product_id,
                    deployment_id=deployment_id,
                    url=target_url,
                    action="navigate",
                    expected="Target is authorized",
                    actual=f"Blocked: {desktop_res.error}",
                    status="failed",
                    duration_ms=0,
                )
            )
            return BrowserQAReport(
                product_id=product_id,
                deployment_id=deployment_id,
                target_url=target_url,
                status="failed",
                pass_rate=0.0,
                test_count=1,
                passed_count=0,
                failed_count=1,
                results=tuple(results),
                visual_findings=(),
                console_errors=(),
                network_errors=(),
                performance_metrics={"blocked": True},
            )

        load_status = "passed" if desktop_res.http_status == 200 and not desktop_res.error else "failed"
        results.append(
            BrowserTestResult(
                test_id=f"test-load-{uuid4().hex[:6]}",
                product_id=product_id,
                deployment_id=deployment_id,
                url=target_url,
                action="page_load",
                expected="HTTP 200 with non-empty DOM",
                actual=f"HTTP {desktop_res.http_status}, Title: '{desktop_res.title}'",
                status=load_status,
                duration_ms=desktop_res.duration_ms,
                console_errors=desktop_res.console_errors,
                network_errors=desktop_res.network_errors,
                screenshot_reference=str(desktop_sc) if desktop_res.screenshot_saved else None,
            )
        )

        all_console_errors.extend(desktop_res.console_errors)
        all_network_errors.extend(desktop_res.network_errors)

        # Record desktop layout observation
        visual_findings.append(
            VisualObservation(
                viewport_name="desktop",
                evidence_class="OBSERVED",
                description=f"Desktop render (1440x900): Title '{desktop_res.title}', buttons: {desktop_res.dom_summary.get('buttons_count', 0)}, overflow: {desktop_res.has_horizontal_overflow}",
                has_horizontal_overflow=desktop_res.has_horizontal_overflow,
                screenshot_path=str(desktop_sc) if desktop_res.screenshot_saved else None,
            )
        )

        # ---------------------------------------------------------
        # TEST 2: Functional Interactions (Buttons, Modals, Filters)
        # ---------------------------------------------------------
        default_steps = interactive_steps or [
            {"type": "assert_visible", "selector": "button, [role='button']"},
            {"type": "check_text", "text": product_id},
        ]

        interact_sc = self.artifact_dir / f"{product_id}_interact_{deployment_id[:8]}.png"
        interact_res = self.driver.execute(
            product_id=product_id,
            url=target_url,
            viewport=ViewportConfig.desktop(),
            steps=default_steps,
            screenshot_path=interact_sc,
        )

        for step in interact_res.step_results:
            step_status = "passed" if step.get("success") else "failed"
            results.append(
                BrowserTestResult(
                    test_id=f"test-step-{uuid4().hex[:6]}",
                    product_id=product_id,
                    deployment_id=deployment_id,
                    url=target_url,
                    action=f"interaction.{step.get('type')}",
                    expected=f"Successful execution of {step.get('type')} on {step.get('selector')}",
                    actual=step.get("detail", ""),
                    status=step_status,
                    duration_ms=step.get("duration_ms", 0),
                )
            )

        # ---------------------------------------------------------
        # TEST 3: Responsive Viewport Testing (Tablet & Mobile)
        # ---------------------------------------------------------
        if test_responsive:
            # Tablet
            tablet_sc = self.artifact_dir / f"{product_id}_tablet_{deployment_id[:8]}.png"
            tablet_res = self.driver.execute(
                product_id=product_id,
                url=target_url,
                viewport=ViewportConfig.tablet(),
                screenshot_path=tablet_sc,
            )
            visual_findings.append(
                VisualObservation(
                    viewport_name="tablet",
                    evidence_class="OBSERVED",
                    description=f"Tablet render (768x1024): overflow={tablet_res.has_horizontal_overflow}",
                    has_horizontal_overflow=tablet_res.has_horizontal_overflow,
                    screenshot_path=str(tablet_sc) if tablet_res.screenshot_saved else None,
                )
            )
            results.append(
                BrowserTestResult(
                    test_id=f"test-resp-tablet-{uuid4().hex[:6]}",
                    product_id=product_id,
                    deployment_id=deployment_id,
                    url=target_url,
                    action="responsive.tablet",
                    expected="No horizontal layout overflow on 768px tablet viewport",
                    actual=f"Horizontal overflow: {tablet_res.has_horizontal_overflow}",
                    status="failed" if tablet_res.has_horizontal_overflow else "passed",
                    duration_ms=tablet_res.duration_ms,
                    screenshot_reference=str(tablet_sc) if tablet_res.screenshot_saved else None,
                )
            )

            # Mobile
            mobile_sc = self.artifact_dir / f"{product_id}_mobile_{deployment_id[:8]}.png"
            mobile_res = self.driver.execute(
                product_id=product_id,
                url=target_url,
                viewport=ViewportConfig.mobile(),
                screenshot_path=mobile_sc,
            )
            visual_findings.append(
                VisualObservation(
                    viewport_name="mobile",
                    evidence_class="OBSERVED",
                    description=f"Mobile render (390x844): overflow={mobile_res.has_horizontal_overflow}",
                    has_horizontal_overflow=mobile_res.has_horizontal_overflow,
                    screenshot_path=str(mobile_sc) if mobile_res.screenshot_saved else None,
                )
            )
            results.append(
                BrowserTestResult(
                    test_id=f"test-resp-mobile-{uuid4().hex[:6]}",
                    product_id=product_id,
                    deployment_id=deployment_id,
                    url=target_url,
                    action="responsive.mobile",
                    expected="No horizontal layout overflow on 390px mobile viewport",
                    actual=f"Horizontal overflow: {mobile_res.has_horizontal_overflow}",
                    status="failed" if mobile_res.has_horizontal_overflow else "passed",
                    duration_ms=mobile_res.duration_ms,
                    screenshot_reference=str(mobile_sc) if mobile_res.screenshot_saved else None,
                )
            )

            if mobile_res.has_horizontal_overflow:
                opportunities.append(
                    Opportunity.create(
                        product_id=product_id,
                        workspace_id=workspace_id,
                        type=OpportunityType.UX_IMPROVEMENT,
                        title=f"Fix mobile viewport layout overflow in {product_id}",
                        description=f"Automated browser visual inspection observed horizontal overflow on 390px mobile screen (scrollWidth exceeds clientWidth).",
                        evidence=(f"Observed in mobile viewport: scrollWidth={mobile_res.viewport.get('width', 390)}+",),
                        source="browser_qa_visual",
                        confidence=0.95,
                        impact=0.75,
                        urgency=0.70,
                        effort_estimate="low",
                    )
                )

        # ---------------------------------------------------------
        # TEST 4: Console & Network Error Opportunities
        # ---------------------------------------------------------
        if all_console_errors:
            for c_err in all_console_errors[:3]:
                opportunities.append(
                    Opportunity.create(
                        product_id=product_id,
                        workspace_id=workspace_id,
                        type=OpportunityType.BUG,
                        title=f"Resolve browser console error in {product_id}",
                        description=f"Browser console logged an unhandled error: {c_err[:120]}",
                        evidence=(f"Console error: {c_err}",),
                        source="browser_qa_console",
                        confidence=0.90,
                        impact=0.80,
                        urgency=0.75,
                    )
                )

        # Compute summary
        test_count = len(results)
        passed_count = sum(1 for r in results if r.status == "passed")
        failed_count = test_count - passed_count
        pass_rate = (passed_count / test_count) if test_count > 0 else 0.0
        overall_status = "verified" if failed_count == 0 else "issues_detected"

        total_duration = int((datetime.now(UTC) - start_time).total_seconds() * 1000)

        return BrowserQAReport(
            product_id=product_id,
            deployment_id=deployment_id,
            target_url=target_url,
            status=overall_status,
            pass_rate=round(pass_rate, 2),
            test_count=test_count,
            passed_count=passed_count,
            failed_count=failed_count,
            results=tuple(results),
            visual_findings=tuple(visual_findings),
            console_errors=tuple(all_console_errors),
            network_errors=tuple(all_network_errors),
            performance_metrics={
                "initial_page_load_ms": desktop_res.duration_ms,
                "buttons_count": desktop_res.dom_summary.get("buttons_count", 0),
                "inputs_count": desktop_res.dom_summary.get("inputs_count", 0),
            },
            opportunities=tuple(opportunities),
            duration_ms=total_duration,
        )
