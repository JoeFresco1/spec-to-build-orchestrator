# Tasks: Verify Tasks Without Diffs

**Input**: Design documents from `specs/003-verify-task-noop-commit/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md)

**Tests**: Required. The regression test must fail on the unconditional commit and pass after the fix.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase.
- **[Story]**: Maps to the user story in `spec.md`.
- Every task names the exact file it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests.

---

## Phase 1: User Story 1 - No-diff verify tasks

### Tests first

- [x] T001 [US1] Add `test_verify_task_without_diff_passes_without_commit` to `tests/unit/test_task_execution.py` with a build task followed by a no-write verify task
- [x] T002 [US1] Run the new test and record the expected red failure (`GitError: no changes to commit`)

### Implementation

- [x] T003 [US1] In `src/dag/execution/tasks.py`, commit only when the attempt produced a non-empty staged diff
- [x] T004 [US1] Update task/spec last-passing heads and `ExecutionResult.commits` so no-op verify tasks keep the last real commit and do not record a fake commit
- [x] T005 [US1] Guard the `after-task-commit` failpoint so it fires only for real commits
- [x] T006 [US1] Run the focused `tests/unit/test_task_execution.py` suite and record green output

### Verification

- [x] T007 [P] Run `python -m pytest -q` and record the full deterministic suite result
- [x] T008 [P] Run `ruff check .` and record the result
- [x] T009 [P] Run `mypy src` and record the result
- [x] T010 [US1] Resume or rerun the live end-to-end build with `opencode-go/deepseek-v4.1-flash` in a disposable Git repository; capture run state, report, logs, branches, and outcome
- [x] T011 [US1] Verify coding, independent checks, diff review, and integration actually passed; if not, diagnose the next root cause without weakening checks
