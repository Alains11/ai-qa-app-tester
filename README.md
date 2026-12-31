# ai-qa-app-tester

**Mobile-native verification pillar** of a local-first, guardrailed AI operations suite (**Operate** / **Verify** / **Improve & Govern**).

`ai-qa-app-tester` runs autonomous, bounded QA journeys against Android, iOS, and simulated mobile apps using a unified driver layer, deterministic health checks, local-first LLM planning (Ollama + offline mock mode), structured JSON/Markdown reporting, and a zero-dependency local web dashboard.

## Scope & Sibling Integration

- **Owned by this repo**
  - Unified mobile driver layer: Android (`ADB` / `UIAutomator2`), iOS (`Appium` / `XCUITest`), and deterministic `MockAppDriver`
  - Deterministic mobile health checks: crash & ANR log signatures, screen-transition latency budgets, stuck/frozen screen detection, and accessibility checks (missing content descriptions/labels, tiny tap targets)
  - Captured UI hierarchy XML/JSON viewer and screenshot references
  - Local stdlib web dashboard served on port `:8082`
- **Out of scope**
  - Browser/Playwright web crawling and DOM QA
  - Generic model fine-tuning or retraining orchestration
- **Sibling repositories**
  - [`ai-qa-website-tester`](https://github.com/Alains11/ai-qa-website-tester) — web/browser QA sibling covering Playwright flows and web diagnostics
  - [`ai-model-retrain-pipeline`](https://github.com/Alains11/ai-model-retrain-pipeline) — consumes exported failure and hierarchy JSONL traces to improve local models

## Architecture

- **`app_qa_agent/drivers.py`**: Unified `AppDriver` interface for `AndroidDriver` (ADB / UIAutomator XML), `IOSDriver` (Appium / XCUITest XML & JSON), and `MockAppDriver` (deterministic simulator for CI and offline runs).
- **`app_qa_agent/guardrails.py`**: Enforces explicit app bundle/package ID allowlists, step/time budgets, and blocks destructive actions (account deletion, purchases/in-app billing, real payments, external messages) unless `--allow-destructive` is passed.
- **`app_qa_agent/checks.py`**: Deterministic checks for crash/ANR log patterns (`FATAL EXCEPTION`, `ANR in`, `SIGSEGV`, `EXC_BAD_ACCESS`, etc.), transition latency thresholds, frozen screens, screenshots, and accessibility defects.
- **`app_qa_agent/llm.py` & `app_qa_agent/agent.py`**: Local-first planner (`OllamaProvider` + `MockLLMProvider`) reading UI hierarchies and screen context, probing edge cases (invalid/empty inputs, rotation, back navigation), and triaging findings.
- **`app_qa_agent/reporter.py`**: Writes structured `report.json` and `report.md` with severity counts, device/OS metadata, repro steps, crash logs, and screenshot paths.
- **`app_qa_agent/dashboard.py`**: Zero-dependency stdlib `http.server` dashboard with inline SVG charts, run history, latency/accessibility summaries, and an interactive XML/JSON hierarchy viewer.
- **`app_qa_agent/cli.py`**: CLI entry point exposed as `ai-app-qa`.

## Quickstart

```bash
pip install -e ".[dev]"
```

Optional device extras:

```bash
pip install -e ".[android]"   # UIAutomator2 support
pip install -e ".[ios]"       # Appium-Python-Client for iOS / XCUITest
```

### Run an offline / CI mock QA pass

```bash
ai-app-qa run \
  --platform mock \
  --app com.example.demo \
  --goal "Verify login flow and explore edge cases" \
  --max-steps 15 \
  --provider mock \
  --output-dir qa_output
```

### Run on Android (ADB + local Ollama)

```bash
ai-app-qa run \
  --platform android \
  --app com.example.myapp \
  --goal "Sign in, search for an item, and verify empty state" \
  --max-steps 15 \
  --provider ollama \
  --model llama3.1
```

### Run on iOS (Appium / XCUITest + local Ollama)

```bash
ai-app-qa run \
  --platform ios \
  --app com.example.myapp \
  --goal "Check onboarding and navigation flow" \
  --max-steps 15 \
  --appium-url http://127.0.0.1:4723 \
  --provider ollama
```

## Local Web Dashboard

Launch the zero-dependency dashboard to inspect Android, iOS, and Mock run history, crash/ANR trends, transition latency, accessibility flags, screenshots, and captured XML/JSON UI hierarchies:

```bash
ai-app-qa dashboard --reports-dir ./reports --port 8082
```

When `--reports-dir` has no `report.json` files yet—or when passing `--demo`—the dashboard serves built-in sample runs out of the box:

```bash
ai-app-qa dashboard --demo --port 8082
```

| Endpoint | Purpose |
| --- | --- |
| `/` | Interactive HTML/CSS/SVG dashboard UI |
| `/api/health` | Server status, active mode (`reports` or `demo`), and run count |
| `/api/summary` | Aggregated KPIs, platform breakdown, crash/ANR trends, latency series, and accessibility summary |
| `/api/runs` | Run summaries with device/OS metadata |
| `/api/runs/<run_id>` | Full run detail including steps, findings, and XML/JSON hierarchies |
| `/api/screenshots/<run_id>/<path>` | Safely serves saved PNG screenshots for real runs |

## Suite Trace Contract

This repo is the **verify** pillar. It speaks the suite-wide JSONL trace
contract (`app_qa_agent/traces.py`): each event is one JSON line with exactly
`trace_id` (uuid4 hex by default), `repo`, `pillar`
(`operate` | `verify` | `govern`), `event` (dotted), `severity`
(`debug` | `info` | `warning` | `error` | `critical`, default `info`),
`payload` (dict, default `{}`), and `timestamp` (ISO-8601 UTC, e.g.
`2026-12-31T04:00:00Z`). Helpers: `make_trace`, `validate_trace`,
`emit_trace` (append JSONL), and `read_traces`.

- **Findings export** (`app_qa_agent/finding_traces.py`):
  `export_findings_traces(report, path)` appends one `finding.reported`
  trace per finding — severity mapped critical→critical, high→error,
  medium→warning, low→info, info→debug, payload carrying `category`,
  `message`, `platform`, and `run_id` — plus any crash-log line not already
  represented by a finding.
- **Regression intake** (`app_qa_agent/regression.py`):
  `RegressionTriggerIntake.consume(trace)` returns `run_now` for an Operate
  trace when idle, `skip_duplicate_active` while a regression run is active
  (never parallel), and `ignore_non_operate` for verify/govern traces; call
  `complete()` when the run finishes.

## Safety Guardrails

- **Bundle allowlist**: Runs abort before launch if `--app` is not in the configured allowlist (`--allow-bundle`, repeatable; defaults to only `--app` on CLI).
- **Execution budgets**: Bounded by `--max-steps` and `--max-seconds`.
- **Destructive-action protection**: Blocks taps/actions matching account deletion, payments/in-app purchases, or external messaging unless `--allow-destructive` is explicitly enabled.

## Testing & Code Quality

GitHub Actions CI runs across Python 3.12, 3.13, and 3.14 with:

```bash
ruff check app_qa_agent tests
ruff format --check app_qa_agent tests
mypy
pytest
```

Pre-commit hooks (`.pre-commit-config.yaml`) enforce standard hygiene, `ruff` lint/format, and `mypy` locally.

## License

MIT
