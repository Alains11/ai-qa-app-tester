"""Agentic mobile and native app QA tester."""

from app_qa_agent.agent import QAAgent
from app_qa_agent.checks import HealthChecker
from app_qa_agent.dashboard import (
    aggregate_dashboard_data,
    build_demo_reports,
    create_dashboard_server,
)
from app_qa_agent.drivers import AndroidDriver, AppDriver, IOSDriver, MockAppDriver, create_driver
from app_qa_agent.finding_traces import export_findings_traces, report_to_traces
from app_qa_agent.guardrails import GuardrailConfig, GuardrailDecision, SafetyGuardrails
from app_qa_agent.llm import LLMProvider, MockLLMProvider, OllamaProvider
from app_qa_agent.models import (
    Action,
    ActionType,
    DeviceInfo,
    Finding,
    ScreenState,
    Severity,
    StepRecord,
    TestRunReport,
    UIElement,
)
from app_qa_agent.regression import (
    RegressionDecision,
    RegressionTrigger,
    RegressionTriggerIntake,
    decide_regression_trigger,
)
from app_qa_agent.reporter import ReportWriter
from app_qa_agent.traces import (
    Trace,
    TraceValidationError,
    emit_trace,
    make_trace,
    read_traces,
    validate_trace,
)

__version__ = "0.1.0"

__all__ = [
    "Action",
    "ActionType",
    "AndroidDriver",
    "AppDriver",
    "DeviceInfo",
    "Finding",
    "GuardrailConfig",
    "GuardrailDecision",
    "HealthChecker",
    "IOSDriver",
    "LLMProvider",
    "MockAppDriver",
    "MockLLMProvider",
    "OllamaProvider",
    "QAAgent",
    "RegressionDecision",
    "RegressionTrigger",
    "RegressionTriggerIntake",
    "ReportWriter",
    "SafetyGuardrails",
    "ScreenState",
    "Severity",
    "StepRecord",
    "TestRunReport",
    "Trace",
    "TraceValidationError",
    "UIElement",
    "__version__",
    "aggregate_dashboard_data",
    "build_demo_reports",
    "create_dashboard_server",
    "create_driver",
    "decide_regression_trigger",
    "emit_trace",
    "export_findings_traces",
    "make_trace",
    "read_traces",
    "report_to_traces",
    "validate_trace",
]
