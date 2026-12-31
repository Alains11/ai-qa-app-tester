"""Unit tests for the owner-only in-board dashboard chat."""

from __future__ import annotations

import inspect
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from app_qa_agent import dashboard
from app_qa_agent.chat import answer_question, build_snapshot, is_loopback_address
from app_qa_agent.cli import build_parser
from app_qa_agent.dashboard import (
    aggregate_dashboard_data,
    build_demo_reports,
    create_dashboard_server,
    serve_dashboard,
)


def _demo_snapshot() -> tuple[dict, dict]:
    payload = aggregate_dashboard_data(build_demo_reports(), source="demo")
    return payload, build_snapshot(payload)


class TestBuildSnapshot(unittest.TestCase):
    def test_snapshot_summarizes_runs_crashes_latency_a11y_platforms(self) -> None:
        payload, snapshot = _demo_snapshot()
        totals = payload["totals"]

        self.assertEqual(snapshot["source"], "demo")
        self.assertEqual(snapshot["runs"]["total"], totals["total_runs"])
        self.assertEqual(snapshot["runs"]["completed"], totals["completed_runs"])
        self.assertEqual(snapshot["runs"]["blocked"], totals["blocked_runs"])
        self.assertEqual(snapshot["runs"]["findings"], totals["total_findings"])
        self.assertEqual(snapshot["crashes_anrs"]["crashes"], totals["total_crashes"])
        self.assertEqual(snapshot["crashes_anrs"]["anrs"], totals["total_anrs"])
        self.assertEqual(
            snapshot["crashes_anrs"]["total"],
            totals["total_crashes"] + totals["total_anrs"],
        )
        self.assertEqual(snapshot["latency"]["avg_ms"], totals["avg_latency_ms"])
        self.assertEqual(snapshot["latency"]["max_ms"], totals["max_latency_ms"])
        self.assertEqual(snapshot["latency"]["threshold_ms"], 2000.0)
        self.assertGreaterEqual(snapshot["latency"]["slow_steps"], 1)
        self.assertEqual(snapshot["latency"]["slowest"]["latency_ms"], totals["max_latency_ms"])
        self.assertEqual(snapshot["accessibility"]["total"], totals["accessibility_total"])
        self.assertEqual(snapshot["accessibility"]["missing_labels"], totals["missing_labels"])
        self.assertEqual(snapshot["accessibility"]["tiny_tap_targets"], totals["tiny_tap_targets"])
        self.assertEqual(set(snapshot["platforms"]), {"android", "ios", "mock"})
        self.assertEqual(
            sum(p["runs"] for p in snapshot["platforms"].values()), totals["total_runs"]
        )
        json.dumps(snapshot)  # must stay JSON-serializable for /api/chat

    def test_snapshot_of_empty_or_malformed_payload_is_zeroed(self) -> None:
        for payload in ({}, {"totals": "nope", "runs": [42], "latency_series": None}):
            snapshot = build_snapshot(payload)  # type: ignore[arg-type]
            self.assertEqual(snapshot["runs"]["total"], 0)
            self.assertEqual(snapshot["crashes_anrs"]["total"], 0)
            self.assertEqual(snapshot["latency"]["slowest"], None)
            self.assertEqual(snapshot["accessibility"]["total"], 0)
            self.assertEqual(snapshot["platforms"], {})


class TestAnswerQuestion(unittest.TestCase):
    def test_counts_question(self) -> None:
        payload, snapshot = _demo_snapshot()
        answer = answer_question("How many runs are there?", snapshot)
        self.assertIn(f"{payload['totals']['total_runs']} runs total", answer)
        self.assertIn(f"{payload['totals']['completed_runs']} completed", answer)

    def test_crashes_and_anrs_question(self) -> None:
        payload, snapshot = _demo_snapshot()
        answer = answer_question("Any crashes or ANRs?", snapshot)
        self.assertIn(f"{payload['totals']['total_crashes']} crashes", answer)
        self.assertIn(f"{payload['totals']['total_anrs']} ANR", answer)
        self.assertIn("android:", answer)

        android = answer_question("How many crashes on Android?", snapshot)
        self.assertIn("On android:", android)
        self.assertIn(f"{snapshot['platforms']['android']['crashes']} crash", android)

    def test_latency_question_names_slowest_step(self) -> None:
        payload, snapshot = _demo_snapshot()
        answer = answer_question("What is the slowest transition?", snapshot)
        self.assertIn(f"{payload['totals']['avg_latency_ms']:.1f} ms", answer)
        self.assertIn(snapshot["latency"]["slowest"]["run_id"], answer)
        self.assertIn(f"{payload['totals']['max_latency_ms']:.1f} ms", answer)

    def test_accessibility_question(self) -> None:
        payload, snapshot = _demo_snapshot()
        answer = answer_question("How many accessibility issues / missing labels?", snapshot)
        self.assertIn(f"{payload['totals']['missing_labels']} missing labels", answer)
        self.assertIn(f"{payload['totals']['tiny_tap_targets']} tiny tap targets", answer)

    def test_platform_question(self) -> None:
        _, snapshot = _demo_snapshot()
        answer = answer_question("How is iOS doing?", snapshot)
        self.assertIn("ios:", answer)
        self.assertIn(f"{snapshot['platforms']['ios']['runs']} run", answer)
        self.assertNotIn("android:", answer)

        breakdown = answer_question("Show the platform breakdown", snapshot)
        for name in ("android:", "ios:", "mock:"):
            self.assertIn(name, breakdown)

    def test_help_and_unknown_questions_fall_back_to_help(self) -> None:
        _, snapshot = _demo_snapshot()
        for question in ("", "help", "What can you do?", "Tell me a joke"):
            answer = answer_question(question, snapshot)
            self.assertIn("crashes and ANRs", answer)
            self.assertIn("accessibility", answer)

    def test_answer_accepts_raw_payload(self) -> None:
        payload, _ = _demo_snapshot()
        self.assertIn("crashes", answer_question("Any crashes?", payload))


class TestLoopbackGate(unittest.TestCase):
    def test_is_loopback_address(self) -> None:
        for address in ("127.0.0.1", "127.0.0.2", "::1", "localhost", "::ffff:127.0.0.1"):
            self.assertTrue(is_loopback_address(address), address)
        for address in ("192.168.1.10", "10.0.0.5", "8.8.8.8", "example.com", "", None):
            self.assertFalse(is_loopback_address(address), repr(address))

    def test_dashboard_binds_localhost_by_default(self) -> None:
        for func in (create_dashboard_server, serve_dashboard):
            params = inspect.signature(func).parameters
            self.assertEqual(params["host"].default, "127.0.0.1")
            self.assertEqual(params["port"].default, 8082)
        args = build_parser().parse_args(["dashboard"])
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 8082)


class TestChatHttpEndpoint(unittest.TestCase):
    def test_post_chat_panel_and_loopback_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = create_dashboard_server(Path(tmp), host="127.0.0.1", port=0, demo=True)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"

            def post(path: str, body: object) -> tuple[int, dict]:
                request = urllib.request.Request(
                    f"{base}{path}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, json.loads(response.read())
                except urllib.error.HTTPError as error:
                    return error.code, json.loads(error.read())

            try:
                html = urllib.request.urlopen(f"{base}/", timeout=5).read().decode("utf-8")
                self.assertIn('id="qa-chat"', html)
                self.assertIn("position:fixed", html)
                self.assertIn("right:16px", html)
                self.assertIn("bottom:16px", html)
                self.assertIn("fetch('/api/chat'", html)

                status, body = post("/api/chat", {"question": "How many crashes?"})
                self.assertEqual(status, 200)
                self.assertEqual(set(body), {"answer", "snapshot"})
                self.assertIn("crashes", body["answer"])
                self.assertGreaterEqual(body["snapshot"]["runs"]["total"], 1)
                self.assertIn("platforms", body["snapshot"])

                self.assertEqual(post("/api/chat", {"question": "  "})[0], 400)
                self.assertEqual(post("/api/chat", {})[0], 400)
                self.assertEqual(post("/api/nope", {"question": "hi"})[0], 404)

                # Simulate a non-loopback client: the gate must 403 before
                # any answer is produced.
                with mock.patch.object(dashboard, "is_loopback_address", return_value=False):
                    status, body = post("/api/chat", {"question": "How many crashes?"})
                self.assertEqual(status, 403)
                self.assertNotIn("answer", body)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
