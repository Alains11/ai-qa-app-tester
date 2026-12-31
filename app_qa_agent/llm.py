"""Local-first LLM provider abstraction (Ollama + deterministic Mock mode)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any

from app_qa_agent.models import Action, ActionType, Finding, ScreenState, StepRecord

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from plain text or a fenced Markdown block."""
    text = raw_text.strip()
    if not text:
        raise ValueError("LLM response was empty.")

    fence_match = _JSON_BLOCK_RE.search(text)
    if fence_match:
        return json.loads(fence_match.group(1))

    if text.startswith("{"):
        return json.loads(text)

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])

    raise ValueError(f"Could not locate JSON object in LLM response: {text[:160]!r}")


def parse_action_response(raw_text: str) -> Action:
    """Parse and validate an Action object from an LLM JSON response."""
    data = extract_json_object(raw_text)
    action_raw = str(data.get("action_type") or data.get("action") or "").strip().lower()
    if not action_raw:
        raise ValueError(f"Missing 'action_type' in LLM response: {data}")
    try:
        action_type = ActionType(action_raw)
    except ValueError as exc:
        raise ValueError(f"Unsupported action_type '{action_raw}'.") from exc

    return Action(
        action_type=action_type,
        target_id=data.get("target_id"),
        target_label=data.get("target_label"),
        value=data.get("value"),
        direction=data.get("direction"),
        rationale=str(data.get("rationale", "")),
        is_edge_case=bool(data.get("is_edge_case", False)),
    )


class LLMProvider(ABC):
    """Abstract provider for planning actions and triaging QA findings."""

    name: str = "llm"

    @abstractmethod
    def plan_next_action(
        self,
        goal: str,
        screen: ScreenState,
        history: list[StepRecord],
        step_number: int,
        max_steps: int,
        probe_edge_cases: bool = True,
    ) -> Action:
        """Choose the next QA action based on goal, screen hierarchy, and history."""

    @abstractmethod
    def triage_findings(
        self,
        goal: str,
        findings: list[Finding],
    ) -> str:
        """Produce a concise triage summary prioritizing detected findings."""


class OllamaProvider(LLMProvider):
    """Local-first LLM provider talking to a running Ollama HTTP server."""

    def __init__(
        self,
        model: str = "llama3.1",
        base_url: str = "http://localhost:11434",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.name = f"ollama:{model}"

    def _generate(self, prompt: str) -> str:
        payload = json.dumps(
            {
                "model": self.model,
                "prompt": prompt,
                "stream": False,
                "format": "json",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Failed to reach Ollama at {self.base_url}: {exc}. "
                "Start Ollama locally or pass --provider mock."
            ) from exc
        return str(body.get("response", ""))

    def plan_next_action(
        self,
        goal: str,
        screen: ScreenState,
        history: list[StepRecord],
        step_number: int,
        max_steps: int,
        probe_edge_cases: bool = True,
    ) -> Action:
        recent_history = [
            f"{s.step_number}. {s.action.describe()} ({s.screen_before} -> {s.screen_after})"
            for s in history[-6:]
        ]
        prompt = (
            "You are an autonomous mobile QA agent.\n"
            f"Goal: {goal}\n"
            f"Step: {step_number}/{max_steps}\n"
            f"Current screen: {screen.screen_name} (orientation={screen.orientation})\n"
            f"Probe edge cases: {probe_edge_cases}\n"
            f"Elements: {json.dumps(screen.summarize_elements())}\n"
            f"Recent history: {json.dumps(recent_history)}\n\n"
            "Respond with ONLY a JSON object using keys: "
            "action_type (tap|input|swipe|back|rotate|wait|done), "
            "target_id (optional), target_label (optional), value (optional), "
            "direction (optional), rationale, is_edge_case (bool)."
        )
        raw = self._generate(prompt)
        return parse_action_response(raw)

    def triage_findings(
        self,
        goal: str,
        findings: list[Finding],
    ) -> str:
        if not findings:
            return f"No defects detected while verifying goal: {goal}."
        payload = [
            {
                "title": f.title,
                "category": f.category,
                "severity": f.severity.value,
                "screen": f.screen_name,
            }
            for f in findings
        ]
        prompt = (
            "Summarize and prioritize these mobile QA findings in 3-5 concise bullets.\n"
            f"Goal: {goal}\n"
            f"Findings: {json.dumps(payload)}\n"
            'Respond with JSON: {"triage_notes": "..."}'
        )
        try:
            raw = self._generate(prompt)
            data = extract_json_object(raw)
            return str(data.get("triage_notes", "")).strip() or "Findings prioritized by severity."
        except Exception:
            return (
                "Findings triaged by deterministic severity ordering (Ollama summary unavailable)."
            )


class MockLLMProvider(LLMProvider):
    """Deterministic local planner for CI and offline testing without Ollama."""

    name = "mock"

    def plan_next_action(
        self,
        goal: str,
        screen: ScreenState,
        history: list[StepRecord],
        step_number: int,
        max_steps: int,
        probe_edge_cases: bool = True,
    ) -> Action:
        visited_actions: set[tuple[str, ActionType, str | None, str | None]] = {
            (s.screen_before, s.action.action_type, s.action.target_id, s.action.value)
            for s in history
        }

        # 1. Input fields: probe an invalid input edge case first if enabled, then valid data.
        editable_elements = [el for el in screen.elements if el.editable]
        for el in editable_elements:
            if probe_edge_cases:
                invalid_value = "invalid-@@@" if "email" in el.resource_id.lower() else ""
                key: tuple[str, ActionType, str | None, str | None] = (
                    screen.screen_name,
                    ActionType.INPUT,
                    el.element_id,
                    invalid_value,
                )
                if key not in visited_actions:
                    return Action(
                        action_type=ActionType.INPUT,
                        target_id=el.element_id,
                        target_label=el.label,
                        value=invalid_value,
                        rationale=f"Probe invalid/empty input edge case on '{el.label}'.",
                        is_edge_case=True,
                    )
            valid_value = (
                "qa.tester@example.com" if "email" in el.resource_id.lower() else "ValidPass123!"
            )
            key = (
                screen.screen_name,
                ActionType.INPUT,
                el.element_id,
                valid_value,
            )
            if key not in visited_actions:
                return Action(
                    action_type=ActionType.INPUT,
                    target_id=el.element_id,
                    target_label=el.label,
                    value=valid_value,
                    rationale=f"Enter valid test data into '{el.label}' for goal '{goal}'.",
                )

        # 2. Explore clickable elements not yet tried on this screen (skip obvious help loops last).
        clickable_elements = [el for el in screen.elements if el.clickable and not el.editable]
        for el in clickable_elements:
            key = (
                screen.screen_name,
                ActionType.TAP,
                el.element_id,
                None,
            )
            if key not in visited_actions:
                return Action(
                    action_type=ActionType.TAP,
                    target_id=el.element_id,
                    target_label=el.label,
                    rationale=f"Navigate via '{el.label}' to progress QA exploration.",
                )

        # 3. Probe orientation rotation and back navigation as edge cases.
        if probe_edge_cases:
            rot_key = (screen.screen_name, ActionType.ROTATE, None, None)
            if rot_key not in visited_actions and step_number < max_steps:
                return Action(
                    action_type=ActionType.ROTATE,
                    rationale="Probe layout stability under screen rotation.",
                    is_edge_case=True,
                )
            back_key = (screen.screen_name, ActionType.BACK, None, None)
            if back_key not in visited_actions and len(history) > 1 and step_number < max_steps:
                return Action(
                    action_type=ActionType.BACK,
                    rationale="Verify back navigation recovers cleanly.",
                    is_edge_case=True,
                )

        return Action(
            action_type=ActionType.DONE,
            rationale="All reachable UI elements and edge cases on current flow explored.",
        )

    def triage_findings(
        self,
        goal: str,
        findings: list[Finding],
    ) -> str:
        if not findings:
            return f"Run passed with zero findings for goal: {goal}."
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        ranked = sorted(findings, key=lambda f: order.get(f.severity.value, 9))
        top = ranked[0]
        return (
            f"Triaged {len(findings)} finding(s). Highest priority is "
            f"[{top.severity.value.upper()}] {top.title} on screen '{top.screen_name}'."
        )
