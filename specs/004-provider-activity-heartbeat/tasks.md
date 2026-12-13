# Tasks: Observable Provider Activity

**Input**: Design documents from `specs/004-provider-activity-heartbeat/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md)

**Tests**: Required. The active-call regression must fail before the relay is implemented and pass after it.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase.
- **[Story]**: Maps to the user story in `spec.md`.
- Every task names the exact file it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests.

---

## Phase 1: Evidence and setup

- [x] T001 Capture the preserved `run-live-e2e-02` state, report, configuration, post-mortem, captures, and OpenCode session evidence under `specs/004-provider-activity-heartbeat/live-evidence/preserved-run-live-e2e-02/`
- [x] T002 Confirm no process from the preserved run is still alive before any replay; record the check in the same evidence directory

## Phase 2: User Story 1 - Active nested work survives the outer idle timeout

### Tests first

- [x] T003 [US1] Add `STUB_MODE=active` to `tests/unit/test_opencode_adapter.py` so the stub emits JSON activity every 0.4 seconds for 3.2 seconds before the final response
- [x] T004 [US1] Add `test_active_nested_call_survives_outer_idle_timeout` to `tests/unit/test_opencode_adapter.py` with `model_idle_seconds=2` and `model_wall_seconds=12`
- [x] T005 [US1] Run the new test and record the expected red timeout failure

### Implementation

- [x] T006 [US1] Add an optional `on_activity` callback to `src/dag/process/watchdog.py` that receives each captured line from stdout or stderr without breaking capture
- [x] T007 [US1] Add a rate-limited, status-only stderr heartbeat relay in `src/dag/providers/opencode.py` and pass it to the nested `run_process` call
- [x] T008 [US1] Run the active-call regression and record green output

### Verification

- [x] T009 [US1] Add and run `test_watchdog_reports_line_activity` in `tests/unit/test_watchdog.py`
- [x] T010 [P] Confirm `test_hung_opencode_is_bounded_by_model_watchdog` still passes with a silent nested call

## Phase 3: Deterministic and live verification

- [x] T011 [P] Run `python -m pytest -q` and record the full deterministic suite result
- [x] T012 [P] Run `ruff check .` and record the result
- [x] T013 [P] Run `mypy src` and record the result
- [x] T014 [US1] Create a fresh disposable Git repository and run the real `dag` CLI with `opencode-go/deepseek-v4.1-flash`, `model_idle_seconds=600`, and explicit wall timeouts; preserve captures and the run directory
- [x] T015 [US1] Inspect the terminal state, report, events, check evidence, integration branch, and working tree; verify no prior run was overwritten
- [x] T016 [US1] Record actual evidence, remaining work, and any live-run failure without weakening acceptance
