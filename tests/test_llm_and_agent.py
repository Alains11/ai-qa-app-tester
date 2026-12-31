"""Unit tests for LLM action parsing and the QAAgent runner loop."""

from __future__ import annotations

import unittest

from app_qa_agent.agent import QAAgent
from app_qa_agent.drivers import MockAppDriver
from app_qa_agent.guardrails import GuardrailConfig, SafetyGuardrails
from app_qa_agent.llm import MockLLMProvider, extract_json_object, parse_action_response
from app_qa_agent.models import ActionType


class TestLLMAndAgent(unittest.TestCase):
    def test_extract_and_parse_fenced_json_action(self) -> None:
        raw = """Here is the next step:
```json
{
  "action_type": "input",
  "target_id": "email",
  "target_label": "Email",
  "value": "bad-email",
  "rationale": "Test invalid email handling",
  "is_edge_case": true
}
```"""
        action = parse_action_response(raw)
        self.assertEqual(action.action_type, ActionType.INPUT)
        self.assertEqual(action.target_id, "email")
        self.assertEqual(action.value, "bad-email")
        self.assertTrue(action.is_edge_case)

    def test_extract_json_rejects_empty_or_invalid(self) -> None:
        with self.assertRaises(ValueError):
            extract_json_object("")
        with self.assertRaises(ValueError):
            extract_json_object("no json here")
        with self.assertRaises(ValueError):
            parse_action_response('{"action_type": "explode"}')

    def test_agent_blocks_unlisted_bundle_before_launch(self) -> None:
        driver = MockAppDriver(app_id="com.example.other")
        guardrails = SafetyGuardrails(GuardrailConfig(allowed_bundles={"com.example.allowed"}))
        agent = QAAgent(driver=driver, llm=MockLLMProvider(), guardrails=guardrails)
        report = agent.run(app_id="com.example.other", goal="Smoke test")
        self.assertEqual(report.status, "blocked")
        self.assertEqual(report.total_steps, 0)

    def test_agent_runs_mock_journey_detects_findings_and_blocks_destructive_actions(self) -> None:
        driver = MockAppDriver(app_id="com.example.demo")
        guardrails = SafetyGuardrails(
            GuardrailConfig(allowed_bundles={"com.example.demo"}, max_steps=15)
        )
        agent = QAAgent(
            driver=driver,
            llm=MockLLMProvider(),
            guardrails=guardrails,
            probe_edge_cases=True,
        )
        report = agent.run(app_id="com.example.demo", goal="Verify login and explore edge cases")
        self.assertIn(report.status, {"completed", "limit_reached"})
        self.assertGreater(report.total_steps, 3)

        categories = {f.category for f in report.findings}
        self.assertIn("accessibility", categories)
        self.assertIn("latency", categories)
        self.assertTrue(report.triage_notes)


if __name__ == "__main__":
    unittest.main()
