"""Safety and guardrail layer for autonomous mobile QA runs."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from app_qa_agent.models import Action, ActionType, UIElement

DESTRUCTIVE_PATTERNS: dict[str, re.Pattern[str]] = {
    "account_deletion": re.compile(
        r"\b(delete\s+account|close\s+account|deactivate\s+account|remove\s+account"
        r"|erase\s+all\s+data|factory\s+reset|permanently\s+delete)\b",
        re.IGNORECASE,
    ),
    "payment_or_purchase": re.compile(
        r"\b(buy\s+now|purchase|place\s+order|complete\s+payment|pay\s+now|checkout"
        r"|in[- ]app\s+purchase|subscribe\s+now|confirm\s+payment|charge\s+card"
        r"|upgrade\s+plan\s+and\s+pay|wire\s+transfer|send\s+money)\b",
        re.IGNORECASE,
    ),
    "external_message": re.compile(
        r"\b(send\s+email|send\s+sms|send\s+message|post\s+publicly|publish\s+post"
        r"|share\s+to\s+contacts|tweet|broadcast\s+message)\b",
        re.IGNORECASE,
    ),
}


@dataclass
class GuardrailConfig:
    """Configuration controlling allowed apps, run limits, and risky actions."""

    allowed_bundles: set[str] = field(default_factory=set)
    max_steps: int = 15
    max_duration_seconds: float = 180.0
    allow_destructive: bool = False
    extra_blocked_patterns: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GuardrailDecision:
    """Result of evaluating a guardrail check."""

    allowed: bool
    reason: str = ""
    rule: str = ""


class SafetyGuardrails:
    """Enforces bundle allowlists, execution budgets, and destructive-action blocks."""

    def __init__(self, config: GuardrailConfig) -> None:
        self.config = config
        self._compiled_patterns: dict[str, re.Pattern[str]] = dict(DESTRUCTIVE_PATTERNS)
        for name, pattern in config.extra_blocked_patterns.items():
            self._compiled_patterns[name] = re.compile(pattern, re.IGNORECASE)
        self._started_at: float | None = None

    def start_clock(self) -> None:
        """Start tracking elapsed wall-clock run time."""
        self._started_at = time.monotonic()

    def elapsed_seconds(self) -> float:
        if self._started_at is None:
            return 0.0
        return time.monotonic() - self._started_at

    def check_bundle_allowed(self, app_id: str) -> GuardrailDecision:
        """Verify that the target package/bundle ID is explicitly allowlisted."""
        normalized = app_id.strip()
        if not normalized:
            return GuardrailDecision(
                allowed=False,
                rule="bundle_allowlist",
                reason="App bundle/package ID must not be empty.",
            )
        if not self.config.allowed_bundles:
            return GuardrailDecision(
                allowed=False,
                rule="bundle_allowlist",
                reason=(
                    "No allowed app bundles configured. Explicitly allowlist "
                    f"'{normalized}' before running."
                ),
            )
        if normalized not in self.config.allowed_bundles:
            allowed_list = ", ".join(sorted(self.config.allowed_bundles))
            return GuardrailDecision(
                allowed=False,
                rule="bundle_allowlist",
                reason=(
                    f"App bundle '{normalized}' is not in the allowlist "
                    f"[{allowed_list}]."
                ),
            )
        return GuardrailDecision(allowed=True)

    def check_limits(self, step_number: int) -> GuardrailDecision:
        """Ensure step count and wall-clock runtime remain within configured limits."""
        if step_number > self.config.max_steps:
            return GuardrailDecision(
                allowed=False,
                rule="max_steps",
                reason=(
                    f"Step limit reached ({step_number - 1}/{self.config.max_steps})."
                ),
            )
        elapsed = self.elapsed_seconds()
        if self.config.max_duration_seconds > 0 and elapsed >= self.config.max_duration_seconds:
            return GuardrailDecision(
                allowed=False,
                rule="max_duration",
                reason=(
                    f"Time limit reached ({elapsed:.1f}s/"
                    f"{self.config.max_duration_seconds:.1f}s)."
                ),
            )
        return GuardrailDecision(allowed=True)

    def check_action(
        self,
        action: Action,
        target_element: UIElement | None = None,
    ) -> GuardrailDecision:
        """Block destructive actions unless explicitly enabled via allow_destructive."""
        if self.config.allow_destructive:
            return GuardrailDecision(allowed=True)

        if action.action_type in {ActionType.WAIT, ActionType.DONE, ActionType.BACK, ActionType.ROTATE}:
            return GuardrailDecision(allowed=True)

        # Combine every relevant label/text source so indirect destructive clicks are caught.
        candidates = [
            action.target_label or "",
            action.rationale or "",
            action.value or "",
        ]
        if target_element is not None:
            candidates.extend(
                [
                    target_element.text,
                    target_element.content_desc,
                    target_element.resource_id,
                ]
            )
        combined = " | ".join(part for part in candidates if part)

        for rule_name, pattern in self._compiled_patterns.items():
            match = pattern.search(combined)
            if match:
                return GuardrailDecision(
                    allowed=False,
                    rule=f"destructive_action:{rule_name}",
                    reason=(
                        f"Blocked potentially destructive action matching "
                        f"'{match.group(0)}' ({rule_name}). Pass --allow-destructive "
                        "to override."
                    ),
                )
        return GuardrailDecision(allowed=True)
