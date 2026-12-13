# Completion Report: Durable Git Commit Failure Recovery

**Feature**: `specs/005-git-commit-failure-recovery`

**Date**: 2026-12-10

**Status**: Implemented and verified with real temporary Git repositories. Revision 2 hardened commit classification after independent review. Revision 3 adds durable Tier 1 fixer commit recovery. Not committed or pushed.

## Outcome

A failed task commit no longer escapes with `runStatus = "running"` and no report. The repository layer now proves whether `HEAD` moved, the task records a terminal `commit-failed` (known) or `commit-unknown` (ambiguous) outcome, the runner halts and writes the terminal report, and resume either re-commits the retained, already-checked tree or refuses without touching it. Revision 3 applies the same durable contract to a failed Tier 1 fixer commit: the reserved budget stays persisted, the fixer tree is recorded, and resume re-commits or refuses without calling the fixer again.

The preserved `run-live-e2e-05` failure is now reproduced deterministically:

- Before the fix: `GIT_ERROR`, `runStatus = "running"`, no `report.json`, attempt `outcome = null`, staged file retained, resume blocked as "cannot be proven terminal".
- After the fix: `COMMIT_FAILED` (exit `6`), `runStatus = "halted"`, terminal report naming the commit failure, attempt `outcome = "commit-failed"`, staged file retained, and resume after identity configuration completes with exit `0`.

## Changes

- `src/dag/errors.py`: `GitCommitError(GitError)` with `known`/`head`, codes `COMMIT_FAILED` and `COMMIT_AMBIGUOUS`, exit `6`.
- `src/dag/git/repo.py`: `commit_all` records `HEAD`, the checked-out branch, and the index tree before committing. A raised commit error (timeout or launch failure) is always ambiguous and is never inferred from `HEAD`. On a non-zero exit it re-reads `HEAD`; a moved `HEAD` is accepted only when the branch is unchanged, the new commit is a single child of the recorded start head, its tree equals the pre-attempt index tree, and no staged changes remain. Anything else is ambiguous. Staged and committed diff digests use `--binary` so binary content is part of the evidence.
- `src/dag/models/attempt.py` and `specs/001-spec-build-orchestrator/contracts/attempt.schema.json`: terminal outcomes `commit-failed` and `commit-unknown`.
- `src/dag/execution/tasks.py`: on a commit failure, appends the terminal attempt record, persists `taskState.status = "failed"` and `attemptsUsed`, writes the plan and journal, and re-raises without reset or clean. On resume, `_recover_known_commit_failure` re-commits only when the expected spec branch is checked out, the plan still marks the task failed, and `HEAD`, the staged digest, unstaged state, and untracked state all match the recorded evidence. A human commit of the same diff is recognized only when it is a single commit directly on the recorded start head and the committed diff digest matches; anything else raises `COMMIT_AMBIGUOUS`.
- `src/dag/runner.py`: `_build_spec` halts and writes the terminal report for any escaped `GitCommitError` or other unexpected `GitError`, then re-raises.
- `src/dag/cli.py`: actionable next steps for `COMMIT_FAILED` and `COMMIT_AMBIGUOUS`.
- `specs/001-spec-build-orchestrator/contracts/cli.md`: documents the two halted commit codes.
- `tests/integration/test_commit_failure_recovery.py`: real temporary-repository regressions.
- `specs/004-provider-activity-heartbeat/completion-report.md` and `live-evidence/investigation.md`: one-line follow-up pointers; preserved evidence is otherwise unchanged.

## Recovery matrix

| Proof at failure | Recorded outcome | Run result | Resume behavior |
|---|---|---|---|
| `HEAD` unchanged | `commit-failed` | halted, exit `6`, report written | Commit the retained tree if the branch, digest, and tree still match; else `COMMIT_AMBIGUOUS` |
| `HEAD` moved and the full branch/parent/tree proof holds | applied | normal continuation | Not applicable |
| `HEAD` moved by a human commit of the same diff on the start head | `commit-failed` | halted, exit `6`, report written | Recognize the committed diff digest and continue without a provider call |
| `HEAD` moved to unrelated history, a different tree, a different parent, or another branch | `commit-unknown` or unchanged | halted, exit `6`, report written | Refuse: `COMMIT_AMBIGUOUS` |
| Timeout or launch failure, regardless of observed `HEAD` | `commit-unknown` | halted, exit `6`, report written | Refuse: `COMMIT_AMBIGUOUS` |
| Digest, unstaged, untracked, branch, or parent mismatch on resume | unchanged | halted, exit `6`, report refreshed | Refuse without reset, clean, or commit |

Task commit failures never reserve Tier 1 or Tier 2 and never increment the model attempt count. A retry while identity is still missing halts again without a provider call or counter change. A Tier 1 fixer commit failure keeps the single fix it reserved before the model call, never reserves another fix, and never increments a task attempt.

## Regression evidence

Pre-fix, real temporary repository (`evidence/red-regression.log`; scripts `evidence/red-probe-build.py` and `evidence/red-probe-resume.py`):

- Build: `GitError GIT_ERROR`, `RUN_STATUS: running`, `REPORT_EXISTS: False`, `ATTEMPT_OUTCOME: None`, staged `src/001-alpha_T001.py`, Tier 1/Tier 2 `0`.
- Resume after identity was configured: `HaltError ... cannot be proven terminal`, `RESUME_RUN_STATUS: halted`, zero new provider calls.

Post-fix, exact commands and results (project `.venv`, Python 3.14; revision-2 logs):

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest tests/integration/test_commit_failure_recovery.py -q` | `10 passed in 20.16s` (`evidence/revision2-focused-regression.log`) |
| `.venv\Scripts\python.exe -m pytest -q` | `137 passed, 1 skipped in 160.46s` (`evidence/revision2-full-suite.log`) |
| `.venv\Scripts\ruff.exe check .` | `All checks passed!` (`evidence/revision2-ruff.log`) |
| `.venv\Scripts\mypy.exe src` | `Success: no issues found in 52 source files` (`evidence/revision2-mypy.log`) |

The skip is the existing opt-in live OpenCode smoke test. The previous full-suite baseline was `127 passed, 1 skipped`; this feature adds ten passing regressions in the focused file.

The known-failure regression asserts, in one run:

- `COMMIT_FAILED`, exit `6`, `runStatus = "halted"`, terminal JSON and Markdown reports.
- `status --json` and `report --json` report the halted state and the commit failure.
- Attempt history for `T001` is exactly `[started, commit-failed]` with terminal end head, digest, and check result.
- The plan persists `status = "failed"` and `attemptsUsed = 1`; Tier 1/Tier 2 remain `0`.
- The staged file is retained; a retry without identity halts again with no provider call and no counter change.
- After identity configuration, resume exits `0`, calls the model only for `T002`, creates exactly one recovered `T001` commit containing the retained file, keeps `[started, commit-failed]` as the attempt history, keeps both repair counters at `0`, and leaves a clean tree.

The ambiguity regression asserts `COMMIT_AMBIGUOUS`, exit `6`, halted state/report, unchanged `HEAD`, no task commit, zero provider calls, and byte-for-byte preservation of the operator's unstaged edit.

The manual-resolution regression commits the retained tree by hand, resumes, and asserts exit `0`, no provider call for `T001`, no duplicate `T001` commit, a single `task-commit-recovered-external` journal event pointing at the manual commit, and unchanged repair counters.

## Revision 2: independent-review hardening

Independent review found that revision 1's `commit_all` accepted any failed or timed-out commit whenever `HEAD` moved and the index was clean. A clean index only proves the index matches whatever commit `HEAD` now points at; it does not prove that commit contains the intended staged tree, was created by this attempt, or is on the expected branch. A timeout additionally may leave the Git process active, so inspecting `HEAD` immediately cannot prove anything.

Revision 2 changes:

- A raised commit error (timeout or launch failure) is always `COMMIT_AMBIGUOUS`; `HEAD` is not inspected or trusted, and nothing is reset.
- A moved `HEAD` is accepted only when the checked-out branch is unchanged, the new commit is a single commit whose parent is the recorded start head, its tree equals the index tree recorded before the attempt, and no staged changes remain.
- Resume additionally requires the expected spec branch and a single-parent commit on the recorded start head before recognizing a human commit, and both digest paths use `git diff --binary` so binary content cannot collapse to "files differ".

New real-repository regressions (`tests/integration/test_commit_failure_recovery.py`):

- `test_failed_commit_is_ambiguous_when_head_moved_to_unrelated_commit` replaces the branch with unrelated work and a clean index, then fails the commit. Asserts `COMMIT_AMBIGUOUS`, the tree mismatch is named, and neither the unrelated commit nor the retained file is reset.
- `test_timed_out_commit_is_ambiguous_even_when_head_moved` and `test_timed_out_commit_with_unchanged_head_is_ambiguous` assert a timeout is ambiguous in both cases and leaves refs and staged work untouched.
- `test_failed_commit_is_accepted_when_all_proofs_match` applies the exact staged tree and then reports failure; the full proof accepts it.
- `test_failed_commit_with_unchanged_head_is_known` uses a real missing identity to assert `COMMIT_FAILED` (`known=True`).
- `test_staged_binary_change_is_captured_in_diff_digest` stages two different binary payloads and asserts their digests differ and a binary patch is present.
- `test_resume_refuses_committed_retained_tree_with_different_content` commits different retained content by hand and asserts resume halts as ambiguous with no extra commit, preserved content, a still-failed plan, zero budgets, and no provider call.

Revision-2 checks: focused `10 passed in 20.16s`, full suite `137 passed, 1 skipped in 160.46s`, `ruff check .` passed, `mypy src` passed on 52 files. Logs are `evidence/revision2-focused-regression.log`, `evidence/revision2-full-suite.log`, `evidence/revision2-ruff.log`, and `evidence/revision2-mypy.log`.

Also corrected: the revision-1 claim that `ruff check .` passed was not reproducible because the evidence probe scripts had unsorted or unused imports. Those imports were fixed without changing the recorded probe results; `ruff` now passes on the whole repository.

## Revision 3: Tier 1 fixer commit recovery

Revision 2 left one documented gap: a failed Tier 1 fixer commit halted with a terminal report and retained the reserved budget, but the fixer's staged tree had no terminal attempt record and resume re-entered the repair ladder instead of proving and recovering the retained tree.

Revision 3 changes:

- `src/dag/git/commit_recovery.py`: one shared retained-tree proof for task and Tier 1 recovery. It requires the expected spec branch, matching `HEAD`/start head and staged digest, and no unstaged or untracked changes. A human commit is accepted only when it is a single commit directly on the recorded start head with the recorded diff digest. Any mismatch raises `COMMIT_AMBIGUOUS` and never resets, cleans, checks out, or commits.
- `src/dag/execution/tasks.py`: task resume now calls the shared proof; the task contract and journal events are unchanged.
- `src/dag/repair/ladder.py`: on a fixer commit failure, appends a terminal `tier1-fix` attempt (`commit-failed` or `commit-unknown`, the reserved attempt number, start head, end head, staged digest, and Git summary) and journals it before propagating. `recover_tier1_commit` resolves only the latest `tier1-fix` attempt: unknown halts; known runs the shared proof, appends a terminal `passed` record for the same attempt number, and journals `tier1-fix-commit-recovered` or `tier1-fix-commit-recovered-external`. It calls no provider and reserves no budget.
- `src/dag/runner.py`: resolves a pending Tier 1 fixer commit before executing tasks or entering the repair ladder. The existing `_build_spec` guard still writes the terminal report for any escaped `GitCommitError`.
- `tests/integration/test_commit_failure_recovery.py`: four new real temporary-repository regressions.

New regressions:

- `test_tier1_fixer_commit_failure_halts_and_resumes_without_new_fixer_call`: rejects the first diff review, then fails only the `tier1 fix` commit with an unchanged `HEAD`. Asserts `COMMIT_FAILED`, exit `6`, halted state and terminal reports (including CLI `status`/`report`), one terminal `tier1-fix` `commit-failed` attempt with matching start/end head and digest, the retained staged `src/tier1_fix.py`, exactly one Tier 1 reservation, and one fixer call. A second resume while commits still fail halts again with no provider call, no extra attempt, and budget `1`. After commits are restored, resume exits `0`, makes no `coder` or `tier1-fixer` call, records `["commit-failed", "passed"]` at attempt `1`, creates exactly one `tier1 fix 1: 001-alpha` commit, and leaves one budget reservation.
- `test_manually_committed_tier1_fix_resumes_without_duplicate_commit`: commits the retained fixer tree by hand; resume recognizes it, makes no fixer call, creates no duplicate commit, journals one `tier1-fix-commit-recovered-external`, and keeps budget `1`.
- `test_tier1_fixer_commit_recovery_refuses_changed_retained_tree`: edits the retained fixer file without staging; resume halts `COMMIT_AMBIGUOUS`, preserves the edit and `HEAD`, calls no provider, and keeps budget `1`.
- `test_tier1_fixer_timed_out_commit_is_ambiguous_and_resume_refuses`: a timed-out fixer commit records `commit-unknown`, halts with a terminal report, and resume refuses without a commit or provider call.

Revision-3 checks (project `.venv`, Python 3.14):

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest tests/integration/test_commit_failure_recovery.py -q` | `14 passed in 38.37s` (`evidence/revision3-focused-regression.log`) |
| `.venv\Scripts\python.exe -m pytest -q` | `141 passed, 1 skipped in 177.63s` (`evidence/revision3-full-suite.log`) |
| `.venv\Scripts\ruff.exe check .` | `All checks passed!` (`evidence/revision3-ruff.log`) |
| `.venv\Scripts\mypy.exe src` | `Success: no issues found in 53 source files` (`evidence/revision3-mypy.log`) |

The skip is the existing opt-in live OpenCode smoke test. The revision-2 suite baseline was `137 passed, 1 skipped`; revision 3 adds four focused regressions plus the shared recovery module and its Tier 1 wiring.

## Evidence integrity

- Source hashes for all 19 files of the preserved `run-live-e2e-05` evidence are in `evidence/preserved-run-live-e2e-05/SOURCE-SHA256.txt`.
- Post-change re-check (`evidence/evidence-integrity.log` and revision-2 `evidence/revision2-evidence-integrity.log`): `checked 19`, `missing []`, `changed []`.
- A copy of the preserved evidence is under `evidence/preserved-run-live-e2e-05/`; the originals under `specs/004-provider-activity-heartbeat/live-evidence/failed-run-live-e2e-05/` were not modified.

## Limitations

- The regression uses the deterministic fake provider in real temporary Git repositories, not another live model run. The original `run-live-e2e-05` was not replayed; only its evidence was referenced and hash-checked.
- Timeout and moved-`HEAD` scenarios are produced by intercepting `GitRepo.run` and manipulating a real repository; they exercise the real classification and proof code but not an OS-level process kill. The branch-change and parent-mismatch proofs are implemented and covered indirectly by the tree/parent checks, but each has no dedicated regression.
- The Tier 1 fixer commit failure is now covered, including a failed retry, safe retained-tree recovery, a manual commit, and ambiguous edited/timed-out outcomes. No separate pre-fix red log was captured for these four tests; the revision-2 code had no terminal `tier1-fix` attempt record and no Tier 1 recovery hook, which is the gap the new assertions encode.
- Tier 1 recovery acts on the latest `tier1-fix` attempt only. A manually inserted or corrupted attempt history is treated conservatively: incomplete evidence or an unknown outcome halts as ambiguous rather than guessing.
- `run-live-e2e-05`'s original run directory uses the pre-fix schema/state; this change does not migrate it. The preserved state remains `running` as historical evidence.
- The project repository tracks only `LICENSE` in its initial commit; all project work remains untracked. No project commit or push was performed, and no agents were spawned.
