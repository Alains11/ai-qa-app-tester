"""Shared data models for mobile/native app QA runs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ActionType(str, Enum):
    """Supported actions the QA agent can perform on a device."""

    TAP = "tap"
    INPUT = "input"
    SWIPE = "swipe"
    BACK = "back"
    ROTATE = "rotate"
    WAIT = "wait"
    DONE = "done"


class Severity(str, Enum):
    """Bug/finding severity levels."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass(frozen=True)
class Bounds:
    """Bounding box for a UI element in screen pixels."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    def to_dict(self) -> dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
        }


@dataclass
class UIElement:
    """Normalized representation of a UI node from Android XML or iOS JSON/XML."""

    element_id: str
    class_name: str
    text: str = ""
    content_desc: str = ""
    resource_id: str = ""
    clickable: bool = False
    enabled: bool = True
    editable: bool = False
    focusable: bool = False
    bounds: Bounds | None = None

    @property
    def label(self) -> str:
        """Best human-readable label available for this element."""
        return (self.text or self.content_desc or self.resource_id or self.class_name).strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "element_id": self.element_id,
            "class_name": self.class_name,
            "text": self.text,
            "content_desc": self.content_desc,
            "resource_id": self.resource_id,
            "clickable": self.clickable,
            "enabled": self.enabled,
            "editable": self.editable,
            "focusable": self.focusable,
            "bounds": self.bounds.to_dict() if self.bounds else None,
        }


@dataclass
class DeviceInfo:
    """Metadata describing the target device or simulator."""

    platform: str
    device_id: str
    os_version: str
    model: str
    app_id: str
    driver_name: str
    orientation: str = "portrait"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScreenState:
    """Snapshot of the app screen after launch or an action."""

    screen_name: str
    hierarchy_raw: str
    hierarchy_format: str = "xml"
    elements: list[UIElement] = field(default_factory=list)
    transition_latency_ms: float = 0.0
    screenshot_bytes: bytes = b""
    screenshot_path: str | None = None
    logs: list[str] = field(default_factory=list)
    orientation: str = "portrait"
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def summarize_elements(self, max_items: int = 40) -> list[dict[str, Any]]:
        """Compact summary passed into LLM prompts."""
        items: list[dict[str, Any]] = []
        for el in self.elements[:max_items]:
            entry: dict[str, Any] = {
                "id": el.element_id,
                "class": el.class_name,
                "clickable": el.clickable,
                "editable": el.editable,
            }
            if el.text:
                entry["text"] = el.text
            if el.content_desc:
                entry["content_desc"] = el.content_desc
            if el.resource_id:
                entry["resource_id"] = el.resource_id
            if el.bounds:
                entry["size"] = f"{el.bounds.width}x{el.bounds.height}"
            items.append(entry)
        return items


@dataclass
class Action:
    """A single agent action targeting the app under test."""

    action_type: ActionType
    target_id: str | None = None
    target_label: str | None = None
    value: str | None = None
    direction: str | None = None
    rationale: str = ""
    is_edge_case: bool = False

    def describe(self) -> str:
        """Concise human-readable description for logs and repro steps."""
        parts = [self.action_type.value]
        if self.target_label:
            parts.append(f"'{self.target_label}'")
        elif self.target_id:
            parts.append(f"[{self.target_id}]")
        if self.value is not None:
            parts.append(f"with value {self.value!r}")
        if self.direction:
            parts.append(f"({self.direction})")
        return " ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_type": self.action_type.value,
            "target_id": self.target_id,
            "target_label": self.target_label,
            "value": self.value,
            "direction": self.direction,
            "rationale": self.rationale,
            "is_edge_case": self.is_edge_case,
        }


@dataclass
class Finding:
    """A detected bug, crash, latency issue, freeze, or accessibility defect."""

    title: str
    category: str
    severity: Severity
    description: str
    screen_name: str
    step_number: int
    repro_steps: list[str] = field(default_factory=list)
    log_excerpt: str | None = None
    screenshot_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "category": self.category,
            "severity": self.severity.value,
            "description": self.description,
            "screen_name": self.screen_name,
            "step_number": self.step_number,
            "repro_steps": self.repro_steps,
            "log_excerpt": self.log_excerpt,
            "screenshot_path": self.screenshot_path,
            "metadata": self.metadata,
        }


@dataclass
class StepRecord:
    """Audit record of a single executed or blocked step."""

    step_number: int
    screen_before: str
    screen_after: str
    action: Action
    allowed: bool = True
    blocked_reason: str | None = None
    transition_latency_ms: float = 0.0
    screenshot_path: str | None = None
    findings_count: int = 0
    error: str | None = None
    hierarchy_raw: str | None = None
    hierarchy_format: str = "xml"

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_number": self.step_number,
            "screen_before": self.screen_before,
            "screen_after": self.screen_after,
            "action": self.action.to_dict(),
            "allowed": self.allowed,
            "blocked_reason": self.blocked_reason,
            "transition_latency_ms": round(self.transition_latency_ms, 2),
            "screenshot_path": self.screenshot_path,
            "findings_count": self.findings_count,
            "error": self.error,
            "hierarchy_raw": self.hierarchy_raw,
            "hierarchy_format": self.hierarchy_format,
        }


@dataclass
class TestRunReport:
    """Final structured report produced by a QA run."""

    run_id: str
    goal: str
    status: str
    device: DeviceInfo
    started_at: str
    finished_at: str
    duration_seconds: float
    total_steps: int
    provider_name: str
    steps: list[StepRecord] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    crash_logs: list[str] = field(default_factory=list)
    summary: str = ""
    triage_notes: str = ""

    def severity_counts(self) -> dict[str, int]:
        counts = {level.value: 0 for level in Severity}
        for finding in self.findings:
            counts[finding.severity.value] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "goal": self.goal,
            "status": self.status,
            "device": self.device.to_dict(),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 3),
            "total_steps": self.total_steps,
            "provider_name": self.provider_name,
            "severity_counts": self.severity_counts(),
            "summary": self.summary,
            "triage_notes": self.triage_notes,
            "findings": [f.to_dict() for f in self.findings],
            "crash_logs": self.crash_logs,
            "steps": [s.to_dict() for s in self.steps],
        }
