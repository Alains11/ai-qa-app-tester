# Vendored fallback copy. Delete once loop-core is published and depended on.
"""Suite trace contract: JSONL events shared identically across all suite repos.

Each trace is a JSON object with exactly these fields:

- ``trace_id``: string, ``uuid4().hex`` by default
- ``repo``: non-empty string naming the emitting repository
- ``pillar``: one of ``"operate"``, ``"verify"``, ``"govern"``
- ``event``: non-empty dotted string, e.g. ``"finding.reported"``
- ``severity``: one of ``"debug"``, ``"info"``, ``"warning"``, ``"error"``,
  ``"critical"`` (default ``"info"``)
- ``payload``: dict (default ``{}``)
- ``timestamp``: ISO-8601 UTC string, e.g. ``"2026-12-31T04:00:00Z"``

This repo is the *verify* pillar; see :data:`REPO` and :data:`PILLAR`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = "ai-qa-app-tester"
PILLAR = "verify"

PILLARS = frozenset({"operate", "verify", "govern"})
SEVERITIES = frozenset({"debug", "info", "warning", "error", "critical"})

TRACE_FIELDS = frozenset(
    {"trace_id", "repo", "pillar", "event", "severity", "payload", "timestamp"}
)

# A trace is a plain JSON-compatible dict with exactly TRACE_FIELDS.
Trace = dict[str, Any]


class TraceValidationError(ValueError):
    """Raised when an object does not satisfy the trace contract."""


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_timestamp(timestamp: Any) -> str:
    """Return the canonical ``...Z`` form, rejecting non-UTC/invalid values."""
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise TraceValidationError("timestamp must be a non-empty ISO-8601 UTC string")
    value = timestamp.strip()
    if "T" not in value:
        raise TraceValidationError(f"timestamp must be ISO-8601 with a 'T' separator: {value!r}")
    if value.endswith("Z"):
        candidate = value[:-1] + "+00:00"
    elif value.endswith("+00:00"):
        candidate = value
    else:
        raise TraceValidationError(f"timestamp must be UTC ('Z' or '+00:00'): {value!r}")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise TraceValidationError(f"timestamp is not valid ISO-8601: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise TraceValidationError(f"timestamp must be UTC: {value!r}")
    return value[: -len("+00:00")] + "Z" if value.endswith("+00:00") else value


def validate_trace(obj: Any) -> Trace:
    """Validate ``obj`` against the trace contract.

    Returns a normalized copy (canonical ``Z`` timestamp, copied payload).
    Raises :class:`TraceValidationError` for a non-dict object, missing or
    extra fields, an invalid pillar/severity, a non-dict payload, an empty
    repo/event/trace_id, or a non-UTC/invalid timestamp.
    """
    if not isinstance(obj, dict):
        raise TraceValidationError(f"trace must be a dict, got {type(obj).__name__}")
    fields = set(obj)
    if fields != TRACE_FIELDS:
        missing = sorted(TRACE_FIELDS - fields)
        extra = sorted(fields - TRACE_FIELDS)
        raise TraceValidationError(
            f"trace fields must be exactly {sorted(TRACE_FIELDS)}; missing={missing}, extra={extra}"
        )

    trace_id = obj["trace_id"]
    if not isinstance(trace_id, str) or not trace_id.strip():
        raise TraceValidationError("trace_id must be a non-empty string")

    repo = obj["repo"]
    if not isinstance(repo, str) or not repo.strip():
        raise TraceValidationError("repo must be a non-empty string")

    pillar = obj["pillar"]
    if pillar not in PILLARS:
        raise TraceValidationError(f"pillar must be one of {sorted(PILLARS)}, got {pillar!r}")

    event = obj["event"]
    if not isinstance(event, str) or not event.strip():
        raise TraceValidationError("event must be a non-empty dotted string")
    if any(part == "" for part in event.strip().split(".")) or any(
        char.isspace() for char in event
    ):
        raise TraceValidationError(f"event must be a dotted string without spaces: {event!r}")

    severity = obj["severity"]
    if severity not in SEVERITIES:
        raise TraceValidationError(
            f"severity must be one of {sorted(SEVERITIES)}, got {severity!r}"
        )

    payload = obj["payload"]
    if not isinstance(payload, dict):
        raise TraceValidationError(f"payload must be a dict, got {type(payload).__name__}")

    return {
        "trace_id": trace_id,
        "repo": repo,
        "pillar": pillar,
        "event": event,
        "severity": severity,
        "payload": dict(payload),
        "timestamp": _validate_timestamp(obj["timestamp"]),
    }


def make_trace(
    repo: str,
    pillar: str,
    event: str,
    severity: str = "info",
    payload: dict[str, Any] | None = None,
    trace_id: str | None = None,
    timestamp: str | None = None,
) -> Trace:
    """Build and validate a trace, defaulting id/timestamp/severity/payload."""
    return validate_trace(
        {
            "trace_id": trace_id if trace_id is not None else uuid.uuid4().hex,
            "repo": repo,
            "pillar": pillar,
            "event": event,
            "severity": severity,
            "payload": {} if payload is None else payload,
            "timestamp": timestamp if timestamp is not None else _utc_now(),
        }
    )


def emit_trace(path: str | Path, trace: Trace) -> Trace:
    """Validate ``trace`` and append it as one JSON line to ``path``.

    Parent directories are created as needed. Returns the normalized trace
    that was written.
    """
    normalized = validate_trace(trace)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if target.exists() and target.stat().st_size > 0:
        with target.open("rb") as handle:
            handle.seek(-1, 2)
            if handle.read(1) != b"\n":
                prefix = "\n"
    with target.open("a", encoding="utf-8") as handle:
        handle.write(prefix + json.dumps(normalized, sort_keys=True) + "\n")
    return normalized


def read_traces(path: str | Path) -> list[Trace]:
    """Read and validate every trace in a JSONL file, skipping blank lines.

    Raises :class:`FileNotFoundError` if ``path`` does not exist and
    :class:`TraceValidationError` (naming the line) for malformed lines.
    """
    traces: list[Trace] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise TraceValidationError(
                    f"{path}:{line_number}: invalid JSON: {exc.msg}"
                ) from exc
            try:
                traces.append(validate_trace(obj))
            except TraceValidationError as exc:
                raise TraceValidationError(f"{path}:{line_number}: {exc}") from exc
    return traces
