"""Owner-only, deterministic in-board chat over dashboard aggregate data.

Stdlib only and no LLM: :func:`build_snapshot` reduces an
``aggregate_dashboard_data`` payload to a small JSON-serializable summary,
and :func:`answer_question` answers from that snapshot with fixed rules.
The dashboard only exposes this over loopback (see ``is_loopback_address``).
"""

from __future__ import annotations

import ipaddress
import re
from collections import Counter
from typing import Any

HELP_TEXT = (
    "I can answer from the current dashboard data about: run counts and "
    'statuses ("how many runs?"), crashes and ANRs ("any crashes?"), '
    'screen-transition latency ("what is the slowest step?"), '
    'accessibility ("how many missing labels?"), and platforms '
    '("how is Android doing?").'
)

_KNOWN_PLATFORMS = ("android", "ios", "mock")


def is_loopback_address(address: str | None) -> bool:
    """Return True only for localhost / loopback IPs (the chat's owner gate)."""
    if not address:
        return False
    value = address.strip().lower()
    if value == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_loopback)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def build_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce an ``aggregate_dashboard_data`` payload to a chat snapshot.

    Defensive against missing/partial keys so an empty or malformed payload
    yields a zeroed snapshot instead of raising.
    """
    payload = _as_dict(payload)
    totals = _as_dict(payload.get("totals"))
    runs = [r for r in _as_list(payload.get("runs")) if isinstance(r, dict)]
    latency_series = [s for s in _as_list(payload.get("latency_series")) if isinstance(s, dict)]
    a11y = _as_dict(payload.get("accessibility_summary"))
    threshold = _as_float(payload.get("latency_threshold_ms"), 2000.0)

    # Platforms: prefer the aggregate breakdown, else derive from runs.
    platforms: dict[str, dict[str, Any]] = {}
    for name, stats in _as_dict(payload.get("platform_breakdown")).items():
        stats = _as_dict(stats)
        platforms[str(name).lower()] = {
            "runs": _as_int(stats.get("runs")),
            "crashes": _as_int(stats.get("crashes")),
            "anrs": _as_int(stats.get("anrs")),
            "accessibility": _as_int(stats.get("accessibility")),
            "avg_latency_ms": round(_as_float(stats.get("avg_latency_ms")), 1),
        }
    if not platforms:
        for run in runs:
            entry = platforms.setdefault(
                str(run.get("platform", "unknown")).lower() or "unknown",
                {
                    "runs": 0,
                    "crashes": 0,
                    "anrs": 0,
                    "accessibility": 0,
                    "avg_latency_ms": 0.0,
                },
            )
            entry["runs"] += 1
            entry["crashes"] += _as_int(run.get("crashes"))
            entry["anrs"] += _as_int(run.get("anrs"))
            entry["accessibility"] += _as_int(run.get("accessibility_flags"))

    statuses = Counter(str(r.get("status", "unknown")) for r in runs)
    latest = max(runs, key=lambda r: str(r.get("started_at", "")), default=None)

    latencies = [_as_float(s.get("latency_ms")) for s in latency_series]
    slowest_entry = max(latency_series, key=lambda s: _as_float(s.get("latency_ms")), default=None)
    slowest = None
    if slowest_entry is not None:
        slowest = {
            "run_id": str(slowest_entry.get("run_id", "unknown")),
            "platform": str(slowest_entry.get("platform", "unknown")),
            "step_number": _as_int(slowest_entry.get("step_number")),
            "screen_after": str(slowest_entry.get("screen_after", "")),
            "latency_ms": round(_as_float(slowest_entry.get("latency_ms")), 1),
        }

    missing_labels = _as_int(a11y.get("missing_labels"), _as_int(totals.get("missing_labels")))
    tiny_targets = _as_int(a11y.get("tiny_tap_targets"), _as_int(totals.get("tiny_tap_targets")))
    other_a11y = _as_int(a11y.get("other"))
    a11y_total = _as_int(
        totals.get("accessibility_total"), missing_labels + tiny_targets + other_a11y
    )

    crashes = _as_int(totals.get("total_crashes"), sum(_as_int(r.get("crashes")) for r in runs))
    anrs = _as_int(totals.get("total_anrs"), sum(_as_int(r.get("anrs")) for r in runs))

    return {
        "source": str(payload.get("source", "unknown")),
        "generated_at": str(payload.get("generated_at", "")),
        "runs": {
            "total": _as_int(totals.get("total_runs"), len(runs)),
            "completed": _as_int(totals.get("completed_runs"), statuses.get("completed", 0)),
            "blocked": _as_int(totals.get("blocked_runs"), statuses.get("blocked", 0)),
            "findings": _as_int(totals.get("total_findings")),
            "statuses": dict(sorted(statuses.items())),
            "latest_run_id": str(latest.get("run_id")) if latest else None,
        },
        "crashes_anrs": {
            "crashes": crashes,
            "anrs": anrs,
            "total": crashes + anrs,
            "runs_with_crashes": sum(1 for r in runs if _as_int(r.get("crashes")) > 0),
            "runs_with_anrs": sum(1 for r in runs if _as_int(r.get("anrs")) > 0),
            "by_platform": {
                name: {"crashes": s["crashes"], "anrs": s["anrs"]}
                for name, s in sorted(platforms.items())
            },
        },
        "latency": {
            "avg_ms": round(
                _as_float(
                    totals.get("avg_latency_ms"),
                    sum(latencies) / len(latencies) if latencies else 0.0,
                ),
                1,
            ),
            "max_ms": round(
                _as_float(totals.get("max_latency_ms"), max(latencies) if latencies else 0.0),
                1,
            ),
            "threshold_ms": threshold,
            "samples": len(latency_series),
            "slow_steps": sum(
                1
                for s in latency_series
                if s.get("slow") or _as_float(s.get("latency_ms")) > threshold
            ),
            "slowest": slowest,
        },
        "accessibility": {
            "total": a11y_total,
            "missing_labels": missing_labels,
            "tiny_tap_targets": tiny_targets,
            "other": other_a11y,
            "by_platform": {name: s["accessibility"] for name, s in sorted(platforms.items())},
        },
        "platforms": dict(sorted(platforms.items())),
    }


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count} {singular if count == 1 else (plural or singular + 's')}"


def _mentioned_platform(question: str, snapshot: dict[str, Any]) -> str | None:
    names = list(snapshot.get("platforms", {})) or list(_KNOWN_PLATFORMS)
    for name in names:
        if re.search(rf"\b{re.escape(name)}\b", question):
            return name
    return None


def answer_question(question: str, snapshot: dict[str, Any]) -> str:
    """Answer ``question`` deterministically from a snapshot.

    A raw ``aggregate_dashboard_data`` payload is also accepted and reduced
    via :func:`build_snapshot` first. Unknown questions get the help text.
    """
    if "totals" in snapshot or "latency_series" in snapshot:
        snapshot = build_snapshot(snapshot)
    text = (question or "").strip().lower()
    if not text or any(
        phrase in text for phrase in ("help", "what can you", "capabilit", "options")
    ):
        return HELP_TEXT

    runs = _as_dict(snapshot.get("runs"))
    crashes_anrs = _as_dict(snapshot.get("crashes_anrs"))
    latency = _as_dict(snapshot.get("latency"))
    a11y = _as_dict(snapshot.get("accessibility"))
    platforms = _as_dict(snapshot.get("platforms"))
    platform = _mentioned_platform(text, snapshot)
    stats = _as_dict(platforms.get(platform)) if platform else {}

    if any(word in text for word in ("crash", "anr", "fatal", "not responding")):
        if platform:
            if not stats:
                return f"No {platform} runs in the current data, so no crashes or ANRs."
            return (
                f"On {platform}: {_plural(_as_int(stats.get('crashes')), 'crash', 'crashes')} "
                f"and {_plural(_as_int(stats.get('anrs')), 'ANR')} across "
                f"{_plural(_as_int(stats.get('runs')), 'run')}."
            )
        by_platform = _as_dict(crashes_anrs.get("by_platform"))
        detail = ", ".join(
            f"{name}: {_as_int(_as_dict(s).get('crashes'))} crashes / "
            f"{_as_int(_as_dict(s).get('anrs'))} ANRs"
            for name, s in by_platform.items()
        )
        answer = (
            f"{_plural(_as_int(crashes_anrs.get('crashes')), 'crash', 'crashes')} and "
            f"{_plural(_as_int(crashes_anrs.get('anrs')), 'ANR')} "
            f"({_plural(_as_int(crashes_anrs.get('total')), 'total')}) across "
            f"{_plural(_as_int(runs.get('total')), 'run')}; "
            f"{_plural(_as_int(crashes_anrs.get('runs_with_crashes')), 'run')} had a crash, "
            f"{_plural(_as_int(crashes_anrs.get('runs_with_anrs')), 'run')} had an ANR."
        )
        return f"{answer} By platform: {detail}." if detail else answer

    if any(
        word in text for word in ("latency", "slow", "fast", "transition", "performance", "speed")
    ):
        if platform:
            if not stats:
                return f"No {platform} runs in the current data, so no latency data."
            return (
                f"Average {platform} screen-transition latency is "
                f"{_as_float(stats.get('avg_latency_ms')):.1f} ms "
                f"(slow threshold {_as_float(latency.get('threshold_ms')):.0f} ms)."
            )
        answer = (
            f"Average screen-transition latency is {_as_float(latency.get('avg_ms')):.1f} ms, "
            f"max {_as_float(latency.get('max_ms')):.1f} ms over "
            f"{_plural(_as_int(latency.get('samples')), 'step')}; "
            f"{_plural(_as_int(latency.get('slow_steps')), 'step')} exceeded the "
            f"{_as_float(latency.get('threshold_ms')):.0f} ms slow threshold."
        )
        slowest = latency.get("slowest")
        if isinstance(slowest, dict):
            answer += (
                f" Slowest: step {_as_int(slowest.get('step_number'))} of "
                f"{slowest.get('run_id', 'unknown')} ({slowest.get('platform', 'unknown')}) "
                f"into '{slowest.get('screen_after', '')}' at "
                f"{_as_float(slowest.get('latency_ms')):.1f} ms."
            )
        return answer

    if any(word in text for word in ("accessib", "a11y", "missing label", "tap target", "label")):
        if platform:
            if not stats:
                return f"No {platform} runs in the current data, so no accessibility flags."
            return (
                f"{platform} has "
                f"{_plural(_as_int(stats.get('accessibility')), 'accessibility flag')} "
                f"out of {_as_int(a11y.get('total'))} total."
            )
        return (
            f"{_plural(_as_int(a11y.get('total')), 'accessibility flag')}: "
            f"{_plural(_as_int(a11y.get('missing_labels')), 'missing label')}, "
            f"{_plural(_as_int(a11y.get('tiny_tap_targets')), 'tiny tap target')}, "
            f"and {_as_int(a11y.get('other'))} other."
        )

    if platform or "platform" in text:
        if platform and not stats:
            return f"No {platform} runs in the current data."
        entries = {platform: stats} if platform else platforms
        if not entries:
            return "No platform data in the current dashboard payload."
        parts = [
            f"{name}: {_plural(_as_int(s.get('runs')), 'run')}, "
            f"{_plural(_as_int(s.get('crashes')), 'crash', 'crashes')}, "
            f"{_plural(_as_int(s.get('anrs')), 'ANR')}, "
            f"{_plural(_as_int(s.get('accessibility')), 'accessibility flag')}, "
            f"avg latency {_as_float(s.get('avg_latency_ms')):.1f} ms"
            for name, s in entries.items()
            for s in [_as_dict(s)]
        ]
        return "Platform breakdown — " + "; ".join(parts) + "."

    if any(
        word in text
        for word in (
            "how many",
            "count",
            "run",
            "status",
            "completed",
            "blocked",
            "finding",
            "summary",
            "overview",
            "total",
        )
    ):
        statuses = _as_dict(runs.get("statuses"))
        status_detail = (
            " (" + ", ".join(f"{name}: {count}" for name, count in statuses.items()) + ")"
            if statuses
            else ""
        )
        latest = runs.get("latest_run_id")
        latest_detail = f" Latest run: {latest}." if latest else ""
        return (
            f"{_plural(_as_int(runs.get('total')), 'run')} total: "
            f"{_as_int(runs.get('completed'))} completed, "
            f"{_as_int(runs.get('blocked'))} blocked{status_detail}, with "
            f"{_plural(_as_int(runs.get('findings')), 'finding')}, "
            f"{_plural(_as_int(crashes_anrs.get('crashes')), 'crash', 'crashes')}, and "
            f"{_plural(_as_int(crashes_anrs.get('anrs')), 'ANR')}.{latest_detail}"
        )

    return HELP_TEXT


# Injected into the served dashboard page just before </body>. Fixed
# bottom-right, talks only to the loopback-gated POST /api/chat, and renders
# answers via textContent so dashboard data cannot inject markup.
CHAT_PANEL_HTML = """
<div id="qa-chat" style="position:fixed;right:16px;bottom:16px;z-index:9999;
  width:min(340px,calc(100vw - 32px));background:#1e293b;color:#e2e8f0;
  border:1px solid #334155;border-radius:10px;padding:12px;
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  box-shadow:0 8px 24px rgba(0,0,0,.45)">
  <div style="font-weight:600;margin-bottom:8px">Ask this dashboard</div>
  <div id="qa-chat-log" style="max-height:220px;overflow-y:auto;font-size:.85rem;
    margin-bottom:8px;white-space:pre-wrap"></div>
  <form id="qa-chat-form" style="display:flex;gap:6px">
    <input id="qa-chat-input" type="text" autocomplete="off"
      placeholder="e.g. How many crashes?"
      style="flex:1;min-width:0;background:#0f172a;color:#e2e8f0;
      border:1px solid #334155;border-radius:6px;padding:6px 8px">
    <button type="submit" style="background:#38bdf8;color:#0f172a;border:0;
      border-radius:6px;padding:6px 12px;font-weight:600;cursor:pointer">Ask</button>
  </form>
</div>
<script>
(function () {
  var form = document.getElementById('qa-chat-form');
  var input = document.getElementById('qa-chat-input');
  var log = document.getElementById('qa-chat-log');
  function addLine(text) {
    var div = document.createElement('div');
    div.textContent = text;
    div.style.marginBottom = '6px';
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }
  form.addEventListener('submit', function (event) {
    event.preventDefault();
    var question = input.value.trim();
    if (!question) { return; }
    input.value = '';
    addLine('You: ' + question);
    fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({question: question})
    }).then(function (resp) {
      return resp.json().then(function (data) {
        if (!resp.ok) { throw new Error(data.error || ('HTTP ' + resp.status)); }
        return data;
      });
    }).then(function (data) {
      addLine(data.answer);
    }).catch(function (err) {
      addLine('Chat unavailable: ' + err.message);
    });
  });
})();
</script>
"""
