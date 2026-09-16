"""Automated QA and Security test suite for CampusPulse Web Product."""

from __future__ import annotations

import os
from pathlib import Path
import re
import unittest


class TestCampusPulse(unittest.TestCase):
    """Validates CampusPulse web application structure, security, and behavior."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_dir = Path(__file__).resolve().parent.parent
        cls.workspace_dir = cls.repo_dir / "workspaces" / "campuspulse"
        cls.html_path = cls.workspace_dir / "index.html"
        cls.css_path = cls.workspace_dir / "styles.css"
        cls.js_path = cls.workspace_dir / "app.js"

    def test_1_files_exist_in_isolated_workspace(self) -> None:
        """Verify all product artifacts reside strictly in isolated workspace."""
        self.assertTrue(self.workspace_dir.exists(), "CampusPulse workspace directory must exist")
        self.assertTrue(self.html_path.exists(), "index.html must exist in workspace")
        self.assertTrue(self.css_path.exists(), "styles.css must exist in workspace")
        self.assertTrue(self.js_path.exists(), "app.js must exist in workspace")

    def test_2_html_semantic_structure_and_states(self) -> None:
        """Verify HTML semantics, navigation tabs, search input, and state panels."""
        content = self.html_path.read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE html>", content)
        self.assertIn('id="search-input"', content)
        self.assertIn('id="category-filters"', content)
        self.assertIn('data-tab="events"', content)
        self.assertIn('data-tab="clubs"', content)
        self.assertIn('data-tab="announcements"', content)
        self.assertIn('data-tab="bookmarks"', content)
        self.assertIn('id="loading-indicator"', content)
        self.assertIn('id="empty-state"', content)
        self.assertIn('id="error-state"', content)
        self.assertIn('id="event-modal"', content)

    def test_3_security_csp_and_no_external_resources(self) -> None:
        """Verify strict Content-Security-Policy and no remote unpinned scripts/styles."""
        content = self.html_path.read_text(encoding="utf-8")
        self.assertIn("Content-Security-Policy", content)
        self.assertIn("default-src 'self'", content)
        self.assertNotIn("http://", content)
        self.assertNotIn("https://cdn.", content)
        self.assertNotIn("https://cdnjs.", content)

    def test_4_css_responsive_design(self) -> None:
        """Verify CSS responsiveness, variables, and flex/grid components."""
        content = self.css_path.read_text(encoding="utf-8")
        self.assertIn(":root", content)
        self.assertIn("@media", content)
        self.assertIn("display: grid", content)
        self.assertIn("display: flex", content)
        self.assertIn(".modal-backdrop", content)

    def test_5_javascript_logic_and_state(self) -> None:
        """Verify JavaScript client state management, event/club models, and bookmarking."""
        content = self.js_path.read_text(encoding="utf-8")
        self.assertIn('"use strict"', content)
        self.assertIn("campuspulse_bookmarks", content)
        self.assertIn("toggleBookmark", content)
        self.assertIn("renderEvents", content)
        self.assertIn("renderClubs", content)
        self.assertIn("renderAnnouncements", content)
        self.assertIn("renderBookmarks", content)

    def test_6_no_dangerous_sinks_or_code_execution(self) -> None:
        """Verify no dangerous patterns like eval, document.write, or hardcoded secrets."""
        for p in (self.html_path, self.js_path):
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("eval(", text)
            self.assertNotIn("document.write(", text)
            self.assertNotIn("sk-", text)
            self.assertNotIn("AKIA", text)


if __name__ == "__main__":
    unittest.main()
