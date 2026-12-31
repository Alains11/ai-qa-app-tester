"""Regression trigger intake: consume Operate traces, never run in parallel.

An Operate-pillar trace (e.g. a deploy or release event from a sibling
repo) is the trigger to run a regression QA pass. The intake decides, for
each consumed trace, exactly one of:

- ``run_now`` -- an Operate trace arrived and no regression is active;
  the caller should start one (the intake marks it active).
- ``skip_duplicate_active`` -- a regression is already active, so this
  trigger is skipped rather than run in parallel with it.
- ``ignore_non_operate`` -- the trace is from the verify/govern pillar,
  so it is not a regression trigger at all.

The caller reports completion with :meth:`RegressionTriggerIntake.complete`,
which frees the intake for the next Operate trigger.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app_qa_agent.traces import validate_trace


class RegressionDecision(StrEnum):
    """The three possible intake outcomes for a consumed trace."""

    RUN_NOW = "run_now"
    SKIP_DUPLICATE_ACTIVE = "skip_duplicate_active"
    IGNORE_NON_OPERATE = "ignore_non_operate"


@dataclass(frozen=True)
class RegressionTrigger:
    """Decision for one consumed trace, with the reason it was made."""

    decision: RegressionDecision
    trace_id: str
    event: str
    reason: str
    active_trace_id: str | None = None

    @property
    def should_run(self) -> bool:
        """True only when the caller should start a regression run now."""
        return self.decision is RegressionDecision.RUN_NOW


def decide_regression_trigger(
    trace: Any, *, active_trace_id: str | None = None
) -> RegressionTrigger:
    """Decide what to do with ``trace`` given the currently active run, if any.

    Pure function: it validates the trace but changes no state. Use
    :class:`RegressionTriggerIntake` to track the active run across traces.
    Invalid traces raise
    :class:`app_qa_agent.traces.TraceValidationError`.
    """
    validated = validate_trace(trace)
    trace_id = validated["trace_id"]
    event = validated["event"]
    if validated["pillar"] != "operate":
        return RegressionTrigger(
            decision=RegressionDecision.IGNORE_NON_OPERATE,
            trace_id=trace_id,
            event=event,
            reason=f"pillar {validated['pillar']!r} is not 'operate'",
            active_trace_id=active_trace_id,
        )
    if active_trace_id is not None:
        duplicate = active_trace_id == trace_id
        return RegressionTrigger(
            decision=RegressionDecision.SKIP_DUPLICATE_ACTIVE,
            trace_id=trace_id,
            event=event,
            reason=(
                "this trace already triggered the active regression run"
                if duplicate
                else f"regression run from trace {active_trace_id} is already active"
            ),
            active_trace_id=active_trace_id,
        )
    return RegressionTrigger(
        decision=RegressionDecision.RUN_NOW,
        trace_id=trace_id,
        event=event,
        reason="operate trace received and no regression run is active",
        active_trace_id=None,
    )


class RegressionTriggerIntake:
    """Stateful intake guaranteeing at most one active regression run.

    Thread-safe: concurrent :meth:`consume` calls are serialized, so two
    Operate traces racing each other can never both get ``run_now``.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_trace_id: str | None = None
        self._active_event: str | None = None

    @property
    def active_trace_id(self) -> str | None:
        """Trace id that triggered the active run, or None if idle."""
        with self._lock:
            return self._active_trace_id

    @property
    def is_active(self) -> bool:
        """True while a regression run triggered here has not completed."""
        return self.active_trace_id is not None

    def consume(self, trace: Any) -> RegressionTrigger:
        """Consume one trace and return the intake decision for it.

        A ``run_now`` decision marks that trace's run active until
        :meth:`complete` is called; until then every further Operate trace
        is ``skip_duplicate_active`` and non-Operate traces are ignored.
        """
        with self._lock:
            trigger = decide_regression_trigger(trace, active_trace_id=self._active_trace_id)
            if trigger.should_run:
                self._active_trace_id = trigger.trace_id
                self._active_event = trigger.event
                trigger = RegressionTrigger(
                    decision=trigger.decision,
                    trace_id=trigger.trace_id,
                    event=trigger.event,
                    reason=trigger.reason,
                    active_trace_id=trigger.trace_id,
                )
            return trigger

    def complete(self, trace_id: str | None = None) -> bool:
        """Mark the active regression run finished, freeing the intake.

        With ``trace_id``, only completes if it matches the active run (a
        stale completion for an earlier run is ignored). Returns True if a
        run was completed.
        """
        with self._lock:
            if self._active_trace_id is None:
                return False
            if trace_id is not None and trace_id != self._active_trace_id:
                return False
            self._active_trace_id = None
            self._active_event = None
            return True
