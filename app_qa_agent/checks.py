"""Deterministic mobile app health checks."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app_qa_agent.models import Action, ActionType, Finding, ScreenState, Severity, UIElement

CRASH_PATTERNS: list[tuple[str, Severity, re.Pattern[str]]] = [
    (
        "fatal_exception",
        Severity.CRITICAL,
        re.compile(r"FATAL EXCEPTION|AndroidRuntime.*Exception", re.I),
    ),
    (
        "anr",
        Severity.CRITICAL,
        re.compile(r"\bANR in\b|Application Not Responding|Input dispatching timed out", re.I),
    ),
    (
        "native_crash",
        Severity.CRITICAL,
        re.compile(r"\b(SIGSEGV|SIGABRT|EXC_BAD_ACCESS|EXC_CRASH)\b", re.I),
    ),
    (
        "ios_exception",
        Severity.CRITICAL,
        re.compile(
            r"NSInternalInconsistencyException|Terminating app due to uncaught exception", re.I
        ),
    ),
    (
        "unhandled_error",
        Severity.HIGH,
        re.compile(r"Unhandled JS Exception|Fatal error:|AssertionError:", re.I),
    ),
]

INTERACTIVE_CLASS_HINTS = (
    "button",
    "imagebutton",
    "edittext",
    "textfield",
    "securetextfield",
    "switch",
    "checkbox",
    "radiobutton",
    "tab",
    "menuitem",
)


class HealthChecker:
    """Runs deterministic QA checks on each captured screen state."""

    def __init__(
        self,
        platform: str = "android",
        latency_threshold_ms: float = 2000.0,
        frozen_screen_threshold: int = 3,
        min_tap_target_px: int | None = None,
        screenshot_dir: Path | None = None,
    ) -> None:
        self.platform = platform.lower()
        self.latency_threshold_ms = latency_threshold_ms
        self.frozen_screen_threshold = max(2, frozen_screen_threshold)
        self.min_tap_target_px = (
            min_tap_target_px
            if min_tap_target_px is not None
            else (44 if self.platform == "ios" else 48)
        )
        self.screenshot_dir = screenshot_dir
        self._last_screen_hash: str | None = None
        self._same_screen_streak: int = 0
        self._seen_log_hashes: set[str] = set()
        self._reported_a11y_keys: set[str] = set()

    def reset(self) -> None:
        """Reset per-run state."""
        self._last_screen_hash = None
        self._same_screen_streak = 0
        self._seen_log_hashes.clear()
        self._reported_a11y_keys.clear()

    def save_screenshot(self, state: ScreenState, step_number: int) -> str | None:
        """Persist screenshot bytes to disk when available and return relative path."""
        if not state.screenshot_bytes or self.screenshot_dir is None:
            return state.screenshot_path
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", state.screen_name).strip("_") or "screen"
        filename = f"step_{step_number:02d}_{safe_name}.png"
        full_path = self.screenshot_dir / filename
        full_path.write_bytes(state.screenshot_bytes)
        rel_path = (
            f"screenshots/{filename}"
            if self.screenshot_dir.name == "screenshots"
            else str(full_path)
        )
        state.screenshot_path = rel_path
        return rel_path

    def check_crashes_and_anrs(
        self,
        state: ScreenState,
        step_number: int,
        repro_steps: list[str],
    ) -> tuple[list[Finding], list[str]]:
        """Inspect device logs for crash and ANR signatures."""
        findings: list[Finding] = []
        matched_logs: list[str] = []

        for line in state.logs:
            line_hash = hashlib.sha1(line.encode("utf-8", errors="ignore")).hexdigest()
            if line_hash in self._seen_log_hashes:
                continue
            for kind, severity, pattern in CRASH_PATTERNS:
                if pattern.search(line):
                    self._seen_log_hashes.add(line_hash)
                    matched_logs.append(line)
                    category = "anr" if kind == "anr" else "crash"
                    title = (
                        f"ANR detected on {state.screen_name}"
                        if category == "anr"
                        else f"Crash signature ({kind}) detected on {state.screen_name}"
                    )
                    findings.append(
                        Finding(
                            title=title,
                            category=category,
                            severity=severity,
                            description=(
                                f"Device log matched '{kind}' pattern during step {step_number}."
                            ),
                            screen_name=state.screen_name,
                            step_number=step_number,
                            repro_steps=list(repro_steps),
                            log_excerpt=line[:500],
                            screenshot_path=state.screenshot_path,
                            metadata={"signature": kind},
                        )
                    )
                    break
        return findings, matched_logs

    def check_latency(
        self,
        state: ScreenState,
        step_number: int,
        repro_steps: list[str],
    ) -> list[Finding]:
        """Flag screen transitions exceeding the latency threshold."""
        if state.transition_latency_ms <= self.latency_threshold_ms:
            return []
        severity = (
            Severity.HIGH
            if state.transition_latency_ms >= self.latency_threshold_ms * 2
            else Severity.MEDIUM
        )
        return [
            Finding(
                title=(
                    f"Slow transition to {state.screen_name} ({state.transition_latency_ms:.0f} ms)"
                ),
                category="latency",
                severity=severity,
                description=(
                    f"Screen transition took {state.transition_latency_ms:.0f} ms, "
                    f"exceeding the {self.latency_threshold_ms:.0f} ms threshold."
                ),
                screen_name=state.screen_name,
                step_number=step_number,
                repro_steps=list(repro_steps),
                screenshot_path=state.screenshot_path,
                metadata={
                    "latency_ms": round(state.transition_latency_ms, 2),
                    "threshold_ms": self.latency_threshold_ms,
                },
            )
        ]

    def check_frozen_screen(
        self,
        state: ScreenState,
        step_number: int,
        last_action: Action | None,
        repro_steps: list[str],
    ) -> list[Finding]:
        """Detect stuck/frozen UI when consecutive interactive actions produce no UI change."""
        screen_hash = hashlib.sha256(
            f"{state.screen_name}|{state.hierarchy_raw}".encode("utf-8", errors="ignore")
        ).hexdigest()

        passive = last_action is None or last_action.action_type in {
            ActionType.WAIT,
            ActionType.DONE,
        }
        if passive:
            self._last_screen_hash = screen_hash
            return []

        if screen_hash == self._last_screen_hash:
            self._same_screen_streak += 1
        else:
            self._last_screen_hash = screen_hash
            self._same_screen_streak = 1

        if self._same_screen_streak == self.frozen_screen_threshold:
            return [
                Finding(
                    title=f"Possible frozen/stuck screen on {state.screen_name}",
                    category="frozen_screen",
                    severity=Severity.HIGH,
                    description=(
                        f"UI hierarchy remained unchanged across "
                        f"{self._same_screen_streak} consecutive active steps."
                    ),
                    screen_name=state.screen_name,
                    step_number=step_number,
                    repro_steps=list(repro_steps),
                    screenshot_path=state.screenshot_path,
                    metadata={"unchanged_streak": self._same_screen_streak},
                )
            ]
        return []

    def check_accessibility(
        self,
        state: ScreenState,
        step_number: int,
        repro_steps: list[str],
    ) -> list[Finding]:
        """Check interactive elements for missing labels/descriptions and tiny tap targets."""
        findings: list[Finding] = []
        for el in state.elements:
            if not self._is_interactive(el):
                continue

            # Missing accessible label / content description
            has_label = bool(el.text.strip() or el.content_desc.strip())
            if not has_label:
                key = f"missing_label|{state.screen_name}|{el.element_id}|{el.resource_id}"
                if key not in self._reported_a11y_keys:
                    self._reported_a11y_keys.add(key)
                    findings.append(
                        Finding(
                            title=(
                                f"Missing accessibility label on {el.class_name} "
                                f"({state.screen_name})"
                            ),
                            category="accessibility",
                            severity=Severity.MEDIUM,
                            description=(
                                f"Interactive element '{el.resource_id or el.element_id}' "
                                "has neither visible text nor a content description."
                            ),
                            screen_name=state.screen_name,
                            step_number=step_number,
                            repro_steps=list(repro_steps),
                            screenshot_path=state.screenshot_path,
                            metadata={"issue": "missing_label", "element_id": el.element_id},
                        )
                    )

            # Tiny tap target
            if el.bounds is not None:
                if (
                    el.bounds.width > 0
                    and el.bounds.height > 0
                    and (
                        el.bounds.width < self.min_tap_target_px
                        or el.bounds.height < self.min_tap_target_px
                    )
                ):
                    key = f"tiny_target|{state.screen_name}|{el.element_id}|{el.resource_id}"
                    if key not in self._reported_a11y_keys:
                        self._reported_a11y_keys.add(key)
                        findings.append(
                            Finding(
                                title=(
                                    f"Small tap target ({el.bounds.width}x{el.bounds.height}) "
                                    f"on {state.screen_name}"
                                ),
                                category="accessibility",
                                severity=Severity.LOW,
                                description=(
                                    f"Interactive element '{el.label}' is "
                                    f"{el.bounds.width}x{el.bounds.height}, below the "
                                    f"recommended {self.min_tap_target_px}x"
                                    f"{self.min_tap_target_px} minimum."
                                ),
                                screen_name=state.screen_name,
                                step_number=step_number,
                                repro_steps=list(repro_steps),
                                screenshot_path=state.screenshot_path,
                                metadata={
                                    "issue": "tiny_tap_target",
                                    "element_id": el.element_id,
                                    "width": el.bounds.width,
                                    "height": el.bounds.height,
                                    "min_required": self.min_tap_target_px,
                                },
                            )
                        )
        return findings

    def run_all(
        self,
        state: ScreenState,
        step_number: int,
        last_action: Action | None,
        repro_steps: list[str],
    ) -> tuple[list[Finding], list[str]]:
        """Run all deterministic health checks and save screenshot if configured."""
        self.save_screenshot(state, step_number)
        findings: list[Finding] = []
        crash_findings, crash_logs = self.check_crashes_and_anrs(state, step_number, repro_steps)
        findings.extend(crash_findings)
        findings.extend(self.check_latency(state, step_number, repro_steps))
        findings.extend(self.check_frozen_screen(state, step_number, last_action, repro_steps))
        findings.extend(self.check_accessibility(state, step_number, repro_steps))
        return findings, crash_logs

    @staticmethod
    def _is_interactive(element: UIElement) -> bool:
        if not element.enabled:
            return False
        if element.clickable or element.editable:
            return True
        cls_lower = element.class_name.lower()
        return any(hint in cls_lower for hint in INTERACTIVE_CLASS_HINTS)
