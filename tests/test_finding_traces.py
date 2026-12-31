"""Unit tests for findings/crashes export as traces."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app_qa_agent.finding_traces import (
    export_findings_traces,
    finding_to_trace,
    map_severity,
    report_to_traces,
)
from app_qa_agent.models import DeviceInfo, Finding, Severity
from app_qa_agent.models import TestRunReport as RunReport  # alias avoids pytest collection
from app_qa_agent.traces import read_traces, validate_trace

TIMESTAMP = "2026-12-31T04:00:00Z"


def make_report(**overrides: object) -> RunReport:
    kwargs: dict[str, object] = {
        "run_id": "run-123",
        "goal": "Verify checkout flow",
        "status": "completed",
        "device": DeviceInfo(
            platform="android",
            device_id="emu-5554",
            os_version="14",
            model="Pixel 8",
            app_id="com.example.shop",
            driver_name="MockAppDriver",
        ),
        "started_at": "2026-12-31T03:59:00+00:00",
        "finished_at": "2026-12-31T04:00:00+00:00",
        "duration_seconds": 60.0,
        "total_steps": 4,
        "provider_name": "mock",
        "findings": [
            Finding(
                title="Crash in CheckoutActivity",
                category="crash",
                severity=Severity.CRITICAL,
                description="NullPointerException on empty cart.",
                screen_name="checkout",
                step_number=3,
                log_excerpt="FATAL EXCEPTION: main",
            ),
            Finding(
                title="Missing accessibility label",
                category="accessibility",
                severity=Severity.MEDIUM,
                description="Icon button has no content description.",
                screen_name="home",
                step_number=1,
            ),
        ],
        "crash_logs": ["FATAL EXCEPTION: main"],
        "summary": "1 critical defect found.",
    }
    kwargs.update(overrides)
    return RunReport(**kwargs)  # type: ignore[arg-type]


class TestFindingTraces(unittest.TestCase):
    def test_severity_mapping_is_order_preserving(self) -> None:
        self.assertEqual(
            [map_severity(level) for level in Severity],
            ["critical", "error", "warning", "info", "debug"],
        )

    def test_finding_to_trace_contract_and_payload(self) -> None:
        finding = make_report().findings[0]
        trace = finding_to_trace(finding, platform="android", run_id="run-123", timestamp=TIMESTAMP)
        self.assertEqual(validate_trace(trace), trace)
        self.assertEqual(trace["repo"], "ai-qa-app-tester")
        self.assertEqual(trace["pillar"], "verify")
        self.assertEqual(trace["event"], "finding.reported")
        self.assertEqual(trace["severity"], "critical")
        payload = trace["payload"]
        self.assertEqual(payload["category"], "crash")
        self.assertEqual(payload["message"], "Crash in CheckoutActivity")
        self.assertEqual(payload["platform"], "android")
        self.assertEqual(payload["run_id"], "run-123")

    def test_report_to_traces_dedupes_represented_crash_log(self) -> None:
        traces = report_to_traces(make_report())
        # 2 findings; the crash log is already the crash finding's excerpt.
        self.assertEqual(len(traces), 2)
        self.assertEqual([t["severity"] for t in traces], ["critical", "warning"])
        # finished_at (+00:00) is normalized to the contract's Z form.
        self.assertTrue(all(t["timestamp"] == TIMESTAMP for t in traces))
        self.assertTrue(all(t["event"] == "finding.reported" for t in traces))

    def test_unrepresented_crash_log_becomes_critical_trace(self) -> None:
        report = make_report(
            findings=[],
            crash_logs=[
                "EXC_BAD_ACCESS in ProfileViewController",
                "EXC_BAD_ACCESS in ProfileViewController",
            ],
        )
        traces = report_to_traces(report)
        self.assertEqual(len(traces), 1)  # duplicate log lines collapse too
        trace = traces[0]
        self.assertEqual(trace["severity"], "critical")
        self.assertEqual(trace["payload"]["category"], "crash")
        self.assertEqual(trace["payload"]["message"], "EXC_BAD_ACCESS in ProfileViewController")
        self.assertEqual(trace["payload"]["platform"], "android")
        self.assertEqual(trace["payload"]["run_id"], "run-123")

    def test_export_writes_jsonl_and_appends(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traces.jsonl"
            self.assertEqual(export_findings_traces(make_report(), path), 2)
            self.assertEqual(export_findings_traces(make_report(run_id="run-456"), path), 2)

            traces = read_traces(path)
            self.assertEqual(len(traces), 4)
            self.assertEqual(
                [t["payload"]["run_id"] for t in traces],
                ["run-123", "run-123", "run-456", "run-456"],
            )

    def test_export_empty_report_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traces.jsonl"
            report = make_report(findings=[], crash_logs=[])
            self.assertEqual(export_findings_traces(report, path), 0)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
