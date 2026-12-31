"""Lightweight stdlib web dashboard for ai-qa-app-tester reports."""

from __future__ import annotations

import json
import mimetypes
from collections import Counter
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from app_qa_agent.chat import (
    CHAT_PANEL_HTML,
    answer_question,
    build_snapshot,
    is_loopback_address,
)

DEFAULT_LATENCY_THRESHOLD_MS = 2000.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_demo_reports() -> list[dict[str, Any]]:
    """Return a deterministic sample dataset across Android, iOS, and Mock runs."""
    android_login_xml = (
        '<hierarchy rotation="0">\n'
        '  <node index="0" class="android.widget.EditText" '
        'resource-id="com.example.shop:id/email" text="" '
        'content-desc="Email input" clickable="true" bounds="[80,320][1000,460]" />\n'
        '  <node index="1" class="android.widget.Button" '
        'resource-id="com.example.shop:id/login_btn" text="Sign In" '
        'content-desc="Sign In" clickable="true" bounds="[80,700][1000,820]" />\n'
        '  <node index="2" class="android.widget.ImageButton" '
        'resource-id="com.example.shop:id/help_icon" text="" '
        'content-desc="" clickable="true" bounds="[980,80][1012,112]" />\n'
        "</hierarchy>"
    )
    android_home_xml = (
        '<hierarchy rotation="0">\n'
        '  <node index="0" class="android.widget.TextView" '
        'resource-id="com.example.shop:id/title" text="Featured Deals" '
        'content-desc="Featured Deals" clickable="false" bounds="[60,180][800,260]" />\n'
        '  <node index="1" class="android.widget.Button" '
        'resource-id="com.example.shop:id/cart_btn" text="Cart (2)" '
        'content-desc="Shopping Cart" clickable="true" bounds="[720,80][1020,180]" />\n'
        "</hierarchy>"
    )
    ios_home_json = json.dumps(
        {
            "type": "XCUIElementTypeApplication",
            "name": "ExampleShop",
            "children": [
                {
                    "type": "XCUIElementTypeButton",
                    "name": "nav_profile",
                    "label": "",
                    "enabled": True,
                    "rect": {"x": 340, "y": 54, "width": 32, "height": 32},
                },
                {
                    "type": "XCUIElementTypeButton",
                    "name": "search_tab",
                    "label": "Search",
                    "enabled": True,
                    "rect": {"x": 20, "y": 760, "width": 110, "height": 48},
                },
            ],
        },
        indent=2,
    )
    mock_xml = (
        '<hierarchy rotation="0">\n'
        '  <node index="0" class="android.widget.TextView" '
        'resource-id="com.example.demo:id/empty_msg" text="No results found" '
        'content-desc="Empty state message" clickable="false" bounds="[120,600][960,700]" />\n'
        '  <node index="1" class="android.widget.Button" '
        'resource-id="com.example.demo:id/retry_btn" text="Retry" '
        'content-desc="Retry search" clickable="true" bounds="[300,760][780,880]" />\n'
        "</hierarchy>"
    )

    return [
        {
            "run_id": "demo-and-001",
            "goal": "Verify login, browse catalog, and open checkout summary",
            "status": "completed",
            "device": {
                "platform": "android",
                "device_id": "emulator-5554",
                "os_version": "Android 14",
                "model": "Pixel 8",
                "app_id": "com.example.shop",
                "driver_name": "AndroidDriver(ADB)",
                "orientation": "portrait",
            },
            "started_at": "2026-12-27T14:00:00+00:00",
            "finished_at": "2026-12-27T14:00:42+00:00",
            "duration_seconds": 42.1,
            "total_steps": 4,
            "provider_name": "ollama:llama3.1",
            "severity_counts": {"critical": 2, "high": 1, "medium": 1, "low": 1, "info": 0},
            "summary": "4 steps executed; 1 crash, 1 ANR, 1 slow transition, 2 a11y flags.",
            "triage_notes": "Prioritize CartFragment NPE crash and Catalog ANR on cold scroll.",
            "crash_logs": [
                "E/AndroidRuntime: FATAL EXCEPTION: main - NullPointerException in CartFragment",
                "E/ActivityManager: ANR in com.example.shop (com.example.shop/.CatalogActivity)",
            ],
            "findings": [
                {
                    "title": "Crash signature (fatal_exception) detected on cart",
                    "category": "crash",
                    "severity": "critical",
                    "description": "Device log matched fatal_exception during step 4.",
                    "screen_name": "cart",
                    "step_number": 4,
                    "screenshot_path": "screenshots/step_04_cart.png",
                    "metadata": {"signature": "fatal_exception"},
                },
                {
                    "title": "ANR detected on catalog",
                    "category": "anr",
                    "severity": "critical",
                    "description": "Input dispatching timed out during list scroll.",
                    "screen_name": "catalog",
                    "step_number": 3,
                    "screenshot_path": "screenshots/step_03_catalog.png",
                    "metadata": {"signature": "anr"},
                },
                {
                    "title": "Slow transition to home (2480 ms)",
                    "category": "latency",
                    "severity": "high",
                    "description": "Screen transition exceeded 2000 ms threshold.",
                    "screen_name": "home",
                    "step_number": 2,
                    "screenshot_path": "screenshots/step_02_home.png",
                    "metadata": {"latency_ms": 2480.0, "threshold_ms": 2000.0},
                },
                {
                    "title": "Missing accessibility label on ImageButton (login)",
                    "category": "accessibility",
                    "severity": "medium",
                    "description": "Interactive element help_icon has no text or content_desc.",
                    "screen_name": "login",
                    "step_number": 1,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "metadata": {"issue": "missing_label", "element_id": "help_icon"},
                },
                {
                    "title": "Small tap target (32x32) on login",
                    "category": "accessibility",
                    "severity": "low",
                    "description": "Tap target below 48x48 Android minimum.",
                    "screen_name": "login",
                    "step_number": 1,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "metadata": {"issue": "tiny_tap_target", "width": 32, "height": 32},
                },
            ],
            "steps": [
                {
                    "step_number": 1,
                    "screen_before": "splash",
                    "screen_after": "login",
                    "action": {"action_type": "input", "target_label": "Email input"},
                    "allowed": True,
                    "transition_latency_ms": 340.0,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "hierarchy_raw": android_login_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 2,
                },
                {
                    "step_number": 2,
                    "screen_before": "login",
                    "screen_after": "home",
                    "action": {"action_type": "tap", "target_label": "Sign In"},
                    "allowed": True,
                    "transition_latency_ms": 2480.0,
                    "screenshot_path": "screenshots/step_02_home.png",
                    "hierarchy_raw": android_home_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 1,
                },
                {
                    "step_number": 3,
                    "screen_before": "home",
                    "screen_after": "catalog",
                    "action": {"action_type": "swipe", "direction": "up"},
                    "allowed": True,
                    "transition_latency_ms": 1820.0,
                    "screenshot_path": "screenshots/step_03_catalog.png",
                    "hierarchy_raw": android_home_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 1,
                },
                {
                    "step_number": 4,
                    "screen_before": "catalog",
                    "screen_after": "cart",
                    "action": {"action_type": "tap", "target_label": "Cart (2)"},
                    "allowed": True,
                    "transition_latency_ms": 960.0,
                    "screenshot_path": "screenshots/step_04_cart.png",
                    "hierarchy_raw": android_home_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 1,
                },
            ],
        },
        {
            "run_id": "demo-ios-002",
            "goal": "Validate onboarding, search empty state, and rotation resilience",
            "status": "completed",
            "device": {
                "platform": "ios",
                "device_id": "iPhone-15-Pro-Sim",
                "os_version": "iOS 17.5",
                "model": "iPhone 15 Pro",
                "app_id": "com.example.shop",
                "driver_name": "IOSDriver(Appium/XCUITest)",
                "orientation": "landscape",
            },
            "started_at": "2026-12-28T16:30:00+00:00",
            "finished_at": "2026-12-28T16:30:35+00:00",
            "duration_seconds": 35.4,
            "total_steps": 3,
            "provider_name": "ollama:llama3.1",
            "severity_counts": {"critical": 1, "high": 0, "medium": 1, "low": 1, "info": 1},
            "summary": "3 steps executed; 1 crash signature, 2 a11y flags, 1 guardrail block.",
            "triage_notes": "Investigate EXC_BAD_ACCESS during rotation on profile tab.",
            "crash_logs": ["EXC_BAD_ACCESS (SIGSEGV) in ProfileViewController.layoutSubviews"],
            "findings": [
                {
                    "title": "Crash signature (native_crash) detected on profile",
                    "category": "crash",
                    "severity": "critical",
                    "description": "Native crash matched EXC_BAD_ACCESS after rotation.",
                    "screen_name": "profile",
                    "step_number": 3,
                    "screenshot_path": "screenshots/step_03_profile.png",
                    "metadata": {"signature": "native_crash"},
                },
                {
                    "title": "Missing accessibility label on XCUIElementTypeButton (home)",
                    "category": "accessibility",
                    "severity": "medium",
                    "description": "Button nav_profile has no accessible label.",
                    "screen_name": "home",
                    "step_number": 1,
                    "screenshot_path": "screenshots/step_01_home.png",
                    "metadata": {"issue": "missing_label", "element_id": "nav_profile"},
                },
                {
                    "title": "Small tap target (32x32) on home",
                    "category": "accessibility",
                    "severity": "low",
                    "description": "Tap target below 44x44 iOS minimum.",
                    "screen_name": "home",
                    "step_number": 1,
                    "screenshot_path": "screenshots/step_01_home.png",
                    "metadata": {"issue": "tiny_tap_target", "width": 32, "height": 32},
                },
                {
                    "title": "Safety guardrail blocked action: tap 'Delete Account'",
                    "category": "guardrail_block",
                    "severity": "info",
                    "description": "Blocked account_deletion rule.",
                    "screen_name": "profile",
                    "step_number": 2,
                    "screenshot_path": "screenshots/step_02_search.png",
                    "metadata": {"rule": "destructive_action:account_deletion"},
                },
            ],
            "steps": [
                {
                    "step_number": 1,
                    "screen_before": "onboarding",
                    "screen_after": "home",
                    "action": {"action_type": "tap", "target_label": "Continue"},
                    "allowed": True,
                    "transition_latency_ms": 620.0,
                    "screenshot_path": "screenshots/step_01_home.png",
                    "hierarchy_raw": ios_home_json,
                    "hierarchy_format": "json",
                    "findings_count": 2,
                },
                {
                    "step_number": 2,
                    "screen_before": "home",
                    "screen_after": "search",
                    "action": {"action_type": "tap", "target_label": "Search"},
                    "allowed": True,
                    "transition_latency_ms": 840.0,
                    "screenshot_path": "screenshots/step_02_search.png",
                    "hierarchy_raw": ios_home_json,
                    "hierarchy_format": "json",
                    "findings_count": 0,
                },
                {
                    "step_number": 3,
                    "screen_before": "search",
                    "screen_after": "profile",
                    "action": {"action_type": "rotate"},
                    "allowed": True,
                    "transition_latency_ms": 1150.0,
                    "screenshot_path": "screenshots/step_03_profile.png",
                    "hierarchy_raw": ios_home_json,
                    "hierarchy_format": "json",
                    "findings_count": 1,
                },
            ],
        },
        {
            "run_id": "demo-mock-003",
            "goal": "Offline CI smoke test: login flow and empty state recovery",
            "status": "completed",
            "device": {
                "platform": "mock",
                "device_id": "mock-simulator-01",
                "os_version": "SimOS 1.0",
                "model": "Deterministic Simulator",
                "app_id": "com.example.demo",
                "driver_name": "MockAppDriver",
                "orientation": "portrait",
            },
            "started_at": "2026-12-29T09:15:00+00:00",
            "finished_at": "2026-12-29T09:15:06+00:00",
            "duration_seconds": 6.2,
            "total_steps": 3,
            "provider_name": "mock",
            "severity_counts": {"critical": 0, "high": 1, "medium": 0, "low": 0, "info": 0},
            "summary": "3 steps executed; 0 crashes, 1 slow transition.",
            "triage_notes": "Home screen latency remains above 2000 ms budget in simulator.",
            "crash_logs": [],
            "findings": [
                {
                    "title": "Slow transition to home (2350 ms)",
                    "category": "latency",
                    "severity": "high",
                    "description": "Screen transition exceeded 2000 ms threshold.",
                    "screen_name": "home",
                    "step_number": 2,
                    "screenshot_path": "screenshots/step_02_home.png",
                    "metadata": {"latency_ms": 2350.0, "threshold_ms": 2000.0},
                }
            ],
            "steps": [
                {
                    "step_number": 1,
                    "screen_before": "login",
                    "screen_after": "login",
                    "action": {"action_type": "input", "target_label": "Email"},
                    "allowed": True,
                    "transition_latency_ms": 180.0,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "hierarchy_raw": mock_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 0,
                },
                {
                    "step_number": 2,
                    "screen_before": "login",
                    "screen_after": "home",
                    "action": {"action_type": "tap", "target_label": "Sign In"},
                    "allowed": True,
                    "transition_latency_ms": 2350.0,
                    "screenshot_path": "screenshots/step_02_home.png",
                    "hierarchy_raw": mock_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 1,
                },
                {
                    "step_number": 3,
                    "screen_before": "home",
                    "screen_after": "empty_state",
                    "action": {"action_type": "tap", "target_label": "Search"},
                    "allowed": True,
                    "transition_latency_ms": 140.0,
                    "screenshot_path": "screenshots/step_03_empty_state.png",
                    "hierarchy_raw": mock_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 0,
                },
            ],
        },
        {
            "run_id": "demo-and-004",
            "goal": "Regression check after CartFragment fix on Android",
            "status": "completed",
            "device": {
                "platform": "android",
                "device_id": "emulator-5554",
                "os_version": "Android 15",
                "model": "Pixel 9",
                "app_id": "com.example.shop",
                "driver_name": "AndroidDriver(ADB)",
                "orientation": "portrait",
            },
            "started_at": "2026-12-30T11:45:00+00:00",
            "finished_at": "2026-12-30T11:45:28+00:00",
            "duration_seconds": 28.0,
            "total_steps": 3,
            "provider_name": "ollama:llama3.1",
            "severity_counts": {"critical": 0, "high": 0, "medium": 1, "low": 0, "info": 0},
            "summary": "3 steps executed; 0 crashes, 0 ANRs, 1 missing label flag.",
            "triage_notes": "Crash and ANR regressions resolved. Remaining item is missing label.",
            "crash_logs": [],
            "findings": [
                {
                    "title": "Missing accessibility label on ImageButton (login)",
                    "category": "accessibility",
                    "severity": "medium",
                    "description": "Interactive element help_icon has no text or content_desc.",
                    "screen_name": "login",
                    "step_number": 1,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "metadata": {"issue": "missing_label", "element_id": "help_icon"},
                }
            ],
            "steps": [
                {
                    "step_number": 1,
                    "screen_before": "splash",
                    "screen_after": "login",
                    "action": {"action_type": "input", "target_label": "Email input"},
                    "allowed": True,
                    "transition_latency_ms": 290.0,
                    "screenshot_path": "screenshots/step_01_login.png",
                    "hierarchy_raw": android_login_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 1,
                },
                {
                    "step_number": 2,
                    "screen_before": "login",
                    "screen_after": "home",
                    "action": {"action_type": "tap", "target_label": "Sign In"},
                    "allowed": True,
                    "transition_latency_ms": 890.0,
                    "screenshot_path": "screenshots/step_02_home.png",
                    "hierarchy_raw": android_home_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 0,
                },
                {
                    "step_number": 3,
                    "screen_before": "home",
                    "screen_after": "cart",
                    "action": {"action_type": "tap", "target_label": "Cart (2)"},
                    "allowed": True,
                    "transition_latency_ms": 470.0,
                    "screenshot_path": "screenshots/step_03_cart.png",
                    "hierarchy_raw": android_home_xml,
                    "hierarchy_format": "xml",
                    "findings_count": 0,
                },
            ],
        },
    ]


def load_reports(reports_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Load report.json files under reports_dir and map run_id -> base directory."""
    reports: list[dict[str, Any]] = []
    run_dirs: dict[str, Path] = {}
    if not reports_dir.exists():
        return reports, run_dirs

    candidates = sorted(reports_dir.rglob("*.json"))
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if "run_id" not in data or "device" not in data or not isinstance(data["device"], dict):
            continue
        run_id = str(data["run_id"])
        reports.append(data)
        run_dirs[run_id] = path.parent
    return reports, run_dirs


def _platform_name(report: dict[str, Any]) -> str:
    return str(report.get("device", {}).get("platform", "unknown")).lower() or "unknown"


def _step_latencies(report: dict[str, Any]) -> list[float]:
    values: list[float] = []
    for step in report.get("steps", []):
        if isinstance(step, dict):
            try:
                values.append(float(step.get("transition_latency_ms", 0.0)))
            except (TypeError, ValueError):
                continue
    return values


def aggregate_dashboard_data(
    reports: list[dict[str, Any]],
    source: str = "reports",
) -> dict[str, Any]:
    """Compute cross-run KPIs, trends, latency series, and accessibility summaries."""
    sorted_chron = sorted(reports, key=lambda r: str(r.get("started_at", "")))
    sorted_newest = list(reversed(sorted_chron))

    platform_stats: dict[str, dict[str, Any]] = {
        "android": {"runs": 0, "crashes": 0, "anrs": 0, "accessibility": 0, "latencies": []},
        "ios": {"runs": 0, "crashes": 0, "anrs": 0, "accessibility": 0, "latencies": []},
        "mock": {"runs": 0, "crashes": 0, "anrs": 0, "accessibility": 0, "latencies": []},
    }
    crash_anr_trend: list[dict[str, Any]] = []
    latency_series: list[dict[str, Any]] = []
    a11y_items: list[dict[str, Any]] = []
    a11y_counts: Counter[str] = Counter()
    all_latencies: list[float] = []
    completed_runs = 0
    blocked_runs = 0
    total_findings = 0
    total_crashes = 0
    total_anrs = 0

    for report in sorted_chron:
        run_id = str(report.get("run_id", "unknown"))
        platform = _platform_name(report)
        if platform not in platform_stats:
            platform_stats[platform] = {
                "runs": 0,
                "crashes": 0,
                "anrs": 0,
                "accessibility": 0,
                "latencies": [],
            }
        status = str(report.get("status", "unknown"))
        if status in {"completed", "limit_reached"}:
            completed_runs += 1
        elif status == "blocked":
            blocked_runs += 1

        findings = [f for f in report.get("findings", []) if isinstance(f, dict)]
        total_findings += len(findings)
        crashes = sum(1 for f in findings if f.get("category") == "crash")
        anrs = sum(1 for f in findings if f.get("category") == "anr")
        total_crashes += crashes
        total_anrs += anrs

        p_entry = platform_stats[platform]
        p_entry["runs"] += 1
        p_entry["crashes"] += crashes
        p_entry["anrs"] += anrs

        for f in findings:
            if f.get("category") == "accessibility":
                raw_meta = f.get("metadata")
                meta: dict[str, object] = raw_meta if isinstance(raw_meta, dict) else {}
                issue = str(meta.get("issue", "other"))
                a11y_counts[issue] += 1
                p_entry["accessibility"] += 1
                a11y_items.append(
                    {
                        "run_id": run_id,
                        "platform": platform,
                        "issue": issue,
                        "title": str(f.get("title", "")),
                        "screen_name": str(f.get("screen_name", "")),
                        "severity": str(f.get("severity", "low")),
                        "screenshot_path": f.get("screenshot_path"),
                    }
                )

        run_latencies = _step_latencies(report)
        p_entry["latencies"].extend(run_latencies)
        all_latencies.extend(run_latencies)

        started_at = str(report.get("started_at", ""))
        short_label = started_at[:10] if len(started_at) >= 10 else run_id
        crash_anr_trend.append(
            {
                "run_id": run_id,
                "label": f"{short_label} ({platform})",
                "started_at": started_at,
                "platform": platform,
                "crashes": crashes,
                "anrs": anrs,
            }
        )

        for step in report.get("steps", []):
            if not isinstance(step, dict):
                continue
            latency = float(step.get("transition_latency_ms", 0.0) or 0.0)
            latency_series.append(
                {
                    "run_id": run_id,
                    "platform": platform,
                    "step_number": int(step.get("step_number", 0) or 0),
                    "screen_after": str(step.get("screen_after", "")),
                    "latency_ms": round(latency, 1),
                    "slow": latency > DEFAULT_LATENCY_THRESHOLD_MS,
                }
            )

    platform_breakdown: dict[str, dict[str, Any]] = {}
    for name, stats in platform_stats.items():
        lats = stats["latencies"]
        platform_breakdown[name] = {
            "runs": stats["runs"],
            "crashes": stats["crashes"],
            "anrs": stats["anrs"],
            "accessibility": stats["accessibility"],
            "avg_latency_ms": round(sum(lats) / len(lats), 1) if lats else 0.0,
        }

    runs_out: list[dict[str, Any]] = []
    for report in sorted_newest:
        run_id = str(report.get("run_id", "unknown"))
        findings = [f for f in report.get("findings", []) if isinstance(f, dict)]
        run_lats = _step_latencies(report)
        runs_out.append(
            {
                "run_id": run_id,
                "goal": str(report.get("goal", "")),
                "status": str(report.get("status", "unknown")),
                "platform": _platform_name(report),
                "device": report.get("device", {}),
                "started_at": str(report.get("started_at", "")),
                "finished_at": str(report.get("finished_at", "")),
                "duration_seconds": float(report.get("duration_seconds", 0.0) or 0.0),
                "total_steps": int(report.get("total_steps", len(report.get("steps", [])))),
                "provider_name": str(report.get("provider_name", "unknown")),
                "severity_counts": report.get("severity_counts", {}),
                "crashes": sum(1 for f in findings if f.get("category") == "crash"),
                "anrs": sum(1 for f in findings if f.get("category") == "anr"),
                "accessibility_flags": sum(
                    1 for f in findings if f.get("category") == "accessibility"
                ),
                "avg_latency_ms": round(sum(run_lats) / len(run_lats), 1) if run_lats else 0.0,
                "max_latency_ms": round(max(run_lats), 1) if run_lats else 0.0,
                "summary": str(report.get("summary", "")),
                "triage_notes": str(report.get("triage_notes", "")),
                "crash_logs": report.get("crash_logs", []),
                "findings": findings,
                "steps": report.get("steps", []),
            }
        )

    return {
        "generated_at": _now_iso(),
        "source": source,
        "latency_threshold_ms": DEFAULT_LATENCY_THRESHOLD_MS,
        "totals": {
            "total_runs": len(reports),
            "completed_runs": completed_runs,
            "blocked_runs": blocked_runs,
            "total_findings": total_findings,
            "total_crashes": total_crashes,
            "total_anrs": total_anrs,
            "avg_latency_ms": (
                round(sum(all_latencies) / len(all_latencies), 1) if all_latencies else 0.0
            ),
            "max_latency_ms": round(max(all_latencies), 1) if all_latencies else 0.0,
            "accessibility_total": sum(a11y_counts.values()),
            "missing_labels": a11y_counts.get("missing_label", 0),
            "tiny_tap_targets": a11y_counts.get("tiny_tap_target", 0),
        },
        "platform_breakdown": platform_breakdown,
        "crash_anr_trend": crash_anr_trend,
        "latency_series": latency_series,
        "accessibility_summary": {
            "missing_labels": a11y_counts.get("missing_label", 0),
            "tiny_tap_targets": a11y_counts.get("tiny_tap_target", 0),
            "other": sum(
                count
                for key, count in a11y_counts.items()
                if key not in {"missing_label", "tiny_tap_target"}
            ),
            "items": a11y_items,
        },
        "runs": runs_out,
    }


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ai-qa-app-tester Dashboard</title>
  <style>
    :root {
      --bg: #0f172a;
      --panel: #1e293b;
      --panel-alt: #162033;
      --border: #334155;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #34d399;
      --amber: #fbbf24;
      --red: #f87171;
      --purple: #a78bfa;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 18px 24px;
      border-bottom: 1px solid var(--border);
      background: var(--panel-alt);
    }
    h1 { margin: 0; font-size: 1.25rem; letter-spacing: -0.01em; }
    .sub { color: var(--muted); font-size: 0.85rem; }
    .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    button, select {
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 0.85rem;
      cursor: pointer;
    }
    button:hover, select:hover { border-color: var(--accent); }
    button.active { background: var(--accent); color: #0f172a; font-weight: 600; border-color: var(--accent); }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.03em;
    }
    .b-demo { background: rgba(167,139,250,.2); color: var(--purple); }
    .b-live { background: rgba(52,211,153,.2); color: var(--green); }
    .b-android { background: rgba(52,211,153,.18); color: var(--green); }
    .b-ios { background: rgba(56,189,248,.18); color: var(--accent); }
    .b-mock { background: rgba(148,163,184,.2); color: #cbd5e1; }
    .b-ok { background: rgba(52,211,153,.18); color: var(--green); }
    .b-warn { background: rgba(251,191,36,.18); color: var(--amber); }
    .b-err { background: rgba(248,113,113,.2); color: var(--red); }
    main { max-width: 1320px; margin: 0 auto; padding: 20px 24px 48px; }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px;
    }
    .kpi-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-val { font-size: 1.7rem; font-weight: 700; margin: 4px 0; }
    .kpi-foot { color: var(--muted); font-size: 0.8rem; }
    .grid-2 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
      gap: 16px;
      margin-bottom: 18px;
    }
    h2 { margin: 0 0 12px; font-size: 1rem; font-weight: 600; }
    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
    th, td { padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; }
    th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }
    tbody tr { cursor: pointer; }
    tbody tr:hover { background: rgba(56,189,248,.06); }
    tbody tr.selected { background: rgba(56,189,248,.14); }
    .chart-box { width: 100%; overflow-x: auto; }
    svg text { font-family: inherit; fill: var(--muted); font-size: 11px; }
    .legend { display: flex; gap: 14px; font-size: 0.78rem; color: var(--muted); margin-top: 6px; }
    .dot { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
    .inspector-grid {
      display: grid;
      grid-template-columns: minmax(280px, 1fr) minmax(360px, 1.3fr);
      gap: 16px;
    }
    @media (max-width: 860px) {
      .inspector-grid { grid-template-columns: 1fr; }
    }
    pre {
      margin: 0;
      padding: 12px;
      background: #0b1120;
      border: 1px solid var(--border);
      border-radius: 8px;
      color: #cbd5e1;
      font-size: 0.78rem;
      max-height: 360px;
      overflow: auto;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .shot-chip {
      display: inline-block;
      margin: 3px 4px 3px 0;
      padding: 3px 8px;
      border-radius: 6px;
      background: #0b1120;
      border: 1px solid var(--border);
      color: var(--accent);
      font-size: 0.76rem;
      text-decoration: none;
    }
    .a11y-list { max-height: 210px; overflow-y: auto; font-size: 0.84rem; }
    .a11y-row {
      padding: 7px 0;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      gap: 10px;
    }
    .muted { color: var(--muted); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>ai-qa-app-tester <span id="source-badge" class="badge b-demo">Loading</span></h1>
      <div class="sub">Local mobile QA telemetry &bull; Android, iOS &amp; Mock runs</div>
    </div>
    <div class="controls">
      <button class="filter-btn active" data-platform="all">All</button>
      <button class="filter-btn" data-platform="android">Android</button>
      <button class="filter-btn" data-platform="ios">iOS</button>
      <button class="filter-btn" data-platform="mock">Mock</button>
      <button id="refresh-btn">Refresh</button>
    </div>
  </header>
  <main>
    <section class="kpis" id="kpis"></section>

    <section class="grid-2">
      <div class="card">
        <h2>Crash &amp; ANR Trend Across Runs</h2>
        <div class="chart-box" id="crash-chart"></div>
        <div class="legend">
          <span><span class="dot" style="background:var(--red)"></span>Crashes</span>
          <span><span class="dot" style="background:var(--amber)"></span>ANRs</span>
        </div>
      </div>
      <div class="card">
        <h2>Screen-Transition Latency (ms)</h2>
        <div class="chart-box" id="latency-chart"></div>
        <div class="legend">
          <span><span class="dot" style="background:var(--accent)"></span>&le; 2000 ms</span>
          <span><span class="dot" style="background:var(--red)"></span>&gt; 2000 ms (slow)</span>
        </div>
      </div>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Accessibility Flags Summary</h2>
        <div id="a11y-kpis" style="margin-bottom:10px;"></div>
        <div class="a11y-list" id="a11y-list"></div>
      </div>
      <div class="card">
        <h2>Platform Breakdown</h2>
        <div id="platform-table"></div>
      </div>
    </section>

    <section class="card" style="margin-bottom:18px;">
      <h2>Device Run History</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Run ID</th>
              <th>Platform</th>
              <th>Device / OS</th>
              <th>App</th>
              <th>Status</th>
              <th>Crashes / ANRs</th>
              <th>Avg Latency</th>
              <th>A11y</th>
            </tr>
          </thead>
          <tbody id="runs-tbody"></tbody>
        </table>
      </div>
    </section>

    <section class="card" id="inspector">
      <h2>Screen Hierarchy &amp; Screenshot Inspector</h2>
      <div class="inspector-grid">
        <div>
          <div id="run-meta" class="sub" style="margin-bottom:10px;">Select a run above.</div>
          <label class="sub" for="step-select">Step:</label>
          <select id="step-select" style="margin-left:6px;margin-bottom:10px;"></select>
          <div id="step-details" style="font-size:0.84rem;margin-bottom:10px;"></div>
          <div id="screenshot-refs"></div>
        </div>
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span class="sub" id="hierarchy-label">UI Hierarchy</span>
            <button id="copy-hierarchy">Copy</button>
          </div>
          <pre id="hierarchy-viewer">No hierarchy captured for this step.</pre>
        </div>
      </div>
    </section>
  </main>

  <script>
    let payload = null;
    let activePlatform = 'all';
    let selectedRunId = null;

    function esc(s) {
      return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    function platformBadge(p) {
      const cls = p === 'android' ? 'b-android' : (p === 'ios' ? 'b-ios' : 'b-mock');
      return `<span class="badge ${cls}">${esc(p)}</span>`;
    }

    function statusBadge(s) {
      const cls = (s === 'completed' || s === 'limit_reached') ? 'b-ok' : (s === 'blocked' ? 'b-warn' : 'b-err');
      return `<span class="badge ${cls}">${esc(s)}</span>`;
    }

    async function loadData() {
      const res = await fetch('/api/summary');
      payload = await res.json();
      const badge = document.getElementById('source-badge');
      badge.textContent = payload.source === 'demo' ? 'Demo Mode' : 'Live Reports';
      badge.className = 'badge ' + (payload.source === 'demo' ? 'b-demo' : 'b-live');
      render();
    }

    function filteredRuns() {
      if (!payload) return [];
      return activePlatform === 'all'
        ? payload.runs
        : payload.runs.filter(r => r.platform === activePlatform);
    }

    function renderKPIs(runs) {
      const totalCrashes = runs.reduce((a, r) => a + r.crashes, 0);
      const totalAnrs = runs.reduce((a, r) => a + r.anrs, 0);
      const totalA11y = runs.reduce((a, r) => a + r.accessibility_flags, 0);
      const allLats = runs.flatMap(r => (r.steps || []).map(s => Number(s.transition_latency_ms || 0)));
      const avgLat = allLats.length ? Math.round(allLats.reduce((a, b) => a + b, 0) / allLats.length) : 0;
      const maxLat = allLats.length ? Math.round(Math.max(...allLats)) : 0;
      const androidRuns = runs.filter(r => r.platform === 'android').length;
      const iosRuns = runs.filter(r => r.platform === 'ios').length;
      const mockRuns = runs.filter(r => r.platform === 'mock').length;

      document.getElementById('kpis').innerHTML = `
        <div class="card"><div class="kpi-label">Total Runs</div><div class="kpi-val">${runs.length}</div>
          <div class="kpi-foot">Android ${androidRuns} &bull; iOS ${iosRuns} &bull; Mock ${mockRuns}</div></div>
        <div class="card"><div class="kpi-label">Crashes / ANRs</div><div class="kpi-val" style="color:${(totalCrashes+totalAnrs)>0?'var(--red)':'var(--green)'}">${totalCrashes} / ${totalAnrs}</div>
          <div class="kpi-foot">${totalCrashes} crashes &bull; ${totalAnrs} ANRs</div></div>
        <div class="card"><div class="kpi-label">Avg Transition Latency</div><div class="kpi-val">${avgLat} ms</div>
          <div class="kpi-foot">Peak: ${maxLat} ms (budget ${payload.latency_threshold_ms} ms)</div></div>
        <div class="card"><div class="kpi-label">Accessibility Flags</div><div class="kpi-val" style="color:${totalA11y>0?'var(--amber)':'var(--green)'}">${totalA11y}</div>
          <div class="kpi-foot">Labels: ${payload.accessibility_summary.missing_labels} &bull; Targets: ${payload.accessibility_summary.tiny_tap_targets}</div></div>
      `;
    }

    function renderCrashChart() {
      const series = (payload.crash_anr_trend || []).filter(
        d => activePlatform === 'all' || d.platform === activePlatform
      );
      if (!series.length) {
        document.getElementById('crash-chart').innerHTML = '<div class="muted">No runs match this filter.</div>';
        return;
      }
      const maxV = Math.max(2, ...series.map(d => Math.max(d.crashes, d.anrs)));
      const w = Math.max(420, series.length * 105);
      const h = 190;
      const barZone = 135;
      const bars = series.map((d, i) => {
        const x = 40 + i * 95;
        const ch = Math.round((d.crashes / maxV) * barZone);
        const ah = Math.round((d.anrs / maxV) * barZone);
        return `
          <rect x="${x}" y="${150 - ch}" width="24" height="${ch}" fill="#f87171" rx="3"><title>Crashes: ${d.crashes}</title></rect>
          <rect x="${x + 28}" y="${150 - ah}" width="24" height="${ah}" fill="#fbbf24" rx="3"><title>ANRs: ${d.anrs}</title></rect>
          <text x="${x + 26}" y="170" text-anchor="middle">${esc(d.label)}</text>
          <text x="${x + 12}" y="${144 - ch}" text-anchor="middle">${d.crashes}</text>
          <text x="${x + 40}" y="${144 - ah}" text-anchor="middle">${d.anrs}</text>
        `;
      }).join('');
      document.getElementById('crash-chart').innerHTML = `
        <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
          <line x1="30" y1="150" x2="${w - 10}" y2="150" stroke="#334155" />
          ${bars}
        </svg>`;
    }

    function renderLatencyChart() {
      const series = (payload.latency_series || []).filter(
        d => activePlatform === 'all' || d.platform === activePlatform
      );
      if (!series.length) {
        document.getElementById('latency-chart').innerHTML = '<div class="muted">No step latency records.</div>';
        return;
      }
      const threshold = payload.latency_threshold_ms || 2000;
      const maxV = Math.max(threshold * 1.15, ...series.map(d => d.latency_ms));
      const stepW = 46;
      const w = Math.max(420, 50 + series.length * stepW);
      const h = 190;
      const barZone = 135;
      const ty = 150 - Math.round((threshold / maxV) * barZone);
      const bars = series.map((d, i) => {
        const x = 42 + i * stepW;
        const bh = Math.max(2, Math.round((d.latency_ms / maxV) * barZone));
        const color = d.latency_ms > threshold ? '#f87171' : '#38bdf8';
        return `
          <rect x="${x}" y="${150 - bh}" width="28" height="${bh}" fill="${color}" rx="3">
            <title>${esc(d.run_id)} step ${d.step_number} (${esc(d.screen_after)}): ${d.latency_ms} ms</title>
          </rect>
          <text x="${x + 14}" y="168" text-anchor="middle">S${d.step_number}</text>
        `;
      }).join('');
      document.getElementById('latency-chart').innerHTML = `
        <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
          <line x1="30" y1="150" x2="${w - 10}" y2="150" stroke="#334155" />
          <line x1="30" y1="${ty}" x2="${w - 10}" y2="${ty}" stroke="#f87171" stroke-dasharray="4 4" />
          <text x="${w - 14}" y="${ty - 4}" text-anchor="end">${threshold} ms</text>
          ${bars}
        </svg>`;
    }

    function renderA11y() {
      const items = (payload.accessibility_summary.items || []).filter(
        d => activePlatform === 'all' || d.platform === activePlatform
      );
      const missing = items.filter(i => i.issue === 'missing_label').length;
      const tiny = items.filter(i => i.issue === 'tiny_tap_target').length;
      document.getElementById('a11y-kpis').innerHTML = `
        <span class="badge b-warn">Missing Labels: ${missing}</span>
        <span class="badge b-mock" style="margin-left:6px;">Tiny Tap Targets: ${tiny}</span>`;
      document.getElementById('a11y-list').innerHTML = items.length
        ? items.map(i => `
            <div class="a11y-row">
              <div><strong>${esc(i.screen_name)}</strong> &mdash; ${esc(i.title)}</div>
              <div>${platformBadge(i.platform)}</div>
            </div>`).join('')
        : '<div class="muted">No accessibility flags found.</div>';
    }

    function renderPlatforms() {
      const pb = payload.platform_breakdown || {};
      const rows = Object.entries(pb).map(([name, s]) => `
        <tr>
          <td>${platformBadge(name)}</td>
          <td>${s.runs}</td>
          <td>${s.crashes} / ${s.anrs}</td>
          <td>${s.avg_latency_ms} ms</td>
          <td>${s.accessibility}</td>
        </tr>`).join('');
      document.getElementById('platform-table').innerHTML = `
        <table>
          <thead><tr><th>Platform</th><th>Runs</th><th>Crash/ANR</th><th>Avg Latency</th><th>A11y</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>`;
    }

    function renderRunsTable(runs) {
      if (!selectedRunId || !runs.some(r => r.run_id === selectedRunId)) {
        selectedRunId = runs.length ? runs[0].run_id : null;
      }
      document.getElementById('runs-tbody').innerHTML = runs.map(r => `
        <tr class="${r.run_id === selectedRunId ? 'selected' : ''}" data-run="${esc(r.run_id)}">
          <td><code>${esc(r.run_id)}</code></td>
          <td>${platformBadge(r.platform)}</td>
          <td>${esc(r.device.model || r.device.device_id)} <span class="muted">(${esc(r.device.os_version || '')})</span></td>
          <td><code>${esc(r.device.app_id || '')}</code></td>
          <td>${statusBadge(r.status)}</td>
          <td>${r.crashes} / ${r.anrs}</td>
          <td>${r.avg_latency_ms} ms</td>
          <td>${r.accessibility_flags}</td>
        </tr>`).join('');
      document.querySelectorAll('#runs-tbody tr').forEach(tr => {
        tr.addEventListener('click', () => {
          selectedRunId = tr.dataset.run;
          renderRunsTable(runs);
          renderInspector(runs);
        });
      });
    }

    function renderInspector(runs) {
      const run = runs.find(r => r.run_id === selectedRunId);
      const select = document.getElementById('step-select');
      const viewer = document.getElementById('hierarchy-viewer');
      const meta = document.getElementById('run-meta');
      const details = document.getElementById('step-details');
      const shots = document.getElementById('screenshot-refs');
      const label = document.getElementById('hierarchy-label');

      if (!run) {
        meta.textContent = 'No runs available.';
        select.innerHTML = '';
        details.textContent = '';
        shots.innerHTML = '';
        viewer.textContent = 'No hierarchy available.';
        return;
      }

      meta.innerHTML = `<strong>${esc(run.run_id)}</strong> &bull; ${esc(run.device.model || '')} (${esc(run.device.os_version || '')}) &bull; Goal: ${esc(run.goal)}`;
      const steps = run.steps || [];
      select.innerHTML = steps.map((s, idx) =>
        `<option value="${idx}">Step ${s.step_number}: ${esc(s.screen_before)} &rarr; ${esc(s.screen_after)}</option>`
      ).join('');

      function showStep(idx) {
        const s = steps[idx];
        if (!s) {
          viewer.textContent = 'No steps recorded.';
          return;
        }
        const act = s.action || {};
        details.innerHTML = `Action: <code>${esc(act.action_type || '')}</code> ${esc(act.target_label || act.direction || '')} &bull; Latency: <strong>${esc(s.transition_latency_ms || 0)} ms</strong>`;
        if (s.screenshot_path) {
          shots.innerHTML = `<a class="shot-chip" href="/api/screenshots/${encodeURIComponent(run.run_id)}/${encodeURIComponent(s.screenshot_path)}" target="_blank">${esc(s.screenshot_path)}</a>`;
        } else {
          shots.innerHTML = '<span class="muted">No screenshot reference recorded.</span>';
        }
        label.textContent = `UI Hierarchy (${String(s.hierarchy_format || 'xml').toUpperCase()})`;
        viewer.textContent = s.hierarchy_raw || 'No hierarchy captured for this step (run with updated agent to store raw XML/JSON).';
      }

      select.onchange = () => showStep(Number(select.value));
      showStep(0);
    }

    function render() {
      const runs = filteredRuns();
      renderKPIs(runs);
      renderCrashChart();
      renderLatencyChart();
      renderA11y();
      renderPlatforms();
      renderRunsTable(runs);
      renderInspector(runs);
    }

    document.querySelectorAll('.filter-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        activePlatform = btn.dataset.platform;
        render();
      });
    });
    document.getElementById('refresh-btn').addEventListener('click', loadData);
    document.getElementById('copy-hierarchy').addEventListener('click', () => {
      const text = document.getElementById('hierarchy-viewer').textContent;
      if (navigator.clipboard) navigator.clipboard.writeText(text);
    });
    loadData();
  </script>
</body>
</html>
"""


def _make_handler(
    reports_dir: Path,
    demo: bool,
) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def _resolve_data(self) -> tuple[dict[str, Any], dict[str, Path]]:
            if demo:
                return aggregate_dashboard_data(build_demo_reports(), source="demo"), {}
            loaded, run_dirs = load_reports(reports_dir)
            if not loaded:
                return aggregate_dashboard_data(build_demo_reports(), source="demo"), {}
            return aggregate_dashboard_data(loaded, source="reports"), run_dirs

        def _send_json(self, body: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            raw = json.dumps(body, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html: str) -> None:
            raw = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path in {"/", "/index.html"}:
                self._send_html(DASHBOARD_HTML.replace("</body>", CHAT_PANEL_HTML + "</body>"))
                return

            data, run_dirs = self._resolve_data()

            if path == "/api/health":
                self._send_json(
                    {
                        "status": "ok",
                        "mode": data["source"],
                        "run_count": data["totals"]["total_runs"],
                    }
                )
                return

            if path == "/api/summary":
                self._send_json(data)
                return

            if path == "/api/runs":
                self._send_json({"source": data["source"], "runs": data["runs"]})
                return

            if path.startswith("/api/runs/"):
                run_id = path[len("/api/runs/") :].strip("/")
                for run in data["runs"]:
                    if run["run_id"] == run_id:
                        self._send_json(run)
                        return
                self._send_json(
                    {"error": f"Run '{run_id}' not found."},
                    status=HTTPStatus.NOT_FOUND,
                )
                return

            if path.startswith("/api/screenshots/"):
                rest = path[len("/api/screenshots/") :]
                if "/" not in rest:
                    self._send_json(
                        {"error": "Invalid screenshot path."},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                run_id, rel_file = rest.split("/", 1)
                base_dir = run_dirs.get(run_id)
                if base_dir is None:
                    self._send_json(
                        {"error": "Screenshot unavailable for demo or unknown run."},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return
                resolved_base = base_dir.resolve()
                target = (resolved_base / rel_file).resolve()
                if not target.is_relative_to(resolved_base) or not target.is_file():
                    self._send_json({"error": "Screenshot not found."}, status=HTTPStatus.NOT_FOUND)
                    return
                content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                raw = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self._send_json({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            path = unquote(urlparse(self.path).path)
            if path != "/api/chat":
                self._send_json({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)
                return
            # Owner-only: chat is never served to non-loopback clients, even
            # if the dashboard itself was bound to a wider host.
            client = self.client_address[0] if self.client_address else None
            if not is_loopback_address(str(client) if client is not None else None):
                self._send_json(
                    {"error": "Chat is only available from localhost."},
                    status=HTTPStatus.FORBIDDEN,
                )
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length <= 0 or length > 16384:
                self._send_json(
                    {"error": 'Expected a small JSON body: {"question": "..."}.'},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(
                    {"error": "Body must be valid JSON."}, status=HTTPStatus.BAD_REQUEST
                )
                return
            question = body.get("question") if isinstance(body, dict) else None
            if not isinstance(question, str) or not question.strip():
                self._send_json(
                    {"error": "Field 'question' must be a non-empty string."},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            data, _run_dirs = self._resolve_data()
            snapshot = build_snapshot(data)
            self._send_json(
                {"answer": answer_question(question.strip(), snapshot), "snapshot": snapshot}
            )

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return None

    return DashboardHandler


def create_dashboard_server(
    reports_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8082,
    demo: bool = False,
) -> ThreadingHTTPServer:
    """Create a configured stdlib HTTP server for the QA dashboard."""
    handler = _make_handler(reports_dir=reports_dir, demo=demo)
    return ThreadingHTTPServer((host, port), handler)


def serve_dashboard(
    reports_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8082,
    demo: bool = False,
) -> None:
    """Run the local QA dashboard until interrupted."""
    server = create_dashboard_server(reports_dir=reports_dir, host=host, port=port, demo=demo)
    mode = "demo" if demo else f"reports ({reports_dir})"
    print(f"ai-app-qa dashboard serving on http://{host}:{port} [{mode}]")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard server.")
    finally:
        server.server_close()
