# Implementation Plan: Audit Hardening for Durable Resume and Repository Ownership

**Branch**: `006-audit-hardening` | **Date**: 2026-12-11 | **Spec**: [spec.md](./spec.md)

**Input**: `AUDIT-TODO.md`, the preserved EveryState reports, and the two isolated reproducers in the system temp directory.

## Summary

Apply minimal, deterministic fixes at the boundaries the audit reproduced: journal append, Tier 2 reset durability, configured branch prefixes, target-repository artifact hygiene, branch/integration ownership, state/lock ordering, containment closure, and the persistence/read-only assurance gaps. State now fails closed instead of loading a possibly stale backup, and takeover guards are never removed automatically by a non-creator. No orchestration mechanism is added and no budget, gate, review, or merge rule is weakened.

## Technical Context

**Language/Version**: Python 3.12+, mypy strict.

**Primary Dependencies**: Existing Pydantic models, `subprocess` Git wrapper, `psutil`, `pytest`, and the fake provider. No new dependency.

**Storage**: Existing `run-state.json`/`run-state.bak.json`, `events.jsonl`, `attempts.jsonl`, and ephemeral task plans. The backup remains manual-recovery evidence and is never auto-loaded. No schema version change.

**Testing**: Unit and real temporary-repository integration tests; every prioritized fix gets a deterministic regression.

**Target Platform**: Windows and POSIX.

**Project Type**: Single-project Python CLI with an importable core.

**Constraints**: Keep scheduling, Git operations, state transitions, and reconciliation deterministic Python. Do not add an orchestrator/monitor model, worktrees, conflict resolvers, or dynamic replanning. Keep completed work on `integration`; never merge to the operator branch automatically. Do not reset repair budgets.

**Scale/Scope**: `src/dag/state/journal.py`, `src/dag/state/reconcile.py`, `src/dag/state/lock.py`, `src/dag/state/store.py`, `src/dag/repair/ladder.py`, `src/dag/git/branches.py`, `src/dag/git/repo.py`, `src/dag/execution/tasks.py`, `src/dag/runner.py`, `src/dag/scheduler.py`, `README.md`, and focused tests.

## Constitution Check

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | All fixes are code and Git/state checks | PASS | No model participates in journal repair, reset reconciliation, ownership, lock takeover, or containment. |
| II. Bounded Model Responsibilities | No new model use | PASS | Only existing provider calls are retained; read-only rejection remains a digest check. |
| III. Just-In-Time Spec Execution | No workflow change | PASS | The same per-spec loop and repair ladder run; only recovery correctness changes. |
| IV. Durable State and Bounded Recovery | State and budgets survive | PASS | Tier 2 reset persists the aligned commit and preserves the reserved rebuild; no counter is reset. |
| V. Evidence-Based Acceptance | No gate weakening | PASS | No check, review, assertion, or merge condition is relaxed; ownership refuses more aggressively. |
| VI. Small, Typed Components | Small focused diffs | PASS | One repair helper, one reset helper, explicit prefix parameters, and targeted Git guards. |

## Design

### 1. Journal tail repair

`Journal.append` calls a private `_repair_tail()` before loading the sequence. If the file does not end in a newline, the final fragment is decoded and validated as a `JournalEvent`. A valid record is terminated with a newline; an invalid or incomplete fragment is truncated to the previous newline. Both operations flush and fsync. `read_events` remains strict about malformed middle lines and sequence gaps.

### 2. Tier 2 reset durability

`reset_for_tier2` takes the configured prefix, journals the reset intent, resets the branch, deletes the stale task plan, sets `lastPassingCommitSha` and `commitSha` to the recorded integration head, saves state, and journals the applied operation. Reconciliation of an open `reset-spec` intent performs the same state and plan repair when the branch head equals the recorded target. The runner adds an `after-tier2-reset` failpoint.

### 3. Configured branch prefixes

`reconcile()` accepts a `spec_branch_prefix` (default `spec`) and uses it in task-commit and Git reconciliation. `reset_for_tier2` and `contain_spec` accept the prefix explicitly. The runner passes `config.run.spec_branch_prefix`; tests that construct default-prefix runs keep the default.

### 4. Target repository artifact hygiene

`GitRepo.stage_all` stages with `git add -A` and then unstages only `.dag/runs` from the index, leaving the working tree intact. This works when `.dag/runs` is ignored (where an exclude pathspec is rejected) and also removes a force-added tracked artifact modification from the index. `GitRepo.clean_untracked` uses `git clean -fd -e .dag/runs` so a Tier 2 reset or failed-task retry cannot delete live run state, the journal, evidence, or the controller lock. `dirty_entries` already ignores the same prefix.

### 5. Branch and integration ownership

Before a pending spec is marked `running`, the runner checks whether its configured spec branch exists. If it does, the run halts with a foreign-branch reason and does not touch it. `_build_spec` receives the ownership decision rather than inferring it from the newly changed status. `create_or_reuse_integration` requires an existing branch head to equal the recorded base commit. Reconciliation halts on an unjournaled forward integration movement unless an in-flight final-fix merge can be proven from branch evidence.

### 6. Lock and state ordering

`Runner.resume` acquires the controller lock first and reads state inside the lock. Stale takeover creates an exclusive `controller.lock.takeover` guard with `O_EXCL` and writes its own pid/host/token/start-time. Only the guard holder re-reads the lock, confirms the same stale token, unlinks it, and retries creation. Any existing guard makes every other contender fail closed: there is no automatic reclaim, including when the lock is absent and a fresh lock was just created. The halt names the guard path and recorded owner when readable and instructs the operator to inspect the guard and lock and remove the guard manually. The creator removes only its own guard in `finally`, after verifying the guard still carries its token. This deliberately leaves manual recovery after a crashed takeover; any automatic reclaim would reintroduce a check-then-unlink race that can delete a replacement guard. If a fresh acquisition finds a leftover guard, it removes only the lock it just created before halting, leaving the guard intact for inspection.

### 7. Containment and persistence

`propagate_pending_containment` repeats its scan until no pending spec changes. `read_state` fails closed when the primary snapshot is unreadable and never auto-loads the older backup, which could roll back persisted repair budgets or completed work; the backup is left for manual recovery. Both attempt append helpers flush and fsync. `tree_digest` hashes untracked, non-ignored file contents; ignored files are documented as outside the read-only digest.

## Project Structure

### Documentation

```text
specs/006-audit-hardening/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code

```text
src/dag/state/journal.py       # tail repair before append
src/dag/state/reconcile.py     # prefix, reset reconciliation, integration provenance
src/dag/state/lock.py          # mutually exclusive takeover; guard removal by creator only
src/dag/state/store.py         # fail-closed snapshot read; backup is manual only
src/dag/repair/ladder.py       # prefixed Tier 2 reset/containment
src/dag/git/branches.py        # integration ownership check
src/dag/git/repo.py            # artifact exclusion, untracked digest
src/dag/execution/tasks.py     # fsynced attempts, prefixed branch use through reconcile
src/dag/runner.py              # locked resume, ownership, prefix, failpoint
src/dag/scheduler.py           # containment fixed point
README.md                      # read-only digest scope
tests/unit/test_journal.py
tests/unit/test_lock.py
tests/unit/test_reconcile.py
tests/unit/test_scheduler.py
tests/unit/test_state_store.py
tests/unit/test_git_repo.py
tests/integration/test_git_ops.py
tests/integration/test_resume_boundaries.py
tests/integration/test_repair_and_containment.py
```

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Truncating a valid event | Validate the final fragment first; only truncate when it is not a complete `JournalEvent`; terminate valid records that only lack a newline. |
| Tier 2 reset loses a genuinely passing commit | The reset only accepts the recorded integration head and is already the controller's deliberate clean-slate action; update `lastPassing` only to that head. |
| Foreign branch refusal blocks legitimate resume | Ownership is refused only for `pending` specs; `running` specs keep the existing last-passing ancestry check. |
| Artifact exclusion hides wanted files | Only `.dag/runs` is unstaged after `git add -A`, matching the existing cleanliness ignore prefix; the working tree is untouched. |
| Backup fallback rolls back budgets or completed work | Never auto-load the backup; an unreadable primary halts with its path and manual-recovery guidance, preserving monotonic budgets. |
| Takeover guard crash leaves a blocker | Accept manual recovery: any existing guard fails closed with the guard path, recorded owner, and inspect/remove instructions. Only the creator removes its own token-matching guard. This avoids the check-then-unlink race that can delete a replacement guard; the remaining risk is that a crashed takeover needs an operator to remove a stale guard. |
| Digest cost on large untracked trees | Hash only untracked, non-ignored files; ignored directories such as caches are excluded. |

## Completion Gate

- Each prioritized finding has a deterministic regression that fails against the prior behavior or is grounded in the preserved reproducer.
- `python -m pytest -q`, `ruff check .`, and `mypy src` pass.
- `AUDIT-TODO.md` is updated with fixed/deferred findings, verification evidence, and rationale.
- No project commit or push.
