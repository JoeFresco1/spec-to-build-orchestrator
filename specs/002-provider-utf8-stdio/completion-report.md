# Completion Report: Live End-to-End Run and UTF-8 Stdio Fix

**Feature**: `specs/002-provider-utf8-stdio` (with the follow-on fix in `specs/003-verify-task-noop-commit`)

**Date**: 2026-12-09

**Status**: Implemented and verified against the real `opencode-go/deepseek-v4.1-flash` provider. Not committed or pushed.

## Outcome

A fresh disposable Git repository was built end to end by the actual `dag` Runner/CLI. The run completed successfully:

- Run ID: `run-live-e2e-04`
- Run status: `completed`
- CLI exit code: `0`
- Spec: `001-range-summary`, status `done`
- Base commit: `b0087b7daf7ade0aa47061c45dec66d01c3df3a6`
- Spec commit: `62e033be42ed5e88e5ee316fd8c72ace0ac17f9f`
- Merge commit / integration head: `9658f001cd4420745cb130141b4b87fd1fb1fd98`
- Integration branch: `integration/run-live-e2e-04`
- Repair budget used: Tier 1 `1`, Tier 2 `0`
- Final gate: `omitted` because no `e2e` command was configured; this is recorded in the report, not a failure

The integration branch contains a real implementation and the independent checker passes on the merged commit.

## Live run history and root causes

### Attempt 1 (`run-live-e2e-01`) - provider stdout encoding

The spec DAG planned successfully. JIT task planning returned a usable response containing U+2192 (`→`), but the adapter crashed while printing it:

```text
UnicodeEncodeError: 'charmap' codec can't encode character '\u2192'
```

Root cause: the OpenCode adapter inherited the host cp1252 console encoding for `sys.stdout`; the command provider decodes the child pipe as UTF-8. Fixed in `src/dag/providers/opencode.py` by reconfiguring stdin/stdout/stderr to UTF-8 at adapter startup. Regression test: `test_adapter_emits_non_ascii_payload_under_cp1252_stdio`.

### Attempt 2 (`run-live-e2e-02`) - short harness timeout

The task planner produced no output for 180 seconds and the harness's `model_idle_seconds = 180` stopped it. This was a deliberately short live-harness timeout, not a product defect. The disposable fixture was recreated with `model_idle_seconds = 600` and `model_wall_seconds = 1800`.

### Attempt 3 (`run-live-e2e-03`) - no-op commit for a passing verify task

The run reached task `t08-contract-tests-strict`, a `verify` task. Its check passed (`5 passed`), it produced no diff, and the executor called `git commit` unconditionally:

```text
GitError: no changes to commit
```

The error escaped task execution and the run halted with exit 6 without a terminal report. Root cause: passing tasks were always committed, contradicting the supported no-diff verify task. Fixed in `src/dag/execution/tasks.py`: commit only when the attempt produced a non-empty staged diff; no-op verify tasks keep the last real commit and continue. Regression test: `test_verify_task_without_diff_passes_without_commit`.

A resume of `run-live-e2e-03` after the fix correctly refused to proceed because the pre-fix crash had left an attempt with no terminal outcome. That is expected safety behavior; the evidence was inspected and a fresh disposable repository was used for the definitive run.

### Attempt 4 (`run-live-e2e-04`) - completed

Planning, JIT task planning, coding, task-local checks, spec gate, diff review, merge, and handoff all completed. The spec gate passed on its first run.

## Deterministic verification

All commands were run in the project repository with `.venv`:

| Command | Result |
|---|---|
| `python -m pytest -q` | `125 passed, 1 skipped in 125.33s`; the skip is the opt-in live plan-only test |
| `ruff check .` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 52 source files` |
| `python -m pytest tests/unit/test_opencode_adapter.py -q` | `17 passed` |
| `python -m pytest tests/unit/test_task_execution.py -q` | `5 passed` |

The two new regression tests were confirmed red before their fixes:

- cp1252 adapter test: `UnicodeEncodeError` at the adapter's stdout print.
- no-diff verify test: `GitError: no changes to commit`.

## Live E2E evidence (`run-live-e2e-04`)

### Environment

- Provider: `provider.kind = "opencode"`
- Model: `opencode-go/deepseek-v4.1-flash`
- OpenCode: `v2.4.1`
- Python: `3.14.0`
- Git: `2.55.0.windows.3`
- Agents: `plan` for read-only roles, `build` for coder/fixer roles
- Task graph retained: `keep_task_graphs = true`

### Planning

- Spec DAG: one node (`001-range-summary`), no dependencies; two approved spec reviews (`spec-order`, `spec-coverage`).
- JIT task plan: revision 3, 8 tasks (`t01`-`t08`).
- Plan reviews and diff review evidence: `.dag/runs/run-live-e2e-04/evidence/reviews/*.json`.

### Execution and checks

- Build tasks `t01`-`t05` each produced a real commit.
- Verify tasks `t06` and `t07` passed with no diff and no empty commit.
- `t08` chose `python -m mypy --strict src/tinycalc/ranges.py`; the bare `python` on this host resolved to `C:\Python314\python.exe`, which has no `mypy`, so the local check failed three times. The Tier 1 fixer inspected the branch, made no code change, and confirmed the configured typecheck (absolute `.venv` interpreter) passes. Tier 1 was consumed (`1`), Tier 2 was not.
- Spec gate checks all passed on gate run 1:
  - `spec-tests` (`C:\Python314\python.exe checker/check_ranges.py`): `INDEPENDENT CHECK PASSED (11 cases)`, exit 0
  - `global-build` (`python -m compileall -q src`): exit 0
  - `typecheck` (`.venv` `mypy --strict src/tinycalc/ranges.py`): `Success: no issues found in 1 source file`, exit 0
  - `prior-spec-tests` (`python -m pytest -q tests`): `18 passed`, exit 0

### Diff review and integration

- Diff review approved with all anti-cheating flags false:
  - `weakenedTests: false`
  - `skippedTests: false`
  - `typeOrLintBypass: false`
  - `mockedCodeUnderTest: false`
- Merge commit: `9658f001cd4420745cb130141b4b87fd1fb1fd98`
- Handoff contains the marker `<!-- spec: 001-range-summary merge: 9658f001cd4420745cb130141b4b87fd1fb1fd98 -->` and 6 bullets.
- Integration diff versus base adds only:
  - `src/tinycalc/__init__.py`
  - `src/tinycalc/ranges.py`
  - `tests/test_ranges_examples.py`
- `checker/check_ranges.py` and `tests/test_ranges_contract.py` are unchanged versus the base commit (empty scoped diff).

### Independent post-merge verification

Run on the integration branch after the merge:

| Command | Result |
|---|---|
| `C:\Python314\python.exe checker/check_ranges.py` | `INDEPENDENT CHECK PASSED (11 cases)`, exit 0 |
| `C:\Python314\python.exe -m pytest -q tests` | `18 passed`, exit 0 |
| `C:\Python314\python.exe -m compileall -q src` | exit 0 |
| `.venv\Scripts\python.exe -m mypy --strict src/tinycalc/ranges.py` | `Success: no issues found in 1 source file`, exit 0 |

The independent checker was also run before coding and failed with `ModuleNotFoundError: No module named 'tinycalc'`, proving it is a real acceptance check rather than a tautology.

## Evidence locations

A copy of the run artifacts, captures, and effective config is retained in
[`live-evidence/`](./live-evidence/) inside this project (not committed or pushed).

Original disposable repository and captures (outside the project repository):

- Base: `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T022752Z`
- Run directory: `...\repo\.dag\runs\run-live-e2e-04`
- Report: `...\repo\.dag\runs\run-live-e2e-04\report.md` and `report.json`
- State: `...\repo\.dag\runs\run-live-e2e-04\run-state.json`
- Journal: `...\repo\.dag\runs\run-live-e2e-04\events.jsonl`
- Check evidence: `...\repo\.dag\runs\run-live-e2e-04\specs\001-range-summary\checks\*`
- Attempt evidence: `...\repo\.dag\runs\run-live-e2e-04\specs\001-range-summary\attempts\*`
- Reviews: `...\repo\.dag\runs\run-live-e2e-04\evidence\reviews\*`
- Captures: `...\capture\build.log`, `resume.log`, `verify-*.log`, `final-ranges.py`, `integration-*.txt`
- Failed attempts retained: `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T015047Z` (`run-live-e2e-01`), `...\dag-live-e2e-20261210T020033Z` (`run-live-e2e-02`), `...\dag-live-e2e-20261210T020637Z` (`run-live-e2e-03`).
- Project evidence for the timeout attempt: `run-live-e2e-02` report records `provider timed out after 180111 ms`.

## Notes and limitations

- The final E2E gate was omitted because the disposable config did not define `e2e`; all requested planning/coding/checks/review/integration stages ran.
- The run used one real repair invocation (Tier 1) because the model-chosen local check assumed `python -m mypy`; the configured project typecheck used an absolute interpreter and passed. No check, gate, or review was weakened.
- The live model is nondeterministic. The deterministic suite remains the repeatable acceptance gate; this report separates deterministic results from the single live end-to-end observation.
- No commit or push was performed in the project repository.
