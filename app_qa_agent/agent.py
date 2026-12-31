"""Agentic mobile QA runner combining drivers, guardrails, checks, and LLM planning."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from app_qa_agent.checks import HealthChecker
from app_qa_agent.drivers import AppDriver
from app_qa_agent.guardrails import SafetyGuardrails
from app_qa_agent.llm import LLMProvider
from app_qa_agent.models import (
    Action,
    ActionType,
    Finding,
    ScreenState,
    Severity,
    StepRecord,
    TestRunReport,
    UIElement,
)


class QAAgent:
    """Executes an autonomous, guardrailed QA journey against a mobile app."""

    def __init__(
        self,
        driver: AppDriver,
        llm: LLMProvider,
        guardrails: SafetyGuardrails,
        checker: HealthChecker | None = None,
        probe_edge_cases: bool = True,
    ) -> None:
        self.driver = driver
        self.llm = llm
        self.guardrails = guardrails
        self.checker = checker or HealthChecker(platform=driver.get_device_info().platform)
        self.probe_edge_cases = probe_edge_cases

    def run(self, app_id: str, goal: str) -> TestRunReport:
        """Launch the app, run the bounded QA loop, and return a structured report."""
        run_id = uuid.uuid4().hex[:12]
        started_dt = datetime.now(timezone.utc)
        start_mono = time.monotonic()

        bundle_decision = self.guardrails.check_bundle_allowed(app_id)
        if not bundle_decision.allowed:
            finished_dt = datetime.now(timezone.utc)
            return TestRunReport(
                run_id=run_id,
                goal=goal,
                status="blocked",
                device=self.driver.get_device_info(),
                started_at=started_dt.isoformat(timespec="seconds"),
                finished_at=finished_dt.isoformat(timespec="seconds"),
                duration_seconds=time.monotonic() - start_mono,
                total_steps=0,
                provider_name=self.llm.name,
                summary=bundle_decision.reason,
                triage_notes="Run aborted before launch by bundle allowlist guardrail.",
            )

        self.checker.reset()
        self.guardrails.start_clock()

        steps: list[StepRecord] = []
        findings: list[Finding] = []
        crash_logs: list[str] = []
        repro_steps: list[str] = [f"Launch app '{app_id}'"]
        status = "completed"

        current_state = self.driver.launch_app(app_id)
        initial_findings, initial_crashes = self.checker.run_all(
            current_state, step_number=0, last_action=None, repro_steps=repro_steps
        )
        findings.extend(initial_findings)
        crash_logs.extend(initial_crashes)

        for step_number in range(1, self.guardrails.config.max_steps + 1):
            limit_decision = self.guardrails.check_limits(step_number)
            if not limit_decision.allowed:
                status = "limit_reached"
                break

            action = self.llm.plan_next_action(
                goal=goal,
                screen=current_state,
                history=steps,
                step_number=step_number,
                max_steps=self.guardrails.config.max_steps,
                probe_edge_cases=self.probe_edge_cases,
            )

            if action.action_type == ActionType.DONE:
                steps.append(
                    StepRecord(
                        step_number=step_number,
                        screen_before=current_state.screen_name,
                        screen_after=current_state.screen_name,
                        action=action,
                        allowed=True,
                        screenshot_path=current_state.screenshot_path,
                    )
                )
                break

            target_el = self._find_target_element(current_state, action)
            guardrail_decision = self.guardrails.check_action(action, target_element=target_el)
            if not guardrail_decision.allowed:
                finding = Finding(
                    title=f"Safety guardrail blocked action: {action.describe()}",
                    category="guardrail_block",
                    severity=Severity.INFO,
                    description=guardrail_decision.reason,
                    screen_name=current_state.screen_name,
                    step_number=step_number,
                    repro_steps=list(repro_steps),
                    screenshot_path=current_state.screenshot_path,
                    metadata={"rule": guardrail_decision.rule},
                )
                findings.append(finding)
                steps.append(
                    StepRecord(
                        step_number=step_number,
                        screen_before=current_state.screen_name,
                        screen_after=current_state.screen_name,
                        action=action,
                        allowed=False,
                        blocked_reason=guardrail_decision.reason,
                        screenshot_path=current_state.screenshot_path,
                        findings_count=1,
                    )
                )
                continue

            repro_steps.append(f"Step {step_number}: {action.describe()}")
            screen_before = current_state.screen_name
            try:
                next_state = self.driver.perform_action(action)
                error_msg = None
            except Exception as exc:
                next_state = current_state
                error_msg = str(exc)
                findings.append(
                    Finding(
                        title=f"Action execution error on {screen_before}",
                        category="driver_error",
                        severity=Severity.HIGH,
                        description=f"Failed to execute {action.describe()}: {exc}",
                        screen_name=screen_before,
                        step_number=step_number,
                        repro_steps=list(repro_steps),
                        screenshot_path=current_state.screenshot_path,
                    )
                )

            step_findings, step_crashes = self.checker.run_all(
                next_state,
                step_number=step_number,
                last_action=action,
                repro_steps=repro_steps,
            )
            findings.extend(step_findings)
            crash_logs.extend(step_crashes)

            steps.append(
                StepRecord(
                    step_number=step_number,
                    screen_before=screen_before,
                    screen_after=next_state.screen_name,
                    action=action,
                    allowed=True,
                    transition_latency_ms=next_state.transition_latency_ms,
                    screenshot_path=next_state.screenshot_path,
                    findings_count=len(step_findings),
                    error=error_msg,
                    hierarchy_raw=next_state.hierarchy_raw,
                    hierarchy_format=next_state.hierarchy_format,
                )
            )
            current_state = next_state

        finished_dt = datetime.now(timezone.utc)
        triage_notes = self.llm.triage_findings(goal=goal, findings=findings)
        defect_count = sum(1 for f in findings if f.severity != Severity.INFO)
        summary = (
            f"Completed {len(steps)} step(s) on '{app_id}' with "
            f"{len(findings)} total finding(s) ({defect_count} defect(s), "
            f"{len(crash_logs)} crash/ANR log signature(s))."
        )

        return TestRunReport(
            run_id=run_id,
            goal=goal,
            status=status,
            device=self.driver.get_device_info(),
            started_at=started_dt.isoformat(timespec="seconds"),
            finished_at=finished_dt.isoformat(timespec="seconds"),
            duration_seconds=time.monotonic() - start_mono,
            total_steps=len(steps),
            provider_name=self.llm.name,
            steps=steps,
            findings=findings,
            crash_logs=crash_logs,
            summary=summary,
            triage_notes=triage_notes,
        )

    @staticmethod
    def _find_target_element(state: ScreenState, action: Action) -> UIElement | None:
        if action.target_id:
            for el in state.elements:
                if el.element_id == action.target_id:
                    return el
        if action.target_label:
            needle = action.target_label.lower()
            for el in state.elements:
                if needle in el.label.lower():
                    return el
        return None
