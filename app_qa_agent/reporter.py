"""Structured JSON and Markdown bug report generation."""

from __future__ import annotations

import json
from pathlib import Path

from app_qa_agent.models import TestRunReport


class ReportWriter:
    """Renders TestRunReport instances to JSON and Markdown artifacts."""

    def render_json(self, report: TestRunReport) -> str:
        """Serialize a TestRunReport to pretty-printed JSON."""
        return json.dumps(report.to_dict(), indent=2)

    def render_markdown(self, report: TestRunReport) -> str:
        """Render a human-readable Markdown QA bug report."""
        counts = report.severity_counts()
        lines: list[str] = [
            f"# Mobile QA Report — `{report.device.app_id}`",
            "",
            f"- **Run ID:** `{report.run_id}`",
            f"- **Status:** {report.status}",
            f"- **Goal:** {report.goal}",
            f"- **Provider:** `{report.provider_name}`",
            f"- **Duration:** {report.duration_seconds:.2f}s ({report.total_steps} step(s))",
            f"- **Started:** {report.started_at}",
            f"- **Finished:** {report.finished_at}",
            "",
            "## Device & OS Metadata",
            "",
            f"- **Platform:** {report.device.platform}",
            f"- **Driver:** {report.device.driver_name}",
            f"- **Device ID:** `{report.device.device_id}`",
            f"- **Model:** {report.device.model}",
            f"- **OS Version:** {report.device.os_version}",
            f"- **Final Orientation:** {report.device.orientation}",
            "",
            "## Summary",
            "",
            report.summary,
            "",
            "| Severity | Count |",
            "| --- | ---: |",
            f"| Critical | {counts['critical']} |",
            f"| High | {counts['high']} |",
            f"| Medium | {counts['medium']} |",
            f"| Low | {counts['low']} |",
            f"| Info | {counts['info']} |",
            "",
        ]

        if report.triage_notes:
            lines.extend(["### Triage Notes", "", report.triage_notes, ""])

        lines.extend(["## Findings", ""])
        if not report.findings:
            lines.append("No findings were reported during this run.")
            lines.append("")
        else:
            for idx, finding in enumerate(report.findings, start=1):
                lines.extend(
                    [
                        f"### {idx}. [{finding.severity.value.upper()}] {finding.title}",
                        "",
                        f"- **Category:** `{finding.category}`",
                        f"- **Screen:** `{finding.screen_name}`",
                        f"- **Step:** {finding.step_number}",
                        f"- **Description:** {finding.description}",
                    ]
                )
                if finding.screenshot_path:
                    lines.append(f"- **Screenshot:** `{finding.screenshot_path}`")
                if finding.repro_steps:
                    lines.append("- **Repro Steps:**")
                    for step in finding.repro_steps:
                        lines.append(f"  1. {step}")
                if finding.log_excerpt:
                    lines.extend(
                        [
                            "- **Log Excerpt:**",
                            "",
                            "```text",
                            finding.log_excerpt,
                            "```",
                        ]
                    )
                lines.append("")

        if report.crash_logs:
            lines.extend(
                [
                    "## Crash & ANR Logs",
                    "",
                    "```text",
                    *report.crash_logs,
                    "```",
                    "",
                ]
            )

        lines.extend(["## Step Log", ""])
        if not report.steps:
            lines.append("No steps executed.")
        else:
            lines.append("| # | Screen | Action | Allowed | Latency (ms) | Screenshot |")
            lines.append("| ---: | --- | --- | --- | ---: | --- |")
            for s in report.steps:
                allowed = "Yes" if s.allowed else "Blocked"
                shot = f"`{s.screenshot_path}`" if s.screenshot_path else "—"
                lines.append(
                    f"| {s.step_number} | `{s.screen_before}` → `{s.screen_after}` "
                    f"| {s.action.describe()} | {allowed} | "
                    f"{s.transition_latency_ms:.0f} | {shot} |"
                )
        lines.append("")
        return "\n".join(lines)

    def write(self, report: TestRunReport, output_dir: Path) -> tuple[Path, Path]:
        """Write report.json and report.md into output_dir."""
        output_dir.mkdir(parents=True, exist_ok=True)
        json_path = output_dir / "report.json"
        md_path = output_dir / "report.md"
        json_path.write_text(self.render_json(report), encoding="utf-8")
        md_path.write_text(self.render_markdown(report), encoding="utf-8")
        return json_path, md_path
