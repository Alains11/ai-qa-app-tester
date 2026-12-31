"""Unit tests for the suite trace contract (app_qa_agent.traces)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from app_qa_agent.traces import (
    TRACE_FIELDS,
    TraceValidationError,
    emit_trace,
    make_trace,
    read_traces,
    validate_trace,
)

TIMESTAMP = "2026-12-31T04:00:00Z"


def valid_trace(**overrides: object) -> dict[str, object]:
    trace: dict[str, object] = {
        "trace_id": "0123456789abcdef0123456789abcdef",
        "repo": "ai-qa-app-tester",
        "pillar": "verify",
        "event": "finding.reported",
        "severity": "info",
        "payload": {},
        "timestamp": TIMESTAMP,
    }
    trace.update(overrides)
    return trace


class TestMakeTrace(unittest.TestCase):
    def test_defaults(self) -> None:
        trace = make_trace("ai-qa-app-tester", "verify", "finding.reported")
        self.assertEqual(set(trace), TRACE_FIELDS)
        self.assertRegex(trace["trace_id"], re.compile(r"^[0-9a-f]{32}$"))
        self.assertEqual(trace["severity"], "info")
        self.assertEqual(trace["payload"], {})
        self.assertRegex(trace["timestamp"], re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"))

    def test_explicit_values_and_payload_copy(self) -> None:
        payload = {"category": "crash"}
        trace = make_trace(
            "ai-qa-app-tester",
            "verify",
            "finding.reported",
            severity="critical",
            payload=payload,
            trace_id="abc123",
            timestamp=TIMESTAMP,
        )
        self.assertEqual(trace["trace_id"], "abc123")
        self.assertEqual(trace["severity"], "critical")
        self.assertEqual(trace["timestamp"], TIMESTAMP)
        payload["category"] = "mutated"
        self.assertEqual(trace["payload"], {"category": "crash"})

    def test_plus_zero_offset_normalized_to_z(self) -> None:
        trace = make_trace(
            "ai-qa-app-tester",
            "verify",
            "finding.reported",
            timestamp="2026-12-31T04:00:00+00:00",
        )
        self.assertEqual(trace["timestamp"], TIMESTAMP)

    def test_all_pillars_and_severities_accepted(self) -> None:
        for pillar in ("operate", "verify", "govern"):
            for severity in ("debug", "info", "warning", "error", "critical"):
                trace = make_trace("some-repo", pillar, "thing.happened", severity=severity)
                self.assertEqual((trace["pillar"], trace["severity"]), (pillar, severity))


class TestValidateTrace(unittest.TestCase):
    def test_valid_trace_round_trips(self) -> None:
        self.assertEqual(validate_trace(valid_trace()), valid_trace())

    def test_rejects_invalid_pillar_and_severity(self) -> None:
        for overrides in ({"pillar": "build"}, {"pillar": ""}, {"severity": "high"}):
            with self.subTest(overrides=overrides), self.assertRaises(TraceValidationError):
                validate_trace(valid_trace(**overrides))

    def test_rejects_non_dict_payload(self) -> None:
        for payload in ("crash", ["crash"], None, 3):
            with self.subTest(payload=payload), self.assertRaises(TraceValidationError):
                validate_trace(valid_trace(payload=payload))

    def test_rejects_empty_repo_and_event(self) -> None:
        for overrides in ({"repo": ""}, {"repo": "  "}, {"event": ""}, {"event": " "}):
            with self.subTest(overrides=overrides), self.assertRaises(TraceValidationError):
                validate_trace(valid_trace(**overrides))

    def test_rejects_missing_extra_and_non_dict(self) -> None:
        missing = valid_trace()
        del missing["payload"]
        with self.assertRaises(TraceValidationError):
            validate_trace(missing)
        with self.assertRaises(TraceValidationError):
            validate_trace(valid_trace(extra="nope"))
        with self.assertRaises(TraceValidationError):
            validate_trace("not a trace")

    def test_rejects_bad_timestamp(self) -> None:
        for timestamp in ("", "2026-12-31", "2026-12-31T04:00:00+05:00", "not-a-time"):
            with self.subTest(timestamp=timestamp), self.assertRaises(TraceValidationError):
                validate_trace(valid_trace(timestamp=timestamp))

    def test_make_trace_rejects_invalid(self) -> None:
        with self.assertRaises(TraceValidationError):
            make_trace("", "verify", "finding.reported")
        with self.assertRaises(TraceValidationError):
            make_trace("ai-qa-app-tester", "verify", "finding.reported", payload="nope")  # type: ignore[arg-type]


class TestEmitAndReadTraces(unittest.TestCase):
    def test_emit_appends_jsonl_and_read_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "traces.jsonl"
            first = make_trace("ai-qa-app-tester", "verify", "finding.reported")
            second = make_trace("other-repo", "operate", "deploy.completed", severity="warning")
            emit_trace(path, first)
            emit_trace(path, second)

            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0]), first)
            self.assertEqual(read_traces(path), [first, second])

    def test_emit_rejects_invalid_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traces.jsonl"
            with self.assertRaises(TraceValidationError):
                emit_trace(path, valid_trace(pillar="nope"))  # type: ignore[arg-type]
            self.assertFalse(path.exists())

    def test_read_skips_blank_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traces.jsonl"
            path.write_text("\n" + json.dumps(valid_trace()) + "\n\n", encoding="utf-8")
            self.assertEqual(read_traces(path), [valid_trace()])

    def test_read_rejects_malformed_line_with_line_number(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "traces.jsonl"
            path.write_text(json.dumps(valid_trace()) + "\nnot json\n", encoding="utf-8")
            with self.assertRaisesRegex(TraceValidationError, r":2:"):
                read_traces(path)

    def test_read_missing_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(FileNotFoundError):
            read_traces(Path(tmp) / "missing.jsonl")


if __name__ == "__main__":
    unittest.main()
