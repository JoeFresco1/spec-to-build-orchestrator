# Completion Report: Observable Provider Activity

**Feature**: `specs/004-provider-activity-heartbeat`

**Date**: 2026-12-10

**Status**: Implemented and verified against the real `opencode-go/deepseek-v4.1-flash` provider. Not committed or pushed.

## Outcome

The OpenCode adapter now relays nested call activity to its own stderr. The command provider's idle watchdog observes real progress instead of protocol silence, so a long planning, review, or coding call is no longer killed merely because the adapter has not emitted its final JSON yet.

The preserved `run-live-e2e-02` failure was confirmed as a false timeout, not a hung call:

- The nested `task-reviewer` session was active from `02:03:18Z` through `02:05:38Z`.
- It completed four assistant messages with tool calls and reasoning.
- The final assistant response had started when the watchdog killed the provider at `02:06:16.973Z`.
- The outer watchdog measured adapter silence; the adapter consumed the incremental nested event stream internally and emitted nothing until completion.

## Changes

- `src/dag/process/watchdog.py`: optional `on_activity(stream, line)` callback on `run_process`; every captured line still updates the activity clock, and callback failures cannot stop pipe draining.
- `src/dag/providers/opencode.py`: rate-limited status heartbeat (one line per 0.5 seconds) written to the adapter's stderr for nested stdout/stderr activity; stdout still carries exactly one final JSON object.
- `tests/unit/test_opencode_adapter.py`: `STUB_MODE=active` and `test_active_nested_call_survives_outer_idle_timeout`.
- `tests/unit/test_watchdog.py`: `test_activity_callback_receives_each_line`.

## Regression evidence

Red before the fix:

- Active nested call: `ProviderError: provider timed out after 2089 ms`.
- Supervisor callback: `TypeError: run_process() got an unexpected keyword argument 'on_activity'`.

Green after the fix:

| Command | Result |
|---|---|
| `python -m pytest tests/unit/test_opencode_adapter.py tests/unit/test_watchdog.py -q` | `23 passed in 14.66s` |
| `python -m pytest -q` | `127 passed, 1 skipped in 152.15s` |
| `ruff check .` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 52 source files` |

The skip is the existing opt-in live OpenCode smoke test.

## Live end-to-end result

- Repository: disposable clone at `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T213714Z`
- Run: `run-live-e2e-06`
- Model: `opencode-go/deepseek-v4.1-flash`
- Configured timeouts: model idle `600s`, model wall `1800s`, worker idle `600s`, worker wall `3600s`
- Status: `completed`; CLI exit code `0`
- Base: `9ba05d848dfa8336e9c65dfbac17a4df9b57848a`
- Spec commit: `c5f98301e1eb96d9845b3a95573b732fd94dd158`
- Integration head: `c188e212ff8f72b2df81e7f7a6169d73d1fee7ae`
- Final gate: `passed` (`46 passed`)
- Repair budgets: Tier 1 `0`, Tier 2 `0`

The spec gate passed the independent checker (`11 cases`), global build, strict typecheck, and prior spec tests on its first run. Diff review approved with all anti-cheating flags `false`. Post-merge checks on `integration/run-live-e2e-06` also passed: checker `11 cases`, pytest `46 passed`, compileall exit `0`, mypy strict exit `0`, working tree clean. The protected `checker/check_ranges.py` and `tests/test_ranges_contract.py` are unchanged from the base commit.

One task, `T012`, failed its first model-authored local check because the check's working-tree premise was stale; a single local retry corrected it. No acceptance check or test was weakened.

## Prior runs

- `run-live-e2e-02` was not replayed. Its state, report, captures, and OpenCode reviewer session evidence are preserved under `live-evidence/preserved-run-live-e2e-02/`.
- A harness setup attempt, `run-live-e2e-05`, failed before commit because the disposable clone had no Git author identity. It is preserved under `live-evidence/failed-run-live-e2e-05/`. Its run state was left `running` without a terminal report, exposing a separate Git-error containment gap. That gap is now addressed by `specs/005-git-commit-failure-recovery/`; the preserved evidence is unchanged.

## Evidence locations

- Investigation and root-cause narrative: [`live-evidence/investigation.md`](./live-evidence/investigation.md)
- Preserved failure: [`live-evidence/preserved-run-live-e2e-02/`](./live-evidence/preserved-run-live-e2e-02/)
- Stream probe: [`live-evidence/stream-probe/`](./live-evidence/stream-probe/)
- New live run: [`live-evidence/new-run-live-e2e-06/`](./live-evidence/new-run-live-e2e-06/)
- Deterministic logs: `live-evidence/red-regressions.log`, `focused-regressions.log`, `deterministic-*.log`

## Notes and limitations

- The live model is nondeterministic; the deterministic regression is the repeatable proof that active nested calls survive the outer idle window.
- The new live run used the real Runner/CLI but is a single observation.
- No commit or push was performed in the project repository.
