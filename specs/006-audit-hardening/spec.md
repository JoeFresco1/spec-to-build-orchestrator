# Feature Specification: Audit Hardening for Durable Resume and Repository Ownership

**Feature Branch**: `006-audit-hardening`

**Created**: 2026-12-11

**Status**: Implemented; verified by focused regressions and the full suite

**Input**: `AUDIT-TODO.md` reproduced findings and review leads, plus the preserved EveryState reports and reproducers under `%TEMP%/everystate-spec2build/` and `%TEMP%/everystate-dag-audit/`.

## Problem Statement

The audit reproduced failures that can stop a run or weaken ownership guarantees even though merged work and repair budgets are meant to survive interruption:

1. A partial final journal record is tolerated on read but is not repaired before append, so the next append produces a malformed middle line.
2. A Tier 2 clean-slate reset moves `spec/<id>` to `integration` but leaves the previous passing commit and task plan in run state. Resume then halts with "lost its last passing commit" or executes the stale plan.
3. Repair and reconciliation hard-code `spec/` even when `run.spec_branch_prefix` is configured differently, causing duplicate coder calls and wrong parked branch names.
4. Run artifacts under `.dag/runs/` can be committed or deleted by a target repository that does not ignore them. A Tier 2 `git clean -fd` can even delete the live controller lock and state.
5. A pending spec is marked `running` before branch ownership is established, so an existing foreign `spec/<id>` branch can be reused, modified, and merged. An existing integration branch with unjournaled descendants is also accepted silently.
6. State is read before the controller lock, a stale takeover can unlink another contender's replacement lock, automatic guard cleanup can delete an active takeover guard, and containment propagation is a single pass that can miss transitive dependents in reverse-ordered resumed state.
7. Loading an older `run-state.bak.json` as an automatic fallback can roll persisted repair budgets and completed work backwards, resuming from stale state instead of failing closed.

## User Scenarios & Testing

### User Story 1 - A torn journal tail is repaired before the next append (Priority: P1)

After a crash during a journal write, resume must read the complete records, remove the incomplete final fragment (or terminate a complete record that only lacks its newline), and append the next event without corrupting the file.

**Independent Test**: Write two valid events, append a partial JSON fragment, then append a third event with a new `Journal` instance. Assert all three complete events read back in sequence.

### User Story 2 - Resume after a Tier 2 reset continues with a clean plan (Priority: P1)

When the controller crashes after `git reset --hard integration` but before re-planning, resume must not halt. It must recognize the controller's own reset, align the passing commit with integration, discard the stale task plan, and plan the spec again with the post-mortem.

**Independent Test**: Interrupt a failing spec at a new `after-tier2-reset` failpoint, assert the branch equals integration and the stale plan is gone, then resume and assert no "lost its last passing commit" halt and that the ladder proceeds to containment with one Tier 2 rebuild used.

### User Story 3 - Configured spec branch prefixes are used everywhere (Priority: P1)

With `run.spec_branch_prefix = "specbranch"`, resume must reconcile task attempts against `specbranch/<id>`, reset and park the same branch, and not re-run already committed tasks.

**Independent Test**: Interrupt after a task commit with a non-default prefix, resume, and assert the task was coded once and the spec completes with exactly one commit per task.

### User Story 4 - Target repository run artifacts are never committed or cleaned (Priority: P1)

In a repository without `.dag/runs/` ignore rules, staging a task must not add run state, journal, evidence, or the controller lock to the commit. A reset or retry clean must not delete `.dag/runs/`.

**Independent Test**: Create an unignored `.dag/runs/run-x/state.json`, call `stage_all`, and assert nothing under `.dag/runs/` is staged; call `clean_untracked` and assert the file still exists.

### User Story 5 - Foreign branches are never adopted (Priority: P1)

A new pending spec with an existing `spec/<id>` branch must halt without checking out or committing that branch. A new run must refuse an existing integration branch that is not exactly at the recorded base commit.

**Independent Test**: Pre-create a foreign spec branch with an extra commit and build; assert the run halts, the branch head is unchanged, and nothing is merged. Pre-create an integration branch with a descendant commit and assert integration setup refuses it. Also assert reconciliation halts on an unjournaled integration descendant.

### User Story 6 - Resumed state is revalidated under the lock and containment converges (Priority: P2)

Resume must read the durable state only after acquiring the controller lock, so a controller that finished while another was starting cannot be overwritten by an older snapshot. Containment propagation on resumed state must reach a fixed point regardless of spec list order. A stale lock takeover must be mutually exclusive.

**Independent Test**: Simulate a competing controller completing the run during lock acquisition and assert resume returns the completed state without a provider call. A reverse-ordered state with a failed spec must block all transitive dependents in one propagation call. Any existing takeover guard, including one left by a dead owner or found when the lock is free, must halt acquisition without being removed; the operator must inspect the recorded owner and remove the guard manually.

## Requirements

### Functional Requirements

- **FR-001**: `Journal.append` MUST repair an unterminated final record before appending: an invalid/incomplete fragment is truncated to the last complete newline, and a valid record missing only its newline is terminated. Reads after append MUST see a contiguous sequence.
- **FR-002**: `reset_for_tier2` MUST use the configured spec branch prefix, reset the branch, align `lastPassingCommitSha` and `commitSha` with the recorded integration head, delete the stale task plan, and persist that state before journaling the reset as applied.
- **FR-003**: Reconciliation of an open `reset-spec` intent MUST apply the same state alignment and plan removal when the branch head matches the recorded reset target.
- **FR-004**: The runner MUST expose a deterministic `after-tier2-reset` failpoint for crash/resume tests.
- **FR-005**: Tier 2 reset, containment, task-commit reconciliation, and Git reconciliation MUST derive spec branch names from the configured `run.spec_branch_prefix`.
- **FR-006**: `GitRepo.stage_all` MUST exclude `.dag/runs/` and `GitRepo.clean_untracked` MUST preserve `.dag/runs/`, so run artifacts are neither committed nor deleted.
- **FR-007**: A pending spec MUST NOT be marked `running` until the runner verifies that its spec branch does not already exist. If it exists, the run MUST halt without checking out, modifying, or merging it.
- **FR-008**: `create_or_reuse_integration` MUST accept an existing integration branch only when its head equals the recorded base commit for a new/planned run; otherwise it MUST refuse.
- **FR-009**: Reconciliation MUST halt if the integration branch advances to an unjournaled descendant, except when an in-flight final-fix merge provides branch evidence.
- **FR-010**: `Runner.resume` MUST acquire the controller lock before reading `run-state.json` and MUST use that locked snapshot for terminal checks, reconciliation, and the run loop.
- **FR-011**: Stale lock takeover MUST be mutually exclusive. Only one contender may remove a stale lock, and a takeover guard MUST prevent a second contender from unlinking the replacement. No process may automatically remove a takeover guard it did not create, including after a fresh lock acquisition; only the guard creator may remove its own guard in `finally`, and only when the guard still carries its token. If any guard already exists, acquisition MUST halt with the guard path, recorded owner when readable, and explicit instructions to inspect the owner and remove the guard manually; an unreadable guard MUST also fail closed with the same manual-recovery guidance and MUST NOT permit concurrent takeover.
- **FR-012**: `propagate_pending_containment` MUST iterate to a fixed point so reverse-ordered resumed specs cannot leave a transitive dependent pending.
- **FR-013**: `read_state` MUST fail closed when the primary snapshot is unreadable and MUST NOT auto-load `run-state.bak.json`, because that snapshot may predate durable budget reservations or completed work. The backup is manual recovery evidence only. Attempt records MUST be fsynced before use as recovery evidence.
- **FR-014**: The read-only tree digest MUST include the content of untracked, non-ignored files; ignored-file changes remain explicitly outside the digest and MUST be documented.
- **FR-015**: No scheduling, gate, review, budget, or ownership rule may be weakened. Completed work stays on the run integration branch; no automatic merge to the operator branch.

### Key Entities

- **Journal tail**: The final bytes of `events.jsonl`, either a complete record plus newline, a complete record missing its newline, or an incomplete fragment.
- **Tier 2 reset intent**: A journaled `reset-spec` operation whose applied state must be re-established after a crash.
- **Spec branch ownership**: Pending specs own no branch until the run creates it; running specs own the branch recorded after their start transition.
- **Takeover guard**: A transient exclusive file, carrying owner pid/host/token/start-time, used to serialize stale lock removal. Any existing guard, including one left by a dead owner or found while the lock is free, is a fail-closed manual-recovery boundary; only its creator may remove it. An interrupted takeover therefore requires the operator to inspect the guard and lock, confirm no controller is running, and remove the guard manually.
- **Backup snapshot**: The previous `run-state.bak.json`, retained for manual recovery only and never loaded automatically because it may be stale.
- **Containment closure**: The fixed-point set of transitive dependents that must be `blocked` after a failure.

## Success Criteria

- **SC-001**: Regression tests reproduce each prioritized failure against the prior behavior or a direct probe and pass after the fix.
- **SC-002**: Tier 2, prefix, artifact, ownership, stale-state, lock, containment, persistence, and read-only digest regressions run deterministically without a real model.
- **SC-003**: `python -m pytest -q`, `ruff check .`, and `mypy src` pass.
- **SC-004**: `AUDIT-TODO.md` records fixed, deferred, verification, and rationale truthfully, including unaddressed high findings.
- **SC-005**: No commit or push is performed.

## Assumptions

- The temporary EveryState reports and reproducers remain valid evidence; this feature copies their conclusions into durable regressions rather than re-running the model checker.
- Existing run state remains schema version 1; no new persisted field is required.
- The target repository may have no ignore rules, so artifact hygiene must be enforced by the runner rather than by trusting `.gitignore`. A force-added tracked file under `.dag/runs/` is treated the same as an untracked artifact.
- Repair budgets are immutable across resume and are not reset by any change in this feature. Resuming from an older backup is not a safe replay, so unreadable primary state halts instead.
- A crashed takeover can leave a guard that blocks acquisition until the operator removes it. This is accepted as the remaining fail-closed risk: automatic reclaim of any kind reintroduces a check-then-unlink race that can delete another controller's guard.
