# Tasks: Provider Adapter UTF-8 Stdio

**Input**: Design documents from `specs/002-provider-utf8-stdio/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md)

**Tests**: Required. The regression test must fail before the fix and pass after it.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase.
- **[Story]**: Maps to the user story in `spec.md`.
- Every task names the exact file it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests.

---

## Phase 1: User Story 1 - Locale-independent structured output

### Tests first

- [x] T001 [US1] Add `test_adapter_emits_non_ascii_payload_under_cp1252_stdio` to `tests/unit/test_opencode_adapter.py` using the existing `stub_binary` helper, a `spec-planner` payload containing `→`, and `PYTHONIOENCODING=cp1252`
- [x] T002 [US1] Run the new test and record the expected red failure (`UnicodeEncodeError` under cp1252)

### Implementation

- [x] T003 [US1] Add `_configure_utf8_stdio()` to `src/dag/providers/opencode.py` with guarded reconfiguration of stdin, stdout, and stderr
- [x] T004 [US1] Call `_configure_utf8_stdio()` at the start of `main()` in `src/dag/providers/opencode.py`
- [x] T005 [US1] Run the focused adapter test suite in `tests/unit/test_opencode_adapter.py` and record green output

### Verification

- [x] T006 [P] Run `python -m pytest -q` and record the full deterministic suite result
- [x] T007 [P] Run `ruff check .` and record the result
- [x] T008 [P] Run `mypy src` and record the result
- [x] T009 [US1] Rerun the real end-to-end build in a fresh disposable Git repository with `opencode-go/deepseek-v4.1-flash`; capture run state, report, logs, branches, and outcome
- [x] T010 [US1] Verify the live result reached coding, independent checks, diff review, and integration; if it failed, diagnose and record the next root cause without weakening checks
