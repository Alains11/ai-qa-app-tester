"""Unit tests for safety guardrails."""

from __future__ import annotations

import time
import unittest

from app_qa_agent.guardrails import GuardrailConfig, SafetyGuardrails
from app_qa_agent.models import Action, ActionType, UIElement


class TestSafetyGuardrails(unittest.TestCase):
    def test_bundle_allowlist_accepts_listed_bundle(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.example.demo"}))
        decision = g.check_bundle_allowed("com.example.demo")
        self.assertTrue(decision.allowed)

    def test_bundle_allowlist_rejects_unlisted_or_empty(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.example.demo"}))
        self.assertFalse(g.check_bundle_allowed("com.evil.other").allowed)
        self.assertFalse(g.check_bundle_allowed("   ").allowed)

        empty_g = SafetyGuardrails(GuardrailConfig())
        decision = empty_g.check_bundle_allowed("com.example.demo")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.rule, "bundle_allowlist")

    def test_max_steps_and_time_limits(self) -> None:
        g = SafetyGuardrails(
            GuardrailConfig(allowed_bundles={"com.a"}, max_steps=3, max_duration_seconds=0.01)
        )
        g.start_clock()
        self.assertTrue(g.check_limits(1).allowed)
        self.assertFalse(g.check_limits(4).allowed)
        self.assertEqual(g.check_limits(4).rule, "max_steps")
        time.sleep(0.02)
        time_decision = g.check_limits(2)
        self.assertFalse(time_decision.allowed)
        self.assertEqual(time_decision.rule, "max_duration")

    def test_blocks_destructive_actions_by_default(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.a"}))
        cases = [
            Action(ActionType.TAP, target_label="Delete Account"),
            Action(ActionType.TAP, target_label="Buy Now Pro Plan"),
            Action(ActionType.TAP, target_label="Confirm Payment"),
            Action(ActionType.TAP, target_label="Send SMS to all"),
        ]
        for action in cases:
            with self.subTest(label=action.target_label):
                decision = g.check_action(action)
                self.assertFalse(decision.allowed)
                self.assertTrue(decision.rule.startswith("destructive_action:"))

    def test_blocks_destructive_element_text_even_with_generic_action(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.a"}))
        el = UIElement(element_id="btn_1", class_name="Button", text="Checkout & Charge Card")
        decision = g.check_action(Action(ActionType.TAP, target_id="btn_1"), target_element=el)
        self.assertFalse(decision.allowed)
        self.assertIn("payment_or_purchase", decision.rule)

    def test_allow_destructive_override_permits_risky_action(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.a"}, allow_destructive=True))
        decision = g.check_action(Action(ActionType.TAP, target_label="Delete Account"))
        self.assertTrue(decision.allowed)

    def test_safe_actions_and_navigation_allowed(self) -> None:
        g = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.a"}))
        self.assertTrue(g.check_action(Action(ActionType.TAP, target_label="Sign In")).allowed)
        self.assertTrue(g.check_action(Action(ActionType.BACK)).allowed)
        self.assertTrue(g.check_action(Action(ActionType.ROTATE)).allowed)
        self.assertTrue(g.check_action(Action(ActionType.WAIT)).allowed)


if __name__ == "__main__":
    unittest.main()
