# Feature Specification: Durable Git Commit Failure Recovery

**Feature Branch**: `005-git-commit-failure-recovery`

**Created**: 2026-12-10

**Status**: Implemented; revision 3 adds recoverable Tier 1 fixer commits

**Input**: Preserved live run `specs/004-provider-activity-heartbeat/live-evidence/failed-run-live-e2e-05/`, run `run-live-e2e-05`. Task planning and coding succeeded, the task's local check passed, and the disposable clone had no Git author identity. `git commit` failed with `Author identity unknown`. The CLI returned exit `6`, but `run-state.json` stayed `runStatus = "running"`, no terminal report was written, the staged change and the started attempt record were left behind, and resume could not continue even after an identity was configured.

## Problem Statement

A Git commit is the durability boundary for a passing task. When `GitRepo.commit_all` fails, the `GitError` propagates through `execute_task_plan`, the runner, and into the CLI. The CLI prints a structured error, but the run's persisted state is never finalized. Three things are therefore untrue or unusable:

1. **Status is untrue.** `run-state.json` still says `running` although no controller is executing the run.
2. **No terminal report exists.** `status` and `report` cannot describe the stopped run, and no unresolved-error record exists.
3. **Resume is unsafe or impossible.** The attempt record has `outcome = null`, so reconciliation treats the run as having an unproven worker outcome and halts again even after `--acknowledge-worker-stopped` is supplied. The staged tree is the only copy of the accepted work.

The preserved run also shows the distinction that must drive recovery:

- The commit command exited non-zero **and** `HEAD` stayed on the recorded start commit, so no commit exists. This is a **known failed commit**.
- If `HEAD` had moved, or might have moved, a commit could exist. That is an **ambiguous commit** and must never be auto-resolved.

## User Scenarios & Testing

### User Story 1 - A known failed commit halts truthfully and stays recoverable (Priority: P1)

An operator runs a build in a repository whose Git identity is missing. A task produces a passing check and a staged diff, then `git commit` fails. The run must stop with an explicit halted status, a terminal report naming the Git failure, an attempt record with a terminal `commit-failed` outcome, and the accepted staged work retained. It must not consume Tier 1, Tier 2, or additional model attempts.

**Why this priority**: This is the demonstrated defect. Without it, operators see `running` forever and cannot resume.

**Independent Test**: Create a real temporary Git repository, keep the fixture identity for the initial commit, then remove local identity, disable auto-detection, and run the deterministic fake-provider build. Assert exit `6`, `runStatus = "halted"`, a terminal report, a terminal `commit-failed` attempt, a retained staged tree, and unchanged repair budgets.

### User Story 2 - Resume completes the retained work after identity is configured (Priority: P1)

After the operator configures `user.name` and `user.email`, `dag resume` must commit exactly the retained, already-checked tree without calling the model again, then continue the remaining tasks, gates, review, and merge. Attempt and repair counters must be preserved.

**Independent Test**: Resume the halted run from User Story 1. Assert exit `0`, the spec becomes `done`, exactly one new commit carries the retained diff, no new `coder` call is made for the recovered task, the task's attempt count stays at one, and Tier 1/Tier 2 counters stay at zero.

### User Story 3 - Ambiguity never destroys unproven work (Priority: P1)

If the repository state no longer matches the recorded failed-commit evidence (HEAD moved, the staged digest changed, unstaged edits, or untracked files appeared), resume must refuse to commit, halt with a `COMMIT_AMBIGUOUS` explanation, and leave the working tree untouched for human inspection.

**Independent Test**: Halt a run with a known failed commit, edit a staged file without staging it, configure identity, and resume. Assert the run halts as ambiguous, no new commit exists, and the edited file content is preserved byte-for-byte.

### User Story 4 - A Tier 1 fixer commit failure is durably recoverable (Priority: P1)

A spec gate or diff review fails, the Tier 1 fixer writes a tactical patch, and its commit fails because Git is still misconfigured. The run must halt with a terminal report and retain both the staged fix and the already-reserved Tier 1 budget. On resume, the runner must commit exactly that retained fixer tree without calling the fixer again, without reserving another Tier 1 fix, and without resetting the budget. An ambiguous fixer outcome must halt untouched.

**Why this priority**: The reserved budget is persisted before the fixer runs, so losing or resetting the fixer tree silently changes the cost and can repeat a model call. This path was documented but untested in revision 2.

**Independent Test**: Run a deterministic build whose first diff review is rejected, so the Tier 1 fixer patches and stages a file; intercept only the `tier1 fix` commit and fail it with an unchanged `HEAD`. Assert a `commit-failed` `tier1-fix` attempt, exit `6`, halted state/report, retained staged fix, and `tier1FixesUsed = 1`. Resume with the commit failing again, then let it succeed. Assert exactly one recovered `tier1 fix 1` commit, no second `tier1-fixer` provider call, no additional budget reservation, `tier1FixesUsed = 1`, and a completed run.

### Edge Cases

- `git commit` exits non-zero but `HEAD` advanced: accept the commit only when the checked-out branch is unchanged, the new `HEAD` is a single commit whose parent is the recorded start head, the new commit's tree equals the tree staged before the attempt, and no staged changes remain; otherwise halt as ambiguous.
- `git commit` times out or its `HEAD` cannot be verified: ambiguous, always halt, never reset. A timed-out or launched commit may still be running, so a moved `HEAD` alone is never accepted.
- `HEAD` moved to unrelated history, including a commit with a different tree, a different parent, or on a different branch: ambiguous; never treat a clean index as proof that the intended commit exists.
- An `attempts.jsonl` record already has `outcome = "commit-unknown"`: resume must halt without touching the tree.
- The `spec/<id>` branch is no longer checked out and `checkout` would need a dirty-tree overwrite: the existing clean-tree guard refuses and the run halts without data loss.
- A retry commit fails again (identity still missing): halt again with a fresh terminal report; do not append a second model attempt or alter budgets.
- A task commit failure must not be routed into the Tier 1 fixer ladder; a model patch cannot repair the environment.
- A Tier 1 fixer commit failure must append a terminal `tier1-fix` attempt with `commit-failed` or `commit-unknown`, keep the reserved budget, halt with a terminal report, and retain the staged fix.
- Resuming a Tier 1 fixer commit failure must re-commit only the retained fixer tree when the expected branch, `HEAD`, staged digest, and clean unstaged/untracked state all match; it must not call the fixer or reserve another budget.
- A changed retained fixer tree, an unknown outcome, or a moved unrelated `HEAD` must halt as `COMMIT_AMBIGUOUS` without reset, clean, checkout, or commit.

## Requirements

### Functional Requirements

- **FR-001**: `GitRepo.commit_all` MUST record `HEAD`, the checked-out branch, and the staged tree before committing, verify `HEAD` after a failed commit, and distinguish a known failure (`HEAD` unchanged) from an ambiguous outcome. A moved `HEAD` MUST be accepted only when the branch is unchanged, the new commit's parent is the recorded start head, its tree equals the pre-attempt staged tree, and no staged changes remain.
- **FR-002**: A known failed task commit MUST append a terminal `AttemptRecord` with outcome `commit-failed`, the recorded start head, the staged diff digest, the check result, and the Git error summary.
- **FR-003**: An ambiguous commit MUST append a terminal `AttemptRecord` with outcome `commit-unknown` and MUST NOT reset, clean, or commit the working tree. A timeout MUST be ambiguous regardless of the observed `HEAD`.
- **FR-004**: The runner MUST halt the run and write `report.json` and `report.md` before a commit failure escapes, so `runStatus` is terminal and the report names the failure.
- **FR-005**: A task commit failure MUST NOT consume a task retry, a Tier 1 fix, or a Tier 2 rebuild; the task's used-attempt counter and both repair counters MUST survive the halt. A Tier 1 fixer commit failure keeps its already-reserved fix (FR-016) but consumes nothing further.
- **FR-006**: On resume, a known failed commit MUST be retried only when the expected spec branch is checked out, `HEAD` equals the recorded start head, the staged diff digest equals the recorded digest, there are no unstaged tracked changes, and there are no untracked files.
- **FR-007**: A successful resume commit MUST reuse the retained tree, mark the task passed, record the commit in state, plan, journal, and result, and continue the normal pipeline without another model call for that task.
- **FR-008**: Any mismatch or unknown outcome during resume MUST halt with a `COMMIT_AMBIGUOUS` error and leave the tree and branches unchanged.
- **FR-009**: A human commit of the retained tree MUST be recognized only when the expected branch is checked out, `HEAD` advanced to a single commit whose parent is the recorded start head, no staged, unstaged, or untracked changes remain, and the committed diff digest equals the recorded digest; otherwise the run halts as ambiguous.
- **FR-010**: Tier 1 fixer commit failures and any other unexpected `GitError` during spec build MUST also produce a terminal report and halt.
- **FR-011**: The attempt schema and runtime model MUST accept `commit-failed` and `commit-unknown` outcomes.
- **FR-012**: No check, gate, review, acceptance rule, or budget may be weakened.
- **FR-013**: The staged commit digest MUST include binary content (`--binary`), so a binary change cannot compare equal to a different binary change, and the resume-time committed-diff digest MUST use the same representation.
- **FR-014**: Any ambiguous classification MUST preserve the working tree, index, branch refs, and commits exactly as found; no reset, clean, checkout, or commit may run on that path.
- **FR-015**: A Tier 1 fixer commit failure MUST append a terminal `AttemptRecord` with `kind = "tier1-fix"`, the reserved attempt number, the recorded start head, the staged diff digest, and `commit-failed` or `commit-unknown`, before the error propagates.
- **FR-016**: A Tier 1 fixer commit failure MUST leave the reserved `tier1FixesUsed` value persisted and MUST NOT reserve another Tier 1 or Tier 2 budget, reset it, or increment a task attempt.
- **FR-017**: On resume, a pending known Tier 1 fixer commit MUST be re-committed only when the expected spec branch is checked out, `HEAD` equals the recorded start head, the staged diff digest equals the recorded digest, there are no unstaged tracked changes, and there are no untracked files.
- **FR-018**: Tier 1 recovery MUST NOT call the fixer provider and MUST record the recovered commit so the same retained attempt is not committed twice.
- **FR-019**: A human commit of the retained Tier 1 tree MUST be recognized only by the same single-parent, digest, branch, and clean-state proof used for task commits; any mismatch or `commit-unknown` MUST halt with `COMMIT_AMBIGUOUS` without reset, clean, checkout, or commit.

### Key Entities

- **CommitOutcome**: Known failure, applied-despite-error, or ambiguous, derived from `HEAD` movement and staged-state inspection.
- **AttemptRecord**: Durable per-attempt evidence; gains terminal `commit-failed` and `commit-unknown` outcomes.
- **RunState**: Must transition to `halted` with a precise `haltReason`, never remain `running` after the controller stops.
- **FinalReport**: Must exist for the halted run and list the commit failure under unresolved errors.
- **Tier1CommitEvidence**: The latest `tier1-fix` attempt plus the reserved attempt number defines a pending retained fixer commit; a later terminal record or a recovery journal event resolves it.

## Success Criteria

- **SC-001**: A real temporary Git repository regression reproduces the missing-identity commit failure and proves truthful halted state, terminal report, retained staged work, and unchanged budgets.
- **SC-002**: The same regression proves resume after identity configuration completes the run without a duplicate model attempt or reset work.
- **SC-003**: A second regression proves ambiguity halts without committing or destroying the operator's edit.
- **SC-004**: Focused tests, `ruff check .`, `mypy src`, and the full test suite pass.
- **SC-005**: The preserved `run-live-e2e-05` evidence is untouched; new evidence and results are recorded under this feature.
- **SC-006**: Regressions prove that a failed commit with a moved `HEAD` to unrelated work, a commit on another branch, or a timeout halts as `COMMIT_AMBIGUOUS` without resetting, that an unchanged `HEAD` is classified as a known failure, that resume refuses unrelated committed history, and that staged binary content is represented in the diff digest.
- **SC-007**: A real temporary-repository regression proves a Tier 1 fixer commit failure writes a terminal `tier1-fix` attempt and terminal report, retains the staged fix, persists `tier1FixesUsed = 1`, absorbs a second failed retry without a provider call or budget change, and recovers with exactly one fixer commit after the repository becomes writable.
- **SC-008**: Regressions prove an edited or unknown Tier 1 fixer outcome halts as `COMMIT_AMBIGUOUS` with the retained fix preserved, no provider call, no new commit, and no budget change.

## Assumptions

- Git guarantees that a non-zero `commit` with an unchanged `HEAD` created no commit ref; a failing hook that alters the worktree is still caught by the staged-digest and unstaged-change checks on resume. A moved `HEAD` proves nothing on its own and is accepted only by the full branch/parent/tree proof.
- The staged index survives an unclean process exit because Git writes the index durably.
- Committing the retained tree is safe only because the local check already passed for that exact diff and no new model output is trusted.
- The operator configures Git identity locally or globally before resuming; the tool does not invent an identity.
- No project commit or push is performed by this feature.
