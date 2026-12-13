# Implementation Plan: Observable Provider Activity

**Branch**: `004-provider-activity-heartbeat` | **Date**: 2026-12-10 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/004-provider-activity-heartbeat/spec.md`, the preserved `run-live-e2e-02` evidence, OpenCode session records, and a direct stream probe.

## Summary

Relay nested OpenCode activity to the adapter's stderr so the command provider's watchdog observes real progress instead of protocol silence. Add an optional per-line callback to the deterministic process supervisor, pass a rate-limited status heartbeat from the OpenCode adapter, and add a regression test with a stub that emits events for longer than the outer idle timeout.

The adapter continues to write exactly one JSON object to stdout. Heartbeats are status-only, rate-limited, and go to stderr. Silent nested calls still hit the idle timeout and are terminated by the existing process-tree logic.

## Technical Context

**Language/Version**: Python 3.12+, typed with mypy strict.

**Primary Dependencies**: Existing `psutil`, `subprocess`, `threading`, `pytest`, and the OpenCode CLI adapter.

**Storage**: No state-schema change. Live evidence stays in run directories and disposable repositories.

**Testing**: Unit regression in `tests/unit/test_opencode_adapter.py`; supervisor callback unit test in `tests/unit/test_watchdog.py`.

**Target Platform**: Windows and POSIX. The observed failure was on Windows; the defect is platform-independent.

**Project Type**: Single-project Python CLI application with an importable library core.

**Performance Goals**: Negligible. At most one status line per `ACTIVITY_HEARTBEAT_SECONDS` per adapter invocation.

**Constraints**: No check, gate, review, or budget weakening. Stdout JSON contract unchanged. Silent hung calls still time out.

**Scale/Scope**: `src/dag/process/watchdog.py`, `src/dag/providers/opencode.py`, and focused tests.

## Constitution Check

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | Timeouts remain deterministic code | PASS | The watchdog still decides idle/wall expiry and termination. Heartbeats only reset the observed activity clock. |
| II. Bounded Model Responsibilities | Adapter contract preserved | PASS | The model response is still validated after extraction; heartbeats carry no model content. |
| III. Just-In-Time Spec Execution | No scheduling change | PASS | Only provider observability changes. |
| IV. Durable State and Bounded Recovery | No state or budget change | PASS | No run-state fields, retry counters, or repair budgets change. |
| V. Evidence-Based Acceptance | No acceptance weakening | PASS | Checks, gates, and reviews are untouched. The live run must still pass them. |
| VI. Small, Typed Components | Small focused change | PASS | One callback parameter and one status relay helper. |

## Project Structure

### Documentation (this feature)

```text
specs/004-provider-activity-heartbeat/
├── spec.md
├── plan.md
├── tasks.md
└── live-evidence/
```

### Source Code (repository root)

```text
src/dag/process/watchdog.py          # optional per-line activity callback
src/dag/providers/opencode.py        # rate-limited stderr heartbeat relay
tests/unit/test_watchdog.py          # callback behavior
tests/unit/test_opencode_adapter.py  # active-call regression and silent-call timeout
```

## Design

### 1. Supervisor activity callback

Add an optional keyword-only parameter to `run_process`:

```python
on_activity: Callable[[str, str], None] | None = None
```

The reader thread calls it after appending the line and updating `activity[0]`. Callback exceptions are suppressed so a diagnostics bug cannot stop pipe draining. The callback receives the stream name (`"stdout"` or `"stderr"`) and the raw line.

### 2. Adapter heartbeat relay

The adapter creates a small heartbeat object for each `_invoke` call. It writes a line of the form:

```text
opencode adapter: <role> activity (<stream>)
```

to stderr at most once per `ACTIVITY_HEARTBEAT_SECONDS` (0.5 seconds). It flushes explicitly. It never writes the nested line, prompt, or model text. A lock protects concurrent reader threads. Write failures are ignored.

Pass the heartbeat to `run_process` as `on_activity`. The nested call keeps `idle_timeout=inf` and `wall_timeout=inf`; the outer command provider still owns the configured idle and wall limits.

### 3. Regression tests

- **Active call survives outer idle**: stub mode emits a `step_start` event every 0.4 seconds for 3.2 seconds, then the structured response. The command provider uses `model_idle_seconds=2`, `model_wall_seconds=12`. Before the fix, the adapter is killed after 2 seconds. After the fix, the call completes and the response validates.
- **Silent call still times out**: existing `hang` mode with the same short idle timeout must still raise `ProviderError(outcome="timeout")` and prove the process stopped.
- **Supervisor callback**: a child that prints twice invokes the callback twice with `stdout`, while stdout capture remains intact.

### 4. Live run configuration

Use a fresh disposable repository with:

```toml
[timeouts]
model_idle_seconds = 600
model_wall_seconds = 1800
worker_idle_seconds = 600
worker_wall_seconds = 3600
terminate_grace_seconds = 15
terminate_confirm_seconds = 5
```

Provider: `opencode-go/deepseek-v4.1-flash`. Preserve the new run directory and captures; leave `dag-live-e2e-20261210T020033Z` untouched.

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Heartbeats hide a genuinely hung child | Rate-limited heartbeats only fire when a line arrives; a silent child produces none, so idle timeout still applies. Wall timeout remains. |
| Heartbeats corrupt the JSON contract | Heartbeats go only to stderr; stdout is still one final JSON object. |
| Chatty streams flood stderr | At most one heartbeat per 0.5 seconds. |
| Callback error kills a reader thread | Callback exceptions are suppressed; capture and activity tracking continue. |
| Live model nondeterminism misreported as product failure | Separate deterministic test results from the single live observation and inspect check evidence. |

## Completion Gate

- New regression test is red before the fix and green after it.
- Existing silent-call timeout test remains green.
- `python -m pytest -q`, `ruff check .`, and `mypy src` pass.
- A fresh disposable live end-to-end build using the real `dag` Runner/CLI and `opencode-go/deepseek-v4.1-flash` reaches a terminal outcome with retained state, report, logs, branch, and check evidence.
- No commit or push in the project repository.
