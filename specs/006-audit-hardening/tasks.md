# Tasks: Audit Hardening for Durable Resume and Repository Ownership

**Input**: Design documents from `specs/006-audit-hardening/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md)

**Tests**: Required for every prioritized finding.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase.
- **[Story]**: Maps to the user story in `spec.md`.
- Every task names the exact file it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests.

---

## Phase 1: Reproduced durability fixes

- [x] T001 [US1] Add tail repair to `Journal.append` in `src/dag/state/journal.py`; truncate an incomplete final fragment or terminate a valid unterminated record before appending
- [x] T002 [US1] Add torn-tail append regressions to `tests/unit/test_journal.py`
- [x] T003 [US2] In `src/dag/repair/ladder.py`, make `reset_for_tier2` delete the stale task plan, align `lastPassingCommitSha`/`commitSha` with integration, save state, and accept the configured prefix
- [x] T004 [US2] In `src/dag/state/reconcile.py`, reconcile an open `reset-spec` intent by applying the same commit/plan repair
- [x] T005 [US2] In `src/dag/runner.py`, pass the configured prefix and add the `after-tier2-reset` failpoint
- [x] T006 [US2] Add a Tier 2 reset resume regression to `tests/integration/test_repair_and_containment.py`
- [x] T007 [US3] In `src/dag/state/reconcile.py`, use the configured spec branch prefix for task-commit and Git reconciliation
- [x] T008 [US3] In `src/dag/repair/ladder.py`, use the configured prefix for reset and containment branch names
- [x] T009 [US3] Add a non-default-prefix crash/resume regression to `tests/integration/test_resume_boundaries.py`

## Phase 2: Repository ownership and artifact hygiene

- [x] T010 [US4] In `src/dag/git/repo.py`, remove `.dag/runs` from the index after `stage_all` and preserve it in `clean_untracked`
- [x] T011 [US4] Add unignored and force-added tracked run-artifact staging/cleanup regressions to `tests/integration/test_git_ops.py`
- [x] T012 [US5] In `src/dag/runner.py`, verify a pending spec branch does not exist before marking the spec running, and pass the ownership decision into `_build_spec`
- [x] T013 [US5] Add a foreign spec branch regression asserting halt without branch modification or merge
- [x] T014 [US5] In `src/dag/git/branches.py`, require an existing integration branch to equal the recorded base commit
- [x] T015 [US5] In `src/dag/state/reconcile.py`, halt on an unjournaled integration descendant unless an in-flight final-fix merge is evidenced
- [x] T016 [US5] Add existing-integration and unjournaled-descendant regressions to `tests/integration/test_git_ops.py` and `tests/unit/test_reconcile.py`

## Phase 3: Concurrency, closure, and persistence

- [x] T017 [US6] In `src/dag/runner.py`, acquire the controller lock before reading state in `resume`
- [x] T018 [US6] Add a competing-completion regression to `tests/integration/test_resume_boundaries.py`
- [x] T019 [US6] In `src/dag/state/lock.py`, serialize stale takeover through an exclusive takeover guard with owner metadata; fail closed whenever a guard already exists and never reclaim it automatically
- [x] T020 [US6] Add live, unreadable, dead-owner, and leftover-guard regressions to `tests/unit/test_lock.py`, asserting guard files remain intact until manual removal
- [x] T021 [US6] In `src/dag/scheduler.py`, iterate containment propagation to a fixed point
- [x] T022 [US6] Add a reverse-ordered resumed-state regression to `tests/unit/test_scheduler.py`
- [x] T023 [US6] In `src/dag/state/store.py`, fail closed on an unreadable primary snapshot instead of loading the older backup; fsync attempt records in `src/dag/execution/tasks.py` and `src/dag/repair/ladder.py`
- [x] T024 [US6] Add stale-budget coverage proving an older backup is not loaded in `tests/unit/test_state_store.py`
- [x] T025 [US6] In `src/dag/git/repo.py`, include untracked non-ignored content in `tree_digest`; document the ignored-file boundary in `README.md`
- [x] T026 [US6] Add an untracked-content tree-digest regression in `tests/unit/test_git_repo.py`

## Phase 4: Verification and audit record

- [x] T027 [P] Run the focused regressions and record exact results
- [x] T028 [P] Run `ruff check .` and record the exact result
- [x] T029 [P] Run `mypy src` and record the exact result
- [x] T030 Run `python -m pytest -q` and record the full-suite result
- [x] T031 Update `AUDIT-TODO.md` with fixed, deferred, verification, and rationale; include remaining high findings
- [x] T032 Confirm no commit or push was performed

## Phase 5: Review revision (2026-12-11)

- [x] T033 [US6] In `src/dag/state/store.py`, remove automatic backup fallback so an unreadable primary fails closed without rolling back budgets or completed work
- [x] T034 [US6] Replace backup-fallback coverage with a stale-budget regression in `tests/unit/test_state_store.py`; preserve the schema-version and corrupt-snapshot assertions
- [x] T035 [US6] In `src/dag/state/lock.py`, persist takeover-guard owner metadata, refuse any existing guard including after a fresh lock acquisition, remove only the creator's own token-matching guard, and fail closed with explicit inspect-owner/remove-manually instructions
- [x] T036 [US6] Add dead-owner, live-guard, unreadable-guard, and fresh-lock leftover-guard regressions in `tests/unit/test_lock.py`; assert the guard and existing stale lock remain unchanged and preserve the lock-unchanged assertions
- [x] T037 [US4] In `src/dag/git/repo.py`, unstage `.dag/runs` after `git add -A` so ignored or force-added tracked run artifacts cannot be committed
- [x] T038 [US4] Add a force-added ignored `.dag/runs` staging/cleanup regression in `tests/integration/test_git_ops.py`
- [x] T039 [US2] Review reset-intent crash boundaries: an intent recorded before the reset halts closed, and the post-reset windows are repaired idempotently; no additional code change was justified
- [x] T040 [P] Re-run focused durability/Git/lock/resume regressions and record exact results
- [x] T041 [P] Re-run `ruff check .`, `mypy src`, and the full `python -m pytest -q` suite; update `AUDIT-TODO.md`
- [x] T042 Confirm no commit or push was performed

## Phase 6: Manual-only takeover guard recovery (2026-12-11)

- [x] T043 [US6] In `src/dag/state/lock.py`, remove `_reclaim_stale_guard` and all automatic guard unlinking; halt on any existing guard with the guard path, readable owner, and inspect/remove-manually instructions
- [x] T044 [US6] In `src/dag/state/lock.py`, keep the fresh-lock guard check without deleting the guard, release only the just-created lock on halt, and remove only the creator's token-matching guard in `finally`
- [x] T045 [US6] In `tests/unit/test_lock.py`, replace dead-owner reclaim and fresh-lock clearing regressions with intact-guard halts, a manual-removal recovery path, and a successful-takeover guard-removal assertion
- [x] T046 Update `spec.md`, `plan.md`, `tasks.md`, and `AUDIT-TODO.md` with manual recovery behavior and the remaining risk that a crashed takeover needs an operator to remove the guard
- [x] T047 [P] Run the focused lock tests, `ruff check .`, `mypy src`, and the full `python -m pytest -q` suite; record exact results
- [x] T048 Confirm no commit or push was performed
