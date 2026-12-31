"""Command-line entry point for ai-qa-app-tester (`ai-app-qa`)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app_qa_agent.agent import QAAgent
from app_qa_agent.checks import HealthChecker
from app_qa_agent.dashboard import serve_dashboard
from app_qa_agent.drivers import create_driver
from app_qa_agent.guardrails import GuardrailConfig, SafetyGuardrails
from app_qa_agent.llm import LLMProvider, MockLLMProvider, OllamaProvider
from app_qa_agent.reporter import ReportWriter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-app-qa",
        description="Agentic mobile and native app QA tester with safety guardrails.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_cmd = subparsers.add_parser("run", help="Execute an agentic QA run against an app.")
    run_cmd.add_argument(
        "--platform",
        required=True,
        choices=["android", "ios", "mock"],
        help="Target platform driver (android, ios, or mock).",
    )
    run_cmd.add_argument(
        "--app",
        required=True,
        dest="app_id",
        help="Target app package name (Android) or bundle ID (iOS).",
    )
    run_cmd.add_argument(
        "--goal",
        required=True,
        help="Plain-English QA goal for the agent to explore.",
    )
    run_cmd.add_argument(
        "--max-steps",
        type=int,
        default=15,
        help="Maximum number of agent steps (default: 15).",
    )
    run_cmd.add_argument(
        "--max-seconds",
        type=float,
        default=180.0,
        help="Maximum wall-clock run duration in seconds (default: 180).",
    )
    run_cmd.add_argument(
        "--allow-bundle",
        action="append",
        dest="allowed_bundles",
        default=[],
        help="Explicitly allowlisted bundle/package ID (repeatable). Defaults to --app if omitted.",
    )
    run_cmd.add_argument(
        "--allow-destructive",
        action="store_true",
        help="Permit destructive actions (delete account, payments, external messages).",
    )
    run_cmd.add_argument(
        "--provider",
        choices=["ollama", "mock"],
        default="ollama",
        help="LLM planner provider (default: ollama).",
    )
    run_cmd.add_argument(
        "--model",
        default="llama3.1",
        help="Ollama model name (default: llama3.1).",
    )
    run_cmd.add_argument(
        "--ollama-url",
        default="http://localhost:11434",
        help="Ollama server base URL (default: http://localhost:11434).",
    )
    run_cmd.add_argument(
        "--device-id",
        default=None,
        help="ADB serial or iOS simulator name.",
    )
    run_cmd.add_argument(
        "--appium-url",
        default="http://127.0.0.1:4723",
        help="Appium server URL for iOS runs (default: http://127.0.0.1:4723).",
    )
    run_cmd.add_argument(
        "--mock-driver",
        action="store_true",
        help="Use deterministic simulator driver even when --platform is android or ios.",
    )
    run_cmd.add_argument(
        "--output-dir",
        default="qa_output",
        help="Directory to write report.json, report.md, and screenshots/ (default: qa_output).",
    )
    run_cmd.add_argument(
        "--latency-threshold-ms",
        type=float,
        default=2000.0,
        help="Transition latency threshold in ms (default: 2000).",
    )
    run_cmd.add_argument(
        "--no-edge-cases",
        action="store_true",
        help="Disable invalid-input, rotation, and back-navigation edge-case probes.",
    )
    dash_cmd = subparsers.add_parser(
        "dashboard",
        help="Launch a local web dashboard displaying QA run history, trends, and hierarchies.",
    )
    dash_cmd.add_argument(
        "--reports-dir",
        default="./reports",
        help="Directory containing report.json files (default: ./reports).",
    )
    dash_cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host for the dashboard server (default: 127.0.0.1).",
    )
    dash_cmd.add_argument(
        "--port",
        type=int,
        default=8082,
        help="Port for the dashboard server (default: 8082).",
    )
    dash_cmd.add_argument(
        "--demo",
        action="store_true",
        help="Serve built-in sample/demo Android, iOS, and Mock reports.",
    )
    return parser


def _build_llm(args: argparse.Namespace) -> LLMProvider:
    if args.provider == "mock":
        return MockLLMProvider()
    return OllamaProvider(model=args.model, base_url=args.ollama_url)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "dashboard":
        serve_dashboard(
            reports_dir=Path(args.reports_dir),
            host=args.host,
            port=args.port,
            demo=args.demo,
        )
        return 0

    if args.command != "run":
        parser.error(f"Unknown command: {args.command}")
        return 2

    allowed = set(args.allowed_bundles) if args.allowed_bundles else {args.app_id}
    output_dir = Path(args.output_dir)

    driver = create_driver(
        platform=args.platform,
        app_id=args.app_id,
        device_id=args.device_id,
        appium_url=args.appium_url,
        use_mock=args.mock_driver,
    )
    guardrails = SafetyGuardrails(
        GuardrailConfig(
            allowed_bundles=allowed,
            max_steps=args.max_steps,
            max_duration_seconds=args.max_seconds,
            allow_destructive=args.allow_destructive,
        )
    )
    checker = HealthChecker(
        platform=args.platform,
        latency_threshold_ms=args.latency_threshold_ms,
        screenshot_dir=output_dir / "screenshots",
    )
    llm = _build_llm(args)

    try:
        agent = QAAgent(
            driver=driver,
            llm=llm,
            guardrails=guardrails,
            checker=checker,
            probe_edge_cases=not args.no_edge_cases,
        )
        report = agent.run(app_id=args.app_id, goal=args.goal)
        json_path, md_path = ReportWriter().write(report, output_dir)
    finally:
        driver.close()

    print(report.summary)
    print(f"Status: {report.status}")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {md_path}")
    return 0 if report.status in {"completed", "limit_reached"} else 1


if __name__ == "__main__":
    sys.exit(main())
