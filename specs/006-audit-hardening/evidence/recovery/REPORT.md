# EveryState model-check report: Git recovery, persistence, and repair budgets

**Workspace:** `C:\Users\Fresc\AppData\Local\Temp\everystate-spec2build`
**Report path:** `C:\Users\Fresc\AppData\Local\Temp\everystate-spec2build\REPORT.md`
**Project under study:** `C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator`
**Project revision:** `24b546b9047d6d2a6222a27aa8c9e356f39fa391` (`Initial commit`; the modeled files are in the working tree and many are untracked)
**Model checker:** EveryState `0.4.9` installed locally with npm; it reports `TLC2 Version 2.19`.
**Run date:** 2026-12-12 UTC (model output timestamps); local session date 2026-12-11.

No project source or configuration file was edited. All models, logs, and reproductions live under the temp workspace above. Nothing was committed or pushed, and no sub-agent was spawned.

---

## 1. What was checked

Three finite TLA+ models plus two isolated Python reproductions:

| Model | Promise checked | Result |
|---|---|---|
| `models/RepairBudget.tla` | Tier-1/Tier-2 reservations are bounded, durable before use, and never silently reset by interruption/resume. | **Pass** at the modeled bounds: 528 generated / 337 distinct states, depth 20. |
| `models/RepairBudget.tla` + `RepairBudgetLossy.cfg` | Deliberate mutation: resume resets counters to zero. | **Caught**: exit 12, `DurableBudgetNotAhead` counterexample. |
| `models/GitRecovery.tla` + `GitRecoverySafety.cfg` | A merged spec is never lost or re-merged; done specs are not rerun; handoff is at most once; integration never rolls back; applied merges resolve after resume. | **Pass**: 54 generated / 39 distinct states, depth 9. |
| `models/GitRecovery.tla` + `GitRecoveryProgress.cfg` | A controller's own Tier-2 reset followed by interruption must not make resume halt on the branch it reset itself. | **Violated**: exit 12, 5-step counterexample. Confirmed with real code. |
| `models/Containment.tla` | A failed spec blocks all transitive dependents, preserves done work, and leaves independent specs alone. | **Pass**: 67 generated / 40 distinct states, depth 9. |
| `models/Containment.tla` + `ContainmentBroken.cfg` | Deliberate mutation: block only direct dependents. | **Caught**: exit 12, `FailedBlocksTransitive` counterexample. |
| `repro_tier2_resume.py` | Real Python run: interrupt immediately after `reset_for_tier2`, then `Runner.resume`. | **`HaltError: spec branch spec/bad lost its last passing commit`**. |
| `repro_prefix_resume.py` | Real Python run: non-default `run.spec_branch_prefix`, interrupt after a task commit, then resume. | Resume completes, but task `T001` is coded 3 times and the first task commit is discarded. |

The point of the two mutation configs is to show the checks can fail: a green run is not a vacuous model.

---

## 2. Model/code grounding

### 2.1 Repair budget model

`src/dag/repair/ladder.py`:

- `tier1_available` / `tier2_available` (lines 40–45) gate on `tier1FixesUsed < min(2, max_tier1_fixes)` and `tier2RebuildsUsed < min(1, max_tier2_rebuilds)`.
- `reserve_tier1` (48–78) increments the in-memory counter, calls `save_state`, then appends the `budget-reserved` journal event.
- `reserve_tier2` (81–111) does the same for Tier 2.
- `reset_for_tier2` (350–388) resets the Git branch but does **not** touch the budget counters.
- `contain_spec` (390–425) parks the branch and blocks dependents.

`src/dag/state/reconcile.py`:

- `merge_budgets` (104–124) takes `max(snapshot counter, journal budget event, attempt-record floor)`; it never decrements.
- `read_attempts` tolerates only a final torn JSONL line (28–47).

`src/dag/state/store.py`:

- `save_state` / `write_json_atomic` (31–73): temp file, `flush`, `fsync`, `os.replace`, directory `fsync`.
- `read_state` (76–92): reads only `run-state.json`; `run-state.bak.json` is written but never read.

### 2.2 Git recovery model

`src/dag/runner.py`:

- `_run_loop` (373–391) sets `last_passing_commit_sha` to the integration head when a spec starts.
- `_execute_and_repair` (505–581) runs the Tier-1/Tier-2 ladder.
- `_tier2_rebuild` (679–742) writes the post-mortem, saves state, resets the branch, then re-plans.
- `_merge_and_finish` (744–868) records the merge intent, merges `spec/<id>` into integration, saves `done`, appends the handoff, then discards the task graph.
- `resume` (227–271) reconciles before running the loop.

`src/dag/git/branches.py`:

- `prepare_spec_branch` (57–80) reuses an owned branch, verifies the last passing commit is an ancestor, otherwise creates the branch from integration.
- `reset_spec_to_integration` (83–107) verifies the integration head, then `git reset --hard` + `git clean -fd`.

`src/dag/git/merge.py` (12–58) does the verified checkout, `merge --no-ff`, and the exactly-once handoff marker.

`src/dag/state/reconcile.py`:

- `_finish_merge` (226–281) recovers an applied/open merge from the journal.
- `_reconcile_task_commits` (333–384) marks tasks passed from attempt records.
- `_reconcile_git` (418–450) updates integration only forward and refuses a running spec whose `last_passing_commit_sha` is no longer an ancestor of its branch.

`src/dag/execution/tasks.py` (469–499) updates `spec.last_passing_commit_sha` and `spec.commit_sha` after every passing task.

### 2.3 Containment model

`src/dag/graph/containment.py` (16–50) computes transitive dependents and skips already-done specs; `src/dag/repair/ladder.py` `contain_spec` calls it. `src/dag/scheduler.py` (9–45) selects only pending specs whose dependencies are done.

---

## 3. Findings

### Finding 1 (confirmed by model and real code): a Tier-2 reset followed by interruption makes resume halt

**Severity:** Medium/high availability failure. No merged work on `integration` is lost and no budget is reset, but the run cannot resume automatically.

**Modeled counterexample** (`GitRecoveryProgress.cfg`):

1. `StartTask` — task commit `1` exists; `lastPassing = 1`.
2. `Tier2Reset` — branch head is reset to integration `0`; `lastPassing` remains `1`.
3. `Crash`.
4. `Resume` — `Ancestor(1, 0)` is false; the model takes the Git-recovery halt branch.
5. `specStatus = "halted"`, `pc = "halted"`.

The model checker reports:

```
Error: Invariant ResumeAfterTier2ResetDoesNotHalt is violated.
...
State 2: <StartTask ...>   branchHead = 1, lastPassing = 1, pc = "task_done"
State 3: <Tier2Reset ...>  branchHead = 0, lastPassing = 1, pc = "tier2_reset"
State 4: <Crash ...>       pc = "crashed"
State 5: <Resume ...>      specStatus = "halted", pc = "halted"
```

**Real-code reproduction** (`repro_tier2_resume.py`):

1. A spec repeatedly fails its gate, so it uses two Tier-1 fixes and one Tier-2 reservation.
2. The script interrupts at the first re-plan call, i.e. immediately after `reset_for_tier2` reset the branch to integration.
3. The branch head equals the integration head; `last_passing_commit_sha` is still the pre-reset task commit.
4. `resume` reconciles, then `_reconcile_git` refuses the branch.

Observed output:

```
BUILD_INTERRUPTED: crash after Tier 2 reset, before re-plan completed
AFTER_CRASH status=running tier1=2 tier2=1
AFTER_CRASH last_passing=151e2a838b98fc6d382024b525504ca3cebdbea3
AFTER_CRASH branch_head=0ce66461fceeb44a0c11a6492f33717c252e5efe
AFTER_CRASH integration_head=0ce66461fceeb44a0c11a6492f33717c252e5efe
AFTER_CRASH branch_equals_integration=True
RESUME_HALTED: spec branch spec/bad lost its last passing commit
AFTER_RESUME run_status=halted
AFTER_RESUME halt_reason=spec branch spec/bad lost its last passing commit
```

**Root cause:** `reset_for_tier2` (`src/dag/repair/ladder.py:350–388`) moves `spec/<id>` to the recorded integration head but does not update `spec.last_passing_commit_sha` or `spec.commit_sha`. `_reconcile_git` (`src/dag/state/reconcile.py:436–445`) then requires the old `last_passing_commit_sha` to be an ancestor of the reset branch, which is false. `prepare_spec_branch` (`src/dag/git/branches.py:73–76`) has the same refusal. The interruption window is from the reset until the first successful task commit after the new plan; a plan whose first tasks are `verify`-only can widen it.

**Why tests miss it:** `tests/integration/test_resume_boundaries.py` interrupts after task commit, after merge-before-state, after state-before-handoff, and after budget reserve, but never after Tier-2 reset. `tests/integration/test_repair_and_containment.py` exercises the full ladder without interruption. Both suites pass (24 and 14 tests respectively; see `artifacts/pytest-*.out`).

**Suggested direction (not applied):** after `reset_spec_to_integration`, persist `last_passing_commit_sha = spec.commit_sha = state.integration_head` (and clear or replace the stale task plan), or make `_reconcile_git` recognize a recorded Tier-2 reset and accept the integration head. Add a failpoint `after-tier2-reset` and a resume test.

### Finding 2 (confirmed by real code; not modeled): configured spec branch prefix is ignored by reconciliation

**Severity:** Medium. Only non-default `run.spec_branch_prefix` configurations are affected; the default `spec` is fine.

`src/dag/state/reconcile.py` hardcodes `f"spec/{spec.id}"` in `_reconcile_task_commits` (line 364) and `_reconcile_git` (line 439). `src/dag/repair/ladder.py` also hardcodes `spec/` for the reset journal and `contain_spec` (lines 363, 400). The rest of the runner uses `config.run.spec_branch_prefix` (`src/dag/runner.py:396, 521, 752–817`), and the config exposes the prefix (`src/dag/config.py:37`).

Reproduction (`repro_prefix_resume.py`), with `spec_branch_prefix = "specbranch"` and an interruption after `T001`'s task commit:

```
AFTER_CRASH status=running
AFTER_CRASH configured_branch_exists=True
AFTER_CRASH hardcoded_branch_exists=False
CODER_CALLS_BEFORE={'T001': 1}
RESUME_EXIT=0
AFTER_RESUME status=done run_status=completed
CODER_CALLS_AFTER={'T001': 3, 'T002': 1}
TASK_COMMIT_SUBJECTS=['task T002: Verify the feature', 'task T001: Build the feature']
```

The resume succeeds, but `_reconcile_task_commits` looked at the nonexistent `spec/001-alpha`, so it did not mark `T001` passed from the terminal attempt record. Task execution reran `T001`, reset the branch to the last passing commit, and eventually re-committed it. The original task commit was abandoned (the final branch has one `T001` commit, but two extra coder calls were made). With a failing spec, `contain_spec` would also park/report a `spec/<id>` name that does not exist.

The Git model deliberately omits branch prefixes (see its header comment), so this finding is **not** covered by the model. It is an empirical/code-review finding only.

**Suggested direction:** derive every spec branch name from `config.run.spec_branch_prefix` (or persist the branch name in `SpecNode`) and add a non-default-prefix resume test.

### Finding 3 (reachable model behavior, not a safety violation): a Tier-2 reservation can be consumed without a rebuild

`reserve_tier2` (`src/dag/repair/ladder.py:81–111`, called at `src/dag/runner.py:567–578`) increments and persists the counter **before** `_tier2_rebuild` writes the post-mortem, resets the branch, and re-plans. An interruption after the reservation but before the rebuild leaves `tier2RebuildsUsed = 1`; on resume `tier2_available` is false, so the spec goes to Tier 3 containment without ever receiving the clean-slate re-plan. The model reaches this path (`ReserveT2 → Crash → Resume → Contain` with `rebuildsStarted = 0`). This is conservative spend and is consistent with the “budgets never reset” rule, but it is a real availability cost: an interruption can burn the only Tier-2 attempt.

### Finding 4 (persistence assumptions and gaps)

- `read_state` does not fall back to `run-state.bak.json` (`src/dag/state/store.py:76–92`). The backup is written by `save_state` but never read. A corrupt/missing current snapshot halts resume instead of restoring the backup.
- Attempt records in `src/dag/execution/tasks.py:62–66` and `src/dag/repair/ladder.py:123–127` are appended with `flush` but **no `fsync`**, unlike the journal (`src/dag/state/journal.py:113–118`) and the atomic state snapshot. A process kill usually leaves the page cache intact; an OS/power failure can lose attempt evidence. The budget model assumes attempt records and journal events survive, so this is an explicit model assumption, not a proved property.
- The model assumes `os.replace`/`fsync` give an atomic old-or-new snapshot and that a torn journal line is only the final line (matching `Journal.read_events`, `src/dag/state/journal.py:60–87`). It does not model torn non-tail writes, disk corruption, or filesystem-specific `fsync` behavior.

---

## 4. Invariants that passed

### 4.1 `RepairBudget.tla` (bounds `MaxT1 = 2`, `MaxT2 = 1`)

- `TypeOK`: counters stay in `0..2` / `0..1`.
- `BudgetBounds`: no Tier-1 call beyond `2` or the configured max; no Tier-2 call beyond `1`.
- `NoFixWithoutReservation`: `fixesStarted <= memT1` and `rebuildsStarted <= memT2` in every reachable state, including after crash/resume.
- `DurableBudgetNotAhead`: `memT1 >= diskT1` and `memT2 >= diskT2`; an unsaved in-memory increment is never below the durable snapshot.
- `JournalNotAhead`: journal budget events never exceed the in-memory reservation.
- `AttemptsNotAhead`: an attempt record implies the corresponding reservation exists.
- `DiskBounded`, `ContainedOnlyWhenExhausted`, `ContainedBudgetsDurable`.
- `Tier2ReservationDurableBeforeUse`: a rebuild starts only after `diskT2 = 1`.
- `Tier2ReservationSurvivesInterruption`: at containment, a consumed Tier-2 reservation is on disk.
- `Tier2ConsumedOnce`: `rebuildsStarted <= memT2`.

The `LossyResume = TRUE` mutation resets both counters on resume and is caught by `DurableBudgetNotAhead` (and would also break `NoFixWithoutReservation` once a fixer had started).

### 4.2 `GitRecovery.tla` (one spec, commits `0/1/2`, one merge)

- `NoRollback`: `integrationHead = maxIntegration`; neither crash nor resume rewinds integration.
- `MergedCommitNeverLost`: if a merge reached integration, the head still contains it.
- `AppliedMergeVisible`: an applied merge leaves integration at `{0,2}`.
- `AppliedMergeResolved`: an applied merge outside the crash window is either in the pre-state-save window or `done`.
- `DoneImpliesIntegration`: a done spec has `mergeCommitSha = 2`, `integrationHead = 2`, a spec branch at `1`, and exactly one merge commit.
- `DoneNeverRerun`: a done spec still has exactly one task commit and one merge commit.
- `TaskCommitAtMostOnce`, `MergeAtMostOnce`, `HandoffAtMostOnce`.
- `RecoveredTaskCommitKept`: a task commit survives resume unless the controller itself performed a Tier-2 reset.
- `ResetOnlyAfterTaskCommit`, `LastPassingPreserved`.
- `ResumeAfterTier2ResetDoesNotHalt` is the one expected-progress property that fails (Finding 1).

### 4.3 `Containment.tla` (A → B → C, independent D)

- `DonePreserved`, `FailedNotDone`, `RunnableDepsDone`.
- `FailedBlocksTransitive`: every failed spec's transitive dependents are blocked.
- `BlockedHasFailedAncestor`, `IndependentUnaffected`, `BlockedNeverRuns`.

The `PartialBlocking = TRUE` mutation (block only direct dependents) fails `FailedBlocksTransitive` with A failed, B blocked, C still pending.

---

## 5. Exact commands and results

All commands were run from `C:\Users\Fresc\AppData\Local\Temp\everystate-spec2build` unless noted.

### 5.1 Tool installation

```powershell
npm init -y
npm install everystate --no-audit --no-fund
npm ls everystate
```

`everystate@0.4.9` was installed locally; nothing was installed globally.

### 5.2 Model checks

```powershell
.\node_modules\.bin\everystate.cmd models\Containment.tla
.\node_modules\.bin\everystate.cmd -config models\ContainmentBroken.cfg models\Containment.tla
.\node_modules\.bin\everystate.cmd models\RepairBudget.tla
.\node_modules\.bin\everystate.cmd -config models\RepairBudgetLossy.cfg models\RepairBudget.tla
.\node_modules\.bin\everystate.cmd -config models\GitRecoverySafety.cfg models\GitRecovery.tla
.\node_modules\.bin\everystate.cmd -config models\GitRecoveryProgress.cfg models\GitRecovery.tla
```

Exit codes:

```
containment-correct        0
containment-broken        12
budget-correct             0
budget-lossy              12
git-safety                 0
git-progress              12
```

Saved outputs:

- `artifacts/containment-correct.out`
- `artifacts/containment-broken.out`
- `artifacts/budget-correct.out`
- `artifacts/budget-lossy.out`
- `artifacts/git-safety.out`
- `artifacts/git-progress.out`
- `artifacts/git-progress-json.out`
- `artifacts/containment-broken-json.out`
- `artifacts/exit-codes.txt`

### 5.3 Isolated Python reproductions

```powershell
$proj = 'C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator'
$env:PYTHONPATH = "$proj;$proj\src"
& "$proj\.venv\Scripts\python.exe" "$env:TEMP\everystate-spec2build\repro_tier2_resume.py"
& "$proj\.venv\Scripts\python.exe" "$env:TEMP\everystate-spec2build\repro_prefix_resume.py"
```

Outputs: `artifacts/repro-tier2-resume.out`, `artifacts/repro-prefix-resume.out`.

### 5.4 Project tests (read-only; no edits)

```powershell
Set-Location 'C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator'
& .venv\Scripts\python.exe -m pytest tests/unit/test_repair_budget.py tests/unit/test_reconcile.py tests/unit/test_containment.py tests/unit/test_scheduler.py tests/integration/test_resume_boundaries.py tests/integration/test_repair_and_containment.py -q
& .venv\Scripts\python.exe -m pytest tests/integration/test_commit_failure_recovery.py -q
```

Results:

- 24 passed in 69.16s (targeted budget/resume/containment/scheduler suite).
- 14 passed in 42.14s (commit-failure recovery suite).

Outputs: `artifacts/pytest-targeted.out`, `artifacts/pytest-commit-recovery.out`.

---

## 6. Scope, assumptions, and limits

**What the model check proves:** every reachable state of the finite models satisfies the listed invariants, or a concrete counterexample exists, at the stated bounds. This is exhaustive model checking, not a proof of the Python implementation.

**Model omissions/abstractions:**

- One spec for budgets and Git recovery; four specs for containment. No 10–60-spec scheduling or ordering effects.
- Commit IDs are abstract (`0`, `1`, `2`); no real SHA graph, shallow clones, worktrees, or Git subprocess failures.
- No merge conflicts, no branch deletion/reuse, no concurrent controllers. The real controller lock (`src/dag/state/lock.py`) is assumed to enforce one controller; the model does not model lock takeover.
- No custom branch prefixes. Finding 2 is therefore empirical, not model-checked.
- No model-provider behavior: planner/fixer outputs, worker timeouts, ambiguous worker stops, retries, or provider errors. `WorkerStopUnconfirmedError` and `GitCommitError` paths are only represented abstractly by `Crash`/`Resume`.
- No final E2E gate, diff review content, handoff bullet validation, or report generation.
- No task-plan execution details; the Git model treats “tasks done” as one step and Tier-2 reset as one Git step.
- The budget model assumes a crash loses only unsaved memory; the snapshot, journal, and attempt records are durable. Finding 4 records where that assumption is weaker in the code (attempt records are flushed but not `fsync`ed; the backup snapshot is never read).
- No liveness/fairness checking. The one “progress” property is a safety-style invariant over reachable states (`ResumeAfterTier2ResetDoesNotHalt`), and its counterexample is a reachable halt, not a fairness violation.
- Filesystem semantics are abstracted to atomic `os.replace` plus successful `fsync`; torn non-tail journal writes and disk corruption are not modeled.

**Grounding caveat:** the project working tree contains untracked files and is not a clean committed snapshot. The modeled working-tree file hashes (first 16 hex characters of SHA-256) are:

```
32b8f6ae93ed1756  src/dag/repair/ladder.py
641d30d6f367252b  src/dag/state/reconcile.py
d45cb2acc246cc1f  src/dag/state/store.py
3fce573ea3de6044  src/dag/state/journal.py
85e87cc767f350c0  src/dag/runner.py
5a35376a35f6faaf  src/dag/git/branches.py
4019e876926ade13  src/dag/git/merge.py
82cc3caf9f3c27e2  src/dag/git/commit_recovery.py
e719e28a956e5654  src/dag/graph/containment.py
9a4372290952a7a5  src/dag/scheduler.py
1bd29ce762560b26  src/dag/models/run_state.py
c30d0c23424f3ead  src/dag/execution/tasks.py
cdab293b41836c95  tests/integration/test_resume_boundaries.py
6b85cae71906c869  tests/integration/test_commit_failure_recovery.py
```

If those files change, rerun the models and the two reproductions; the report only speaks for this working-tree snapshot.

---

## 7. Bottom line

The modeled budget and merge-safety protocols hold at the checked bounds: reservations are bounded and durable before use, resume never lowers a persisted budget, a merged spec is not lost or merged twice, done specs are not rerun, handoff is at most once, and integration never rolls back. The containment closure holds when `block_dependents` is used.

The important exception is **Tier-2 reset recovery**: a crash after `reset_for_tier2` and before the next successful task commit leaves `last_passing_commit_sha` pointing at the discarded pre-reset commit. On resume, `_reconcile_git` halts with “spec branch ... lost its last passing commit”. This was found by the model and reproduced on the real code. A second real-code issue is the hardcoded `spec/` prefix in reconciliation, which breaks task-commit recovery for non-default `run.spec_branch_prefix` values; it is outside the model’s scope and is reported as an empirical finding.
