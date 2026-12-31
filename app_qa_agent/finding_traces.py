"""Export run findings and crashes as verify-pillar traces.

Every finding becomes one ``finding.reported`` trace for this repo
(``ai-qa-app-tester``, pillar ``verify``) whose payload carries at least
``category``, ``message``, ``platform``, and ``run_id``. Crash-log lines
that are not already represented by a finding's log excerpt are exported
the same way (category ``crash``, severity ``critical``) so a crash is
never reported twice and never dropped.
"""

from __future__ import annotations

from pathlib import Path

from app_qa_agent.models import Finding, Severity, TestRunReport
from app_qa_agent.traces import PILLAR, REPO, Trace, emit_trace, make_trace

FINDING_EVENT = "finding.reported"

# Finding severities map one-to-one onto trace severities, preserving order:
# info < low < medium < high < critical  ->  debug < info < warning < error < critical.
SEVERITY_MAP: dict[Severity, str] = {
    Severity.INFO: "debug",
    Severity.LOW: "info",
    Severity.MEDIUM: "warning",
    Severity.HIGH: "error",
    Severity.CRITICAL: "critical",
}


def map_severity(severity: Severity) -> str:
    """Map a finding :class:`Severity` to a trace severity string."""
    return SEVERITY_MAP[severity]


def finding_to_trace(
    finding: Finding,
    *,
    platform: str,
    run_id: str,
    timestamp: str | None = None,
) -> Trace:
    """Convert one finding to a ``finding.reported`` trace."""
    return make_trace(
        REPO,
        PILLAR,
        FINDING_EVENT,
        severity=map_severity(finding.severity),
        payload={
            "category": finding.category,
            "message": finding.title,
            "platform": platform,
            "run_id": run_id,
            "description": finding.description,
            "finding_severity": finding.severity.value,
            "screen_name": finding.screen_name,
            "step_number": finding.step_number,
            "log_excerpt": finding.log_excerpt,
            "screenshot_path": finding.screenshot_path,
        },
        timestamp=timestamp,
    )


def crash_log_to_trace(
    crash_log: str,
    *,
    platform: str,
    run_id: str,
    timestamp: str | None = None,
) -> Trace:
    """Convert one raw crash/ANR log line to a ``finding.reported`` trace."""
    return make_trace(
        REPO,
        PILLAR,
        FINDING_EVENT,
        severity="critical",
        payload={
            "category": "crash",
            "message": crash_log,
            "platform": platform,
            "run_id": run_id,
            "description": "Crash/ANR log line captured during the run.",
            "finding_severity": Severity.CRITICAL.value,
            "log_excerpt": crash_log,
        },
        timestamp=timestamp,
    )


def report_to_traces(report: TestRunReport, *, timestamp: str | None = None) -> list[Trace]:
    """Convert a run's findings (and unrepresented crash logs) to traces.

    ``timestamp`` defaults to the run's ``finished_at`` (normalized to the
    contract's ``Z`` form by :func:`make_trace`); pass one explicitly to
    override, e.g. in tests.
    """
    effective_timestamp = timestamp if timestamp is not None else report.finished_at
    platform = report.device.platform
    traces = [
        finding_to_trace(
            finding, platform=platform, run_id=report.run_id, timestamp=effective_timestamp
        )
        for finding in report.findings
    ]
    represented = {finding.log_excerpt for finding in report.findings if finding.log_excerpt}
    for crash_log in report.crash_logs:
        if crash_log in represented:
            continue
        represented.add(crash_log)
        traces.append(
            crash_log_to_trace(
                crash_log, platform=platform, run_id=report.run_id, timestamp=effective_timestamp
            )
        )
    return traces


def export_findings_traces(
    report: TestRunReport, path: str | Path, *, timestamp: str | None = None
) -> int:
    """Append a run's finding/crash traces to ``path`` as JSONL.

    Returns the number of traces written. Appending (rather than
    overwriting) matches :func:`app_qa_agent.traces.emit_trace`, so traces
    from several runs can accumulate in one file.
    """
    traces = report_to_traces(report, timestamp=timestamp)
    for trace in traces:
        emit_trace(path, trace)
    return len(traces)
