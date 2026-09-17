"""Phase 18: Controlled Browser Automation, Target Allowlisting, and QA."""

from .driver import (
    BrowserExecutionResult,
    PlaywrightBrowserDriver,
    ViewportConfig,
)
from .qa_engine import (
    BrowserQAEngine,
    BrowserQAReport,
    BrowserTestResult,
    VisualObservation,
)
from .target_allowlist import (
    AuthorizedBrowserTarget,
    BrowserTargetAuthorizer,
)

__all__ = [
    "AuthorizedBrowserTarget",
    "BrowserExecutionResult",
    "BrowserQAEngine",
    "BrowserQAReport",
    "BrowserTargetAuthorizer",
    "BrowserTestResult",
    "PlaywrightBrowserDriver",
    "ViewportConfig",
    "VisualObservation",
]
