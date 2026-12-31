"""Unit tests for the lightweight local QA dashboard and API endpoints."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app_qa_agent.cli import build_parser
from app_qa_agent.dashboard import (
    aggregate_dashboard_data,
    build_demo_reports,
    create_dashboard_server,
    load_reports,
)
from app_qa_agent.drivers import MINIMAL_PNG_BYTES


class TestDashboard(unittest.TestCase):
    def test_demo_reports_cover_platforms_and_metrics(self) -> None:
        demos = build_demo_reports()
        platforms = {r["device"]["platform"] for r in demos}
        self.assertEqual(platforms, {"android", "ios", "mock"})

        data = aggregate_dashboard_data(demos, source="demo")
        self.assertEqual(data["source"], "demo")
        self.assertEqual(data["totals"]["total_runs"], len(demos))
        self.assertGreaterEqual(data["totals"]["total_crashes"], 2)
        self.assertGreaterEqual(data["totals"]["total_anrs"], 1)
        self.assertGreaterEqual(data["totals"]["missing_labels"], 2)
        self.assertGreaterEqual(data["totals"]["tiny_tap_targets"], 2)
        self.assertEqual(len(data["crash_anr_trend"]), len(demos))
        self.assertTrue(any(s["slow"] for s in data["latency_series"]))
        self.assertIn("android", data["platform_breakdown"])
        self.assertIn("ios", data["platform_breakdown"])
        self.assertIn("mock", data["platform_breakdown"])

    def test_load_reports_discovers_nested_reports_and_skips_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run_01"
            run_dir.mkdir(parents=True)
            valid = build_demo_reports()[0]
            (run_dir / "report.json").write_text(json.dumps(valid), encoding="utf-8")
            (root / "invalid.json").write_text("{not valid json", encoding="utf-8")
            (root / "other.json").write_text(json.dumps({"hello": "world"}), encoding="utf-8")

            loaded, run_dirs = load_reports(root)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["run_id"], valid["run_id"])
            self.assertEqual(run_dirs[valid["run_id"]], run_dir)

    def test_http_endpoints_demo_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = create_dashboard_server(Path(tmp), host="127.0.0.1", port=0, demo=False)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                html = urllib.request.urlopen(f"{base}/", timeout=5).read().decode("utf-8")
                self.assertIn("ai-qa-app-tester", html)
                self.assertIn("Screen Hierarchy", html)

                health = json.loads(urllib.request.urlopen(f"{base}/api/health", timeout=5).read())
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["mode"], "demo")
                self.assertGreaterEqual(health["run_count"], 4)

                summary = json.loads(
                    urllib.request.urlopen(f"{base}/api/summary", timeout=5).read()
                )
                self.assertEqual(summary["source"], "demo")
                self.assertIn("crash_anr_trend", summary)
                self.assertIn("latency_series", summary)
                self.assertIn("accessibility_summary", summary)

                runs_resp = json.loads(urllib.request.urlopen(f"{base}/api/runs", timeout=5).read())
                first_id = runs_resp["runs"][0]["run_id"]
                detail = json.loads(
                    urllib.request.urlopen(f"{base}/api/runs/{first_id}", timeout=5).read()
                )
                self.assertEqual(detail["run_id"], first_id)
                self.assertTrue(detail["steps"][0]["hierarchy_raw"])

                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/runs/does-not-exist", timeout=5)
                self.assertEqual(ctx.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_http_serves_live_reports_and_blocks_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shot_dir = root / "screenshots"
            shot_dir.mkdir(parents=True)
            (shot_dir / "step_01_login.png").write_bytes(MINIMAL_PNG_BYTES)
            report = build_demo_reports()[0]
            (root / "report.json").write_text(json.dumps(report), encoding="utf-8")

            server = create_dashboard_server(root, host="127.0.0.1", port=0, demo=False)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                health = json.loads(urllib.request.urlopen(f"{base}/api/health", timeout=5).read())
                self.assertEqual(health["mode"], "reports")
                self.assertEqual(health["run_count"], 1)

                shot = urllib.request.urlopen(
                    f"{base}/api/screenshots/{report['run_id']}/screenshots/step_01_login.png",
                    timeout=5,
                ).read()
                self.assertEqual(shot, MINIMAL_PNG_BYTES)

                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(
                        f"{base}/api/screenshots/{report['run_id']}/../secret.txt",
                        timeout=5,
                    )
                self.assertEqual(ctx.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_cli_parses_dashboard_subcommand(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            ["dashboard", "--reports-dir", "./reports", "--port", "8082", "--demo"]
        )
        self.assertEqual(args.command, "dashboard")
        self.assertEqual(args.reports_dir, "./reports")
        self.assertEqual(args.port, 8082)
        self.assertTrue(args.demo)


if __name__ == "__main__":
    unittest.main()
