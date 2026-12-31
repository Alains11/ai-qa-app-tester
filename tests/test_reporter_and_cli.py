"""Unit tests for JSON/Markdown reporting and CLI entry point."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app_qa_agent.cli import main
from app_qa_agent.models import DeviceInfo, Finding, Severity, TestRunReport
from app_qa_agent.reporter import ReportWriter


class TestReporterAndCLI(unittest.TestCase):
    def test_report_writer_outputs_json_and_markdown(self) -> None:
        report = TestRunReport(
            run_id="abc123",
            goal="Verify checkout flow",
            status="completed",
            device=DeviceInfo(
                platform="android",
                device_id="emu-5554",
                os_version="14",
                model="Pixel 8",
                app_id="com.example.shop",
                driver_name="MockAppDriver",
            ),
            started_at="2026-12-30T10:00:00+00:00",
            finished_at="2026-12-30T10:00:05+00:00",
            duration_seconds=5.0,
            total_steps=4,
            provider_name="mock",
            findings=[
                Finding(
                    title="Crash in CheckoutActivity",
                    category="crash",
                    severity=Severity.CRITICAL,
                    description="NullPointerException on empty cart.",
                    screen_name="checkout",
                    step_number=3,
                    repro_steps=["Launch app", "Tap Checkout"],
                    log_excerpt="FATAL EXCEPTION: main",
                    screenshot_path="screenshots/step_03_checkout.png",
                )
            ],
            crash_logs=["FATAL EXCEPTION: main"],
            summary="1 critical defect found.",
            triage_notes="Fix NullPointerException first.",
        )

        with tempfile.TemporaryDirectory() as tmp:
            json_path, md_path = ReportWriter().write(report, Path(tmp))
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data["severity_counts"]["critical"], 1)
            self.assertEqual(data["device"]["app_id"], "com.example.shop")

            md = md_path.read_text(encoding="utf-8")
            self.assertIn("Crash in CheckoutActivity", md)
            self.assertIn("FATAL EXCEPTION: main", md)
            self.assertIn("screenshots/step_03_checkout.png", md)

    def test_cli_offline_mock_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exit_code = main(
                [
                    "run",
                    "--platform",
                    "mock",
                    "--app",
                    "com.example.demo",
                    "--goal",
                    "Verify login and explore",
                    "--max-steps",
                    "10",
                    "--provider",
                    "mock",
                    "--output-dir",
                    tmp,
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue((Path(tmp) / "report.json").is_file())
            self.assertTrue((Path(tmp) / "report.md").is_file())
            self.assertTrue((Path(tmp) / "screenshots").is_dir())


if __name__ == "__main__":
    unittest.main()
