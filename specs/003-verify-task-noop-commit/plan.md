# Implementation Plan: Verify Tasks Without Diffs

**Branch**: `003-verify-task-noop-commit` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/003-verify-task-noop-commit/spec.md` and the live failure evidence from `run-live-e2e-03`.

## Summary

Make per-task commits conditional on the attempt actually changing the tree. A passing `verify` task with a passing check and evidence but no diff becomes a normal success: it updates task/spec state, keeps the last real commit, and continues. A passing `build` task still requires a change, and a verify task that changes files still commits.

This is a small correction in `src/dag/execution/tasks.py` plus a deterministic unit regression test. It does not change task-plan validation, gates, reviews, repairs, or budgets.

## Technical Context

**Language/Version**: Python 3.12+, typed with mypy strict.

**Primary Dependencies**: Existing `GitRepo`, task-plan models, and fake provider fixtures.

**Storage**: Existing run state, task plan, and attempts evidence.

**Testing**: pytest. A unit test in `tests/unit/test_task_execution.py` executes a build task followed by a no-diff verify task with a scripted coder.

**Target Platform**: Local developer workstations; the live failure was observed on Windows but the defect is platform-independent.

**Project Type**: Single-project Python CLI application with an importable library core.

**Performance Goals**: No measurable change.

**Constraints**: No check weakening. Build tasks still require a diff. Verify tasks still require passing checks and evidence.

**Scale/Scope**: One executor module and one test module.

## Constitution Check

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | Commit/no-commit decision is code | PASS | The executor decides from the captured diff, not from model output. |
| II. Bounded Model Responsibilities | Model output validated before use | PASS | No schema change; the coder response is still validated. |
| III. Just-In-Time Spec Execution | Per-spec task plan; per-task commits | PASS | Commits remain per passing task when a diff exists; no new scheduling. |
| IV. Durable State and Bounded Recovery | State and budgets preserved | PASS | Last passing heads are updated to the real branch head; budgets unchanged. |
| V. Evidence-Based Acceptance | Checks and reviews still gate | PASS | No check, gate, or review is bypassed. |
| VI. Small, Typed Components | Smallest focused change | PASS | One conditional around the existing commit path and one test. |

## Project Structure

### Documentation (this feature)

```text
specs/003-verify-task-noop-commit/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/dag/execution/tasks.py       # conditional per-task commit
tests/unit/test_task_execution.py # no-diff verify regression test
```

## Design

In `execute_task_plan`, after `outcome` is computed:

1. Keep `changed = bool(diff_text.strip())`.
2. Set `commit_sha = repo.commit_all(...)` only when `outcome == "passed" and changed`.
3. Set `end_head = commit_sha if commit_sha is not None else repo.head()`.
4. On success:
   - `task_state.last_passing_head = end_head`
   - `spec.last_passing_commit_sha = end_head`
   - update `spec.commit_sha` only when `commit_sha is not None`
   - append to `result.commits` only when `commit_sha is not None`
   - fire `after-task-commit` only when a commit was created
5. Preserve all failure paths: a passing build with no diff still becomes `unverified-no-change`; a verify task with no evidence still fails.

Regression test: a plan with `T001` (build, writes `src/feature.py`) and `T002` (verify, no write, non-empty summary, passing local check). Assert:
- no exception
- both tasks are `passed`
- `result.commits` has exactly one SHA
- `repo.head()` equals that SHA after the verify task
- `spec.commit_sha` and `spec.last_passing_commit_sha` equal that SHA
- the verify attempt reports `passed`

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| A no-op build task passes | The existing `build and not changed` failure path is unchanged and tested. |
| A verify task that changes files is not committed | The `changed` branch commits any non-empty diff regardless of task type. |
| State points at a stale head | `end_head` is always the real head after any commit or no-op. |
| Failpoint expectations change | The failpoint fires only on a real commit; no test relies on a no-op commit. |

## Completion Gate

- Focused task execution tests pass, including the new regression.
- `python -m pytest -q`, `ruff check .`, and `mypy src` pass.
- The live run is resumed or rerun through the real Runner/CLI and the real `opencode-go/deepseek-v4.1-flash` provider; evidence is retained.
