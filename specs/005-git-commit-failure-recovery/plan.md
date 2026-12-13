# Implementation Plan: Durable Git Commit Failure Recovery

**Branch**: `005-git-commit-failure-recovery` | **Date**: 2026-12-10 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/005-git-commit-failure-recovery/spec.md` and the preserved `run-live-e2e-05` evidence.

## Summary

Classify a `git commit` failure deterministically at the repository boundary, record a truthful terminal attempt outcome before propagating, halt the run with a written terminal report, and recover exactly the retained, already-checked staged tree on resume. A task commit failure is not a model failure, so it never consumes retries or repair budgets and never enters the Tier 1 fixer ladder.

Revision 3 extends the same contract to the Tier 1 fixer commit path. The fixer budget is already reserved before the model call, so a failed fixer commit persists a terminal `tier1-fix` attempt and on resume re-commits the retained fixer tree without another provider call, another budget reservation, or a budget reset.

Two outcomes are persisted:

- `commit-failed`: Git proved `HEAD` did not move, so no commit exists and the staged tree is intact.
- `commit-unknown`: the commit may exist or the tree cannot be proven unchanged; never auto-resolve.

## Technical Context

**Language/Version**: Python 3.12+, mypy strict.

**Primary Dependencies**: Existing `subprocess` Git wrapper, Pydantic models, `pytest`, and the deterministic fake provider. No new dependency.

**Storage**: `attempts.jsonl` gains two literal outcomes; `run-state.json`, the task plan, the journal, and the report use existing fields. The attempt JSON contract is extended with the two outcomes.

**Testing**: Real temporary Git repositories in `tests/integration/test_commit_failure_recovery.py`; focused schema and state assertions reuse existing fixtures.

**Target Platform**: Windows and POSIX. The observed failure was on Windows; the logic is platform-independent.

**Project Type**: Single-project Python CLI with an importable core.

**Constraints**: No check, gate, review, or budget weakening. Never reset or clean unproven work. No automatic merge to the operator branch. No model call for a deterministic commit recovery.

**Scale/Scope**: `src/dag/errors.py`, `src/dag/git/repo.py`, `src/dag/git/commit_recovery.py`, `src/dag/execution/tasks.py`, `src/dag/repair/ladder.py`, `src/dag/runner.py`, `src/dag/cli.py`, `src/dag/models/attempt.py`, `specs/001-spec-build-orchestrator/contracts/attempt.schema.json`, and focused tests.

## Constitution Check

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | Commit classification and recovery are code | PASS | `HEAD` and staged-state comparisons decide every branch; no model is involved. |
| II. Bounded Model Responsibilities | No new model use | PASS | Recovery reuses the checked diff and calls no provider. |
| III. Just-In-Time Spec Execution | No scheduling change | PASS | Only failure containment and resume within the existing spec loop change. |
| IV. Durable State and Bounded Recovery | Counters preserved; no reset of unproven work | PASS | The plan persists `attemptsUsed` at failure; Tier 1/Tier 2 stay untouched; ambiguous trees are never reset. |
| V. Evidence-Based Acceptance | No acceptance weakening | PASS | The original local check evidence and digest gate the recovery commit. |
| VI. Small, Typed Components | Focused changes | PASS | One typed error, one classification change, one recovery helper, one runner guard. |

## Project Structure

### Documentation (this feature)

```text
specs/005-git-commit-failure-recovery/
├── spec.md
├── plan.md
├── tasks.md
└── evidence/
```

### Source Code (repository root)

```text
src/dag/errors.py                     # GitCommitError with known/ambiguous classification
src/dag/git/repo.py                   # commit_all verifies HEAD before/after failure
src/dag/git/commit_recovery.py        # shared retained-tree proof for task and Tier 1 recovery
src/dag/models/attempt.py             # commit-failed / commit-unknown outcomes
src/dag/execution/tasks.py            # terminal attempt record + deterministic task resume commit
src/dag/repair/ladder.py              # terminal tier1-fix commit evidence on failure
src/dag/runner.py                     # halt + terminal report; Tier 1 recovery before repair
src/dag/cli.py                        # actionable next steps for commit error codes
specs/001-.../contracts/attempt.schema.json
tests/integration/test_commit_failure_recovery.py
```

## Design

### 1. Repository boundary

`GitRepo.commit_all` records `HEAD`, the checked-out branch, and the index tree (`git write-tree`) before committing. On any raised `GitError` from the commit command (timeout, launch failure) it raises `GitCommitError(known=False)` immediately: a timed-out process may still be running, so nothing about the result is proven and no `HEAD` inspection can make it safe. On a non-zero exit it re-reads `HEAD`:

- `HEAD` unchanged: raise `GitCommitError(known=True)` with the Git output.
- `HEAD` advanced: return the new head only when **all** of these hold: the checked-out branch is unchanged; the new head is a single commit whose parent is the recorded start head; its tree equals the pre-attempt index tree; no staged changes remain. Otherwise raise `GitCommitError(known=False)`.
- `HEAD` unreadable: raise `GitCommitError(known=False)`.

A clean index alone is not proof: it only shows the index matches whatever commit `HEAD` now points at, which may be unrelated work from another process.

`GitCommitError` is a `GitError` subclass carrying `known` and the proven `head`, with codes `COMMIT_FAILED` (known) and `COMMIT_AMBIGUOUS` (unknown). Both keep exit code `6`.

### 2. Task execution

When the local check passed and a commit is attempted, a `GitCommitError` is caught before the normal terminal record is written. The task appends a terminal `AttemptRecord` (`commit-failed` or `commit-unknown`, end head, diff digest, check result, Git summary), persists `taskState.status = "failed"` and `attemptsUsed`, writes the plan, journals the outcome, and re-raises. No reset or clean occurs.

### 3. Resume recovery

A single helper in `src/dag/git/commit_recovery.py` proves and applies a retained tree so task and Tier 1 recovery cannot drift:

- Refuse unless the expected spec branch is checked out, there are no unstaged tracked changes, and there are no untracked files.
- If `HEAD == startHead`, require the staged diff digest to equal the recorded digest, then commit and return the new head.
- If `HEAD` advanced, accept only a single commit whose parent is `startHead`, with no staged changes, whose committed `startHead..HEAD` diff digest matches the recorded digest. Return it as an external (human) resolution.
- Any mismatch raises `COMMIT_AMBIGUOUS`; the helper never resets, cleans, checks out, or commits on that path.

At the start of each task, before invoking the worker, the executor reads the latest attempt for that task:

- `commit-unknown`: raise `COMMIT_AMBIGUOUS` with an inspection instruction.
- `commit-failed`: run the shared proof. On success, record pass bookkeeping, journal `task-commit-recovered` or `task-commit-recovered-external`, and continue. No provider call and no attempt increment.

Digests use `git diff --binary` on both the staged path and the committed-diff comparison, so binary content is part of the evidence rather than collapsing to "files differ".

If the retry commit fails again, journal `task-commit-retry-failed` and re-raise; the runner halts again.

### 3a. Tier 1 fixer commit recovery

`invoke_tier1_fixer` captures `startHead` and the staged digest before committing. On `GitCommitError` it appends a terminal `AttemptRecord(kind="tier1-fix")` with the reserved attempt number, start head, digest, `endHead`, and `commit-failed`/`commit-unknown`, journals the outcome, and re-raises. The budget was reserved before the provider call, so it stays persisted exactly once.

Before executing tasks, `Runner._execute_and_repair` asks the ladder to resolve the latest `tier1-fix` attempt:

- No record, or the latest outcome is not a commit failure: continue normally.
- `commit-unknown`: raise `COMMIT_AMBIGUOUS` unchanged.
- `commit-failed`: run the shared retained-tree proof with the recorded attempt message. On success, append a terminal `passed` `tier1-fix` record for the same attempt number and journal `tier1-fix-commit-recovered` (or `-external`). No provider call, no budget reservation, no duplicate commit.

After recovery the normal gate and diff review run; if they fail, the remaining repair budget may be used without re-committing the recovered attempt.

### 4. Runner and CLI

`Runner._build_spec` wraps `_execute_and_repair` in a guard: any `GitCommitError` or other unexpected `GitError` that reaches it triggers `_halt_run` (state, report JSON, report Markdown, journal) and then re-raises, so the CLI reports `COMMIT_FAILED` or `COMMIT_AMBIGUOUS` with exit `6`. `_next_action` names the identity fix and the manual inspection step.

### 5. Regression tests

Real temporary repository, fake deterministic provider:

1. **Known failure**: remove local identity, set `user.useConfigOnly`, run build. Assert exit `6`, halted state and report, `commit-failed` attempt, retained staged file, plan `attemptsUsed == 1`, Tier 1/Tier 2 zero, and CLI `status`/`report` truthfulness.
2. **Safe resume**: configure identity, resume. Assert exit `0`, spec `done`, one recovered commit containing the retained file, no second `coder` call for the recovered task, and counters unchanged.
3. **Ambiguity**: after a known failure, edit a staged file, configure identity, resume. Assert `COMMIT_AMBIGUOUS`, halted state/report, no new commit, and the edit preserved.
4. **Moved HEAD to unrelated work**: intercept `git commit`, replace the branch with an unrelated commit and a clean index, then fail. Assert `COMMIT_AMBIGUOUS`, no reset, the unrelated commit and retained file preserved.
5. **Timeout**: intercept `git commit` to raise a timeout, both with an unchanged head and after racing a real commit. Assert `COMMIT_AMBIGUOUS` in both cases and no reset.
6. **Applied despite error**: intercept `git commit` to apply the exact staged tree and then fail. Assert the full proof accepts the commit.
7. **Unchanged head classification**: real missing identity with an unchanged head asserts `COMMIT_FAILED` (`known=True`).
8. **Unrelated committed history on resume**: commit different retained content by hand, then resume. Assert `COMMIT_AMBIGUOUS`, no extra commit, content preserved, plan still failed, budgets zero.
9. **Binary digest**: stage two different binary contents and assert the staged diff digests differ and include a binary patch.
10. **Tier 1 fixer commit failure**: force the first diff review to reject, intercept only the `tier1 fix` commit with an unchanged `HEAD`, and assert a terminal `tier1-fix` `commit-failed` attempt, exit `6`, halted state/report, retained staged fix, one Tier 1 provider call, and `tier1FixesUsed = 1`.
11. **Tier 1 safe resume**: retry while the fixer commit still fails, then restore commits and resume. Assert no second `tier1-fixer` call, no second budget reservation, exactly one `tier1 fix 1` commit, budget `1`, and a completed run.
12. **Tier 1 ambiguity**: edit the retained fixer tree or record a timed-out fixer commit, then resume. Assert `COMMIT_AMBIGUOUS`, preserved tree, no provider call, no new commit, and unchanged budget.

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Auto-committing operator edits on resume | Require digest equality, no unstaged tracked changes, and no untracked files; otherwise halt as ambiguous. |
| Accepting an unrelated moved-HEAD commit | Prove branch, single-parent descent from the start head, tree equality with the pre-attempt index, and a clean index; otherwise halt as ambiguous. |
| A timed-out commit that later lands | Never infer success from `HEAD` after a timeout; always halt as ambiguous and leave refs untouched. |
| Binary edits hidden by text diffs | Compute staged and committed digests with `git diff --binary`. |
| Losing accepted work on halt | Never reset or clean on the commit-failure path. |
| Duplicate model attempts | Run recovery before the attempt loop and skip the provider. |
| Budget reset on resume | Persist the plan at failure and never reserve Tier 1/Tier 2 for commit failures. |
| Ambiguous Git ref movement | Prefer `known=False` whenever `HEAD` cannot be proven unchanged. |
| Tier 1 fixer re-call after a failed commit | Record the terminal fixer attempt before propagating; recover the retained tree before the repair ladder, never call the provider. |
| Tier 1 budget double count or reset | The budget is reserved once before the fixer; recovery appends evidence only and never calls `reserve_tier1`/`reserve_tier2`. |
| Test depends on machine Git config | Set `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM` to empty files, clear identity, and enable `user.useConfigOnly`. |

## Completion Gate

- New regressions fail against the current behavior (no terminal state/report; resume blocked) or are written to assert the new contract before implementation.
- The Tier 1 regression demonstrates the revision-2 gap: no terminal fixer attempt and resume re-entering the repair ladder; after the fix it proves one retained-tree recovery with no duplicate fixer call or budget reservation.
- Focused tests pass with real Git repositories.
- `ruff check .`, `mypy src`, and `python -m pytest -q` pass.
- `run-live-e2e-05` evidence is preserved unchanged; new deterministic logs are recorded under `specs/005-git-commit-failure-recovery/evidence/`.
- No project commit or push.
