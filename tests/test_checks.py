"""Unit tests for deterministic mobile health checks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app_qa_agent.checks import HealthChecker
from app_qa_agent.drivers import MINIMAL_PNG_BYTES
from app_qa_agent.models import Action, ActionType, Bounds, ScreenState, Severity, UIElement


class TestHealthChecker(unittest.TestCase):
    def test_detects_crash_and_anr_logs(self) -> None:
        checker = HealthChecker(platform="android")
        state = ScreenState(
            screen_name="checkout",
            hierarchy_raw="<hierarchy/>",
            logs=[
                "I/ActivityManager: Displayed com.example/.Main",
                "E/AndroidRuntime: FATAL EXCEPTION: main",
                "E/ActivityManager: ANR in com.example (com.example/.Main)",
            ],
        )
        findings, matched = checker.check_crashes_and_anrs(
            state, step_number=2, repro_steps=["Step 1"]
        )
        self.assertEqual(len(findings), 2)
        self.assertEqual(len(matched), 2)
        self.assertEqual({f.category for f in findings}, {"crash", "anr"})
        self.assertTrue(all(f.severity == Severity.CRITICAL for f in findings))

        # Re-running the same log lines should not duplicate findings.
        dup_findings, _ = checker.check_crashes_and_anrs(
            state, step_number=3, repro_steps=["Step 2"]
        )
        self.assertEqual(dup_findings, [])

    def test_detects_slow_transition_latency(self) -> None:
        checker = HealthChecker(latency_threshold_ms=1000.0)
        slow = ScreenState(screen_name="feed", hierarchy_raw="<h/>", transition_latency_ms=2500.0)
        findings = checker.check_latency(slow, step_number=1, repro_steps=[])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, Severity.HIGH)

    def test_detects_frozen_screen(self) -> None:
        checker = HealthChecker(frozen_screen_threshold=3)
        state = ScreenState(
            screen_name="stuck", hierarchy_raw="<hierarchy><node id='1'/></hierarchy>"
        )
        action = Action(ActionType.TAP, target_id="btn")
        self.assertEqual(checker.check_frozen_screen(state, 1, action, []), [])
        self.assertEqual(checker.check_frozen_screen(state, 2, action, []), [])
        findings = checker.check_frozen_screen(state, 3, action, [])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].category, "frozen_screen")

    def test_accessibility_missing_label_and_tiny_target(self) -> None:
        checker = HealthChecker(platform="android", min_tap_target_px=48)
        state = ScreenState(
            screen_name="login",
            hierarchy_raw="<h/>",
            elements=[
                UIElement(
                    element_id="icon_1",
                    class_name="android.widget.ImageButton",
                    text="",
                    content_desc="",
                    clickable=True,
                    bounds=Bounds(10, 10, 34, 34),  # 24x24 < 48
                )
            ],
        )
        findings = checker.check_accessibility(state, step_number=1, repro_steps=[])
        issues = {f.metadata["issue"] for f in findings}
        self.assertEqual(issues, {"missing_label", "tiny_tap_target"})

    def test_saves_screenshot_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shot_dir = Path(tmp) / "screenshots"
            checker = HealthChecker(screenshot_dir=shot_dir)
            state = ScreenState(
                screen_name="home screen",
                hierarchy_raw="<h/>",
                screenshot_bytes=MINIMAL_PNG_BYTES,
            )
            rel_path = checker.save_screenshot(state, step_number=4)
            self.assertEqual(rel_path, "screenshots/step_04_home_screen.png")
            self.assertTrue((shot_dir / "step_04_home_screen.png").is_file())


if __name__ == "__main__":
    unittest.main()
