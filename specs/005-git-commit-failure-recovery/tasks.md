# Tasks: Durable Git Commit Failure Recovery

**Input**: Design documents from `specs/005-git-commit-failure-recovery/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md)

**Tests**: Required. The real-repository regression must demonstrate the current escape before the fix and the new contract after it.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase.
- **[Story]**: Maps to the user story in `spec.md`.
- Every task names the exact file it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests, `specs/005-git-commit-failure-recovery/evidence/` for results.

---

## Phase 1: Evidence and red regression

- [x] T001 Copy or reference the preserved `run-live-e2e-05` state, journal, attempt record, patch, and Git error log into `specs/005-git-commit-failure-recovery/evidence/preserved-run-live-e2e-05/` without modifying the originals
- [x] T002 [US1] Add `tests/integration/test_commit_failure_recovery.py` with a real temporary repository helper that clears identity and sets `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM`/`GIT_CONFIG_NOSYSTEM` plus `user.useConfigOnly`
- [x] T003 [US1] Add the missing-identity build regression asserting exit `6`, `runStatus = "halted"`, terminal report, `commit-failed` attempt, retained staged tree, `attemptsUsed == 1`, and Tier 1/Tier 2 zero
- [x] T004 [US1][US2][US3] Capture the pre-fix escape with a real temporary-repository probe (state stayed `running`, no report, no terminal outcome, resume blocked) in `specs/005-git-commit-failure-recovery/evidence/red-regression.log`

## Phase 2: Classification and durable halt

- [x] T005 [US1] Add `GitCommitError` with `known`/`head` and codes `COMMIT_FAILED`/`COMMIT_AMBIGUOUS` to `src/dag/errors.py`
- [x] T006 [US1][US3] Update `GitRepo.commit_all` in `src/dag/git/repo.py` to verify `HEAD` before and after a failed commit, return an applied commit, and classify known versus ambiguous outcomes
- [x] T007 [US1][US3] Add `commit-failed` and `commit-unknown` to `src/dag/models/attempt.py` and `specs/001-spec-build-orchestrator/contracts/attempt.schema.json`
- [x] T008 [US1][US3] In `src/dag/execution/tasks.py`, catch `GitCommitError` around the task commit, append the terminal attempt record, persist the plan (`status = "failed"`, `attemptsUsed`), journal the outcome, and re-raise without reset or clean
- [x] T009 [US1][US3] In `src/dag/runner.py`, guard `Runner._build_spec` so `GitCommitError` and other unexpected `GitError` halt the run and write the terminal report before propagating
- [x] T010 [US1][US3] In `src/dag/cli.py`, add actionable next steps for `COMMIT_FAILED` and `COMMIT_AMBIGUOUS`
- [x] T011 [US1] Run the known-failure regression and record green output with the terminal state and report fields

## Phase 3: Safe resume and ambiguity

- [x] T012 [US2] In `src/dag/execution/tasks.py`, add deterministic resume recovery that re-commits only when `HEAD`, the staged digest, the unstaged state, and the untracked state all match the recorded `commit-failed` attempt
- [x] T013 [US2] Verify recovery marks the task passed, updates state/plan/journal/result, makes no provider call, and keeps the attempt and repair counters
- [x] T014 [US3] Make `commit-unknown` and any mismatch during recovery raise `COMMIT_AMBIGUOUS` without modifying the tree
- [x] T015 [US2] Add the follow-up resume regression asserting exit `0`, one recovered commit with the retained diff, no duplicate `coder` call, and Tier 1/Tier 2 zero
- [x] T016 [US3] Add the ambiguity regression asserting `COMMIT_AMBIGUOUS`, no new commit, and preserved operator edit
- [x] T017 [US2] Confirm a repeated retry while identity is still missing halts again without a second model attempt or budget change
- [x] T024 [US3] Recognize a human commit of the retained tree only when the committed diff digest matches and no staged/unstaged/untracked changes remain; add the manual-resolution regression

## Phase 4: Verification

- [x] T018 [P] Run the focused regression file and record the result in `specs/005-git-commit-failure-recovery/evidence/focused-regression.log`
- [x] T019 [P] Run `ruff check .` and record the result
- [x] T020 [P] Run `mypy src` and record the result
- [x] T021 Run `python -m pytest -q` and record the full-suite result in `specs/005-git-commit-failure-recovery/evidence/full-suite.log`
- [x] T022 Verify the preserved `run-live-e2e-05` evidence is byte-identical and record the check
- [x] T023 Write `specs/005-git-commit-failure-recovery/completion-report.md` with exact commands, results, evidence paths, and limitations

## Phase 5: Independent-review hardening

- [x] T025 [US3] In `src/dag/git/repo.py`, make any raised commit error (timeout or launch failure) `COMMIT_AMBIGUOUS` without inspecting or trusting `HEAD`
- [x] T026 [US3] In `src/dag/git/repo.py`, accept a moved `HEAD` only when the branch is unchanged, the new commit is a single child of the recorded start head, its tree equals the pre-attempt index tree, and the index is clean; otherwise `COMMIT_AMBIGUOUS`
- [x] T027 [US3] In `src/dag/git/repo.py` and `src/dag/execution/tasks.py`, compute staged and committed diff digests with `--binary` so binary content is part of the evidence
- [x] T028 [US3] In `src/dag/execution/tasks.py`, require the expected spec branch and a single-parent commit on resume before accepting a human commit
- [x] T029 [US3] Add real-repository regressions for moved `HEAD` to unrelated work, timeout with moved and unchanged `HEAD`, and the unchanged-`HEAD` known classification in `tests/integration/test_commit_failure_recovery.py`
- [x] T030 [US3] Add the applied-despite-error positive proof regression and the binary-digest regression
- [x] T031 [US3] Add the resume regression proving unrelated committed history is refused without a new commit or reset
- [x] T032 [P] Re-run the focused file, `ruff check .`, `mypy src`, and the full suite; record revision-2 evidence and update the completion report truthfully

## Phase 6: Tier 1 fixer commit recovery (revision 3)

- [x] T033 [US4] Add `src/dag/git/commit_recovery.py` with the shared retained-tree proof (branch, `HEAD`, staged digest, unstaged/untracked state, single-parent external proof) used by task and Tier 1 recovery
- [x] T034 [US4] Refactor `src/dag/execution/tasks.py` to use the shared proof without changing the task resume contract
- [x] T035 [US4] In `src/dag/repair/ladder.py`, append a terminal `tier1-fix` attempt with `commit-failed`/`commit-unknown`, start head, and digest when the fixer commit fails, then re-raise
- [x] T036 [US4] In `src/dag/repair/ladder.py`, add deterministic recovery for the latest failed Tier 1 fixer commit that reuses the retained tree without a provider call or budget reservation
- [x] T037 [US4] In `src/dag/runner.py`, resolve a pending Tier 1 fixer commit before executing tasks or entering the repair ladder; terminal reporting stays in `_build_spec`
- [x] T038 [US4] In `tests/integration/test_commit_failure_recovery.py`, add real-repository regressions for the known Tier 1 commit failure, the failed retry, safe recovery with no duplicate fixer/budget, the manual commit, and the ambiguous edited/timed-out fixer outcome
- [x] T039 [P] Re-run the focused file, `ruff check .`, `mypy src`, and the full suite; record revision-3 evidence
- [x] T040 [US4] Update `specs/005-git-commit-failure-recovery/completion-report.md` with revision-3 changes, exact results, and remaining limitations

