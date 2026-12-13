# Investigation: Quiet Provider Calls and the 180-Second Timeout

**Date**: 2026-12-10

**Preserved failure**: `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T020033Z`, run `run-live-e2e-02`

**Feature**: `specs/004-provider-activity-heartbeat`

## Conclusion

The outer command-provider timeout did kill active work. The nested OpenCode `task-reviewer` was not hung, and the adapter was not waiting on a dead process.

The nested call was emitting its `--format json` event stream, but the adapter consumed that stream internally and wrote nothing to its own stdout or stderr until the final JSON response. The command provider supervises the adapter, not the nested OpenCode process, so it saw protocol silence and applied `model_idle_seconds = 180` while the reviewer was still working.

## Preserved run evidence

The run journal records:

- `02:01:57.697Z`: nested `task-planner` CLI started.
- `02:03:16.373Z`: task-planner session last updated (planner succeeded).
- `02:03:17.250Z`: nested `task-reviewer` CLI started.
- `02:03:18.333Z`: reviewer session created.
- `02:03:20.600Z` to `02:05:36.494Z`: four assistant messages completed, including read-only tool calls and long reasoning steps.
- `02:05:36.514Z`: final assistant response started; first token at `02:05:38.622Z`.
- `02:06:16.973Z`: run received `task planning failed: provider timed out after 180111 ms`.

The OpenCode session database shows the reviewer's last assistant message had `firstToken` set at `02:05:38.622Z` but no `completed` timestamp when the watchdog fired. The process was killed during final response generation.

The original claim that this was only a short-harness timeout was therefore incomplete. The 180-second setting was too low partly because the adapter hid nested activity.

Evidence copied to:

- `live-evidence/preserved-run-live-e2e-02/run-live-e2e-02/events.jsonl`
- `live-evidence/preserved-run-live-e2e-02/run-live-e2e-02/run-state.json`
- `live-evidence/preserved-run-live-e2e-02/run-live-e2e-02/report.md`
- `live-evidence/preserved-run-live-e2e-02/opencode-session-evidence.json`
- `live-evidence/preserved-run-live-e2e-02/config.toml`

No process from the preserved run remained before the new run. The check is in `live-evidence/preserved-run-live-e2e-02/process-check.txt`.

## Stream probe

A direct probe ran the real OpenCode CLI with `--format json` and recorded stdout arrival times from a parent process:

- `7.016s`: `step_start`
- `33.412s`: `tool_use`
- `33.412s`: `step_finish`
- `34.448s`: `step_start`
- `34.571s`: `text`

The nested stream is incremental. The adapter was the missing relay. Probe script and timeline are in `live-evidence/stream-probe/`.

## Fix

1. `src/dag/process/watchdog.py`: added an optional `on_activity(stream, line)` callback. The reader thread still captures every line and refreshes the activity clock, then invokes the callback; callback failures are suppressed so pipe draining cannot stop.
2. `src/dag/providers/opencode.py`: added a rate-limited `_ActivityHeartbeat` that writes status-only lines to the adapter's stderr, at most once per 0.5 seconds, for nested stdout/stderr lines. It writes an initial heartbeat when the nested call starts. It never relays prompt, source, or model text, and never writes to the adapter's stdout JSON contract.

The outer idle timeout still applies when the nested process is genuinely silent. The wall-clock timeout and process-tree termination are unchanged.

## Regression evidence

Red, before the fix:

- `test_active_nested_call_survives_outer_idle_timeout` failed with `provider timed out after 2089 ms`.
- `test_watchdog_reports_line_activity` failed because `run_process` had no `on_activity` parameter.

Green, after the fix:

- Focused adapter/watchdog suite: `23 passed in 14.66s`.
- Full deterministic suite: `127 passed, 1 skipped in 152.15s`.
- `ruff check .`: `All checks passed!`
- `mypy src`: `Success: no issues found in 52 source files`.

Logs are in `live-evidence/red-regressions.log`, `focused-regressions.log`, and `deterministic-*.log`.

## Live end-to-end verification

A fresh disposable repository was used. The preserved run was not replayed.

- Harness base: `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T213714Z`
- Run: `run-live-e2e-06`
- Provider/model: OpenCode `opencode-go/deepseek-v4.1-flash`
- Idle timeout: `600s`; wall timeout: `1800s` for model calls, `3600s` for workers
- Status: `completed`; CLI exit code `0`
- Base commit: `9ba05d848dfa8336e9c65dfbac17a4df9b57848a`
- Spec commit: `c5f98301e1eb96d9845b3a95573b732fd94dd158`
- Merge/integration head: `c188e212ff8f72b2df81e7f7a6169d73d1fee7ae`
- Task plan: revision 2, 12 tasks (`T001`-`T008` build, `T009`-`T012` verify)
- Repair use: Tier 1 `0`, Tier 2 `0`
- `T012` first attempt failed because its model-authored working-tree premise was stale after earlier commits; one local retry corrected the check and passed. No acceptance check was weakened.
- Spec gate: spec tests, global build, typecheck, and prior spec tests all passed on gate run 1.
- Diff review: approved; `weakenedTests`, `skippedTests`, `typeOrLintBypass`, and `mockedCodeUnderTest` all `false`. One low-severity test-quality note was recorded.
- Final E2E gate: `passed`, `46 passed`.
- Integration diff adds only `src/tinycalc/__init__.py`, `src/tinycalc/ranges.py`, and four test files. `checker/check_ranges.py` and `tests/test_ranges_contract.py` are byte-identical to the base.
- Post-merge independent checks on `integration/run-live-e2e-06`: checker `11 cases` passed, pytest `46 passed`, compileall exit `0`, mypy strict exit `0`, working tree clean.

OpenCode session timings for the new run are in `live-evidence/new-run-live-e2e-06/opencode-session-timings.txt`. The longest nested call was the revised task planner at `154.7s`; the two task reviewers took `88.5s` and `92.7s`, and one coder retry took `95.5s`. These are below 180 seconds but close enough that the old silent-adapter behavior had little margin. The preserved reviewer call was the one that crossed the old deadline.

Run evidence is in `live-evidence/new-run-live-e2e-06/`.

## Preserved harness failure

`run-live-e2e-05` was started before the disposable clone had a local Git author identity. Task planning and coding completed, but `git commit` failed with `Author identity unknown`. The CLI returned exit `6`; the run state remained `running` and no terminal report was written. The failure was an environment setup issue, not the timeout defect. The evidence is preserved in `live-evidence/failed-run-live-e2e-05/`.

This exposed a separate robustness gap: an unexpected Git commit failure can escape without finalizing the run state. It is not fixed in this feature and remains reported as unfinished work.

## Unfinished work

- The unexpected `GitError` during task commit now halts with a terminal report and a deterministic resume path; see `specs/005-git-commit-failure-recovery/`. The preserved evidence here is unchanged.
- No project commit or push was performed.
