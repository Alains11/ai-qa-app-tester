"""Unit tests for the regression trigger intake."""

from __future__ import annotations

import threading
import unittest

from app_qa_agent.regression import (
    RegressionDecision,
    RegressionTriggerIntake,
    decide_regression_trigger,
)
from app_qa_agent.traces import Trace, TraceValidationError, make_trace

TIMESTAMP = "2026-12-31T04:00:00Z"


def operate_trace(trace_id: str = "op-1", event: str = "deploy.completed") -> Trace:
    return make_trace("operate-repo", "operate", event, trace_id=trace_id, timestamp=TIMESTAMP)


class TestDecideRegressionTrigger(unittest.TestCase):
    def test_operate_trace_runs_now_when_idle(self) -> None:
        trigger = decide_regression_trigger(operate_trace())
        self.assertEqual(trigger.decision, RegressionDecision.RUN_NOW)
        self.assertTrue(trigger.should_run)
        self.assertEqual(trigger.trace_id, "op-1")

    def test_non_operate_traces_are_ignored(self) -> None:
        for pillar in ("verify", "govern"):
            trace = make_trace("some-repo", pillar, "finding.reported", timestamp=TIMESTAMP)
            with self.subTest(pillar=pillar):
                trigger = decide_regression_trigger(trace)
                self.assertEqual(trigger.decision, RegressionDecision.IGNORE_NON_OPERATE)
                self.assertFalse(trigger.should_run)

    def test_operate_trace_skipped_while_active(self) -> None:
        trigger = decide_regression_trigger(operate_trace("op-2"), active_trace_id="op-1")
        self.assertEqual(trigger.decision, RegressionDecision.SKIP_DUPLICATE_ACTIVE)
        self.assertFalse(trigger.should_run)
        self.assertEqual(trigger.active_trace_id, "op-1")

    def test_non_operate_ignored_even_while_active(self) -> None:
        trace = make_trace("some-repo", "verify", "finding.reported", timestamp=TIMESTAMP)
        trigger = decide_regression_trigger(trace, active_trace_id="op-1")
        self.assertEqual(trigger.decision, RegressionDecision.IGNORE_NON_OPERATE)

    def test_invalid_trace_raises(self) -> None:
        with self.assertRaises(TraceValidationError):
            decide_regression_trigger({"pillar": "operate"})


class TestRegressionTriggerIntake(unittest.TestCase):
    def test_never_parallel_until_complete(self) -> None:
        intake = RegressionTriggerIntake()
        self.assertFalse(intake.is_active)

        first = intake.consume(operate_trace("op-1"))
        self.assertEqual(first.decision, RegressionDecision.RUN_NOW)
        self.assertTrue(intake.is_active)
        self.assertEqual(intake.active_trace_id, "op-1")

        # Same trace redelivered and a different Operate trace both skip.
        for trace in (operate_trace("op-1"), operate_trace("op-2", "release.published")):
            trigger = intake.consume(trace)
            self.assertEqual(trigger.decision, RegressionDecision.SKIP_DUPLICATE_ACTIVE)
            self.assertFalse(trigger.should_run)
        self.assertEqual(intake.active_trace_id, "op-1")

        self.assertTrue(intake.complete("op-1"))
        self.assertFalse(intake.is_active)

        # After completion the next Operate trace runs.
        nxt = intake.consume(operate_trace("op-2", "release.published"))
        self.assertEqual(nxt.decision, RegressionDecision.RUN_NOW)
        self.assertEqual(intake.active_trace_id, "op-2")

    def test_non_operate_does_not_block_or_activate(self) -> None:
        intake = RegressionTriggerIntake()
        trace = make_trace("ai-qa-app-tester", "verify", "finding.reported", timestamp=TIMESTAMP)
        trigger = intake.consume(trace)
        self.assertEqual(trigger.decision, RegressionDecision.IGNORE_NON_OPERATE)
        self.assertFalse(intake.is_active)
        self.assertEqual(intake.consume(operate_trace()).decision, RegressionDecision.RUN_NOW)

    def test_complete_only_for_active_trace(self) -> None:
        intake = RegressionTriggerIntake()
        self.assertFalse(intake.complete())  # nothing active
        intake.consume(operate_trace("op-1"))
        self.assertFalse(intake.complete("op-other"))  # stale completion ignored
        self.assertTrue(intake.is_active)
        self.assertTrue(intake.complete())  # unqualified completion frees it
        self.assertFalse(intake.is_active)

    def test_invalid_trace_leaves_state_unchanged(self) -> None:
        intake = RegressionTriggerIntake()
        with self.assertRaises(TraceValidationError):
            intake.consume({"pillar": "operate"})
        self.assertFalse(intake.is_active)

    def test_concurrent_operate_traces_only_one_runs(self) -> None:
        intake = RegressionTriggerIntake()
        decisions: list[RegressionDecision] = []
        lock = threading.Lock()

        def consume(index: int) -> None:
            trigger = intake.consume(operate_trace(f"op-{index}"))
            with lock:
                decisions.append(trigger.decision)

        threads = [threading.Thread(target=consume, args=(i,)) for i in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(decisions.count(RegressionDecision.RUN_NOW), 1)
        self.assertEqual(decisions.count(RegressionDecision.SKIP_DUPLICATE_ACTIVE), 9)


if __name__ == "__main__":
    unittest.main()
