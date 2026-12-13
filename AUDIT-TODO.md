# Audit working list

Status: prioritized fixes implemented in `specs/006-audit-hardening/`, then revised on 2026-12-11 to fail closed on unreadable state and to treat every existing takeover guard as a manual-recovery boundary. Findings below are grounded in the preserved EveryState reports/reproducers, current code review, and the new regressions. No project commit or push was performed.

## High

- [x] **Tier 2 reset crash recovery** — Fixed. `reset_for_tier2` now deletes the stale task plan, aligns `lastPassingCommitSha`/`commitSha` with integration, persists state, and a `reset-spec` intent reconciles the same repair after a crash. Added the `after-tier2-reset` failpoint and `tests/integration/test_repair_and_containment.py::test_resume_after_tier2_reset_replans_cleanly`. The preserved `repro_tier2_resume.py` now prints `RESUME_COMPLETED_WITHOUT_HALT` (script exit `2` means "no halt", by design).
- [x] **Torn journal tail** — Fixed. `Journal.append` repairs the tail before appending: incomplete fragments are truncated to the last complete newline, and a complete record missing only its newline is terminated. Covered by `tests/unit/test_journal.py`.
- [x] **Foreign spec branch ownership** — Fixed. A pending spec's branch is checked before the spec is marked `running`; an existing branch halts the run without checkout, modification, or merge. `_build_spec` receives the ownership decision instead of inferring it. Covered by `tests/integration/test_single_spec_build.py::test_existing_foreign_spec_branch_halts_without_modifying_it`.
- [x] **Stale resume state** — Fixed. `Runner.resume` now acquires the controller lock before reading `run-state.json` and uses that locked snapshot. Covered by `tests/integration/test_resume_boundaries.py::test_resume_reads_state_after_acquiring_the_lock`.
- [x] **Stale lock takeover race** — Fixed. Stale takeover is serialized through an exclusive `controller.lock.takeover` guard carrying owner pid/host/token/start-time; only the guard holder re-reads and confirms the same stale token before unlinking. Any existing guard makes every other contender fail closed instead of removing or reclaiming it, including a guard left by a dead owner and a guard found while the lock is free. Acquisition names the guard path and recorded owner when readable and instructs the operator to inspect the owner and lock, confirm no controller is running, and remove the guard manually. Only the guard creator removes its own token-matching guard in `finally`; a fresh acquisition that finds a guard removes only the lock it just created and leaves the guard intact. **Remaining risk:** an interrupted takeover can block acquisition until manual guard removal. This is deliberate fail-closed behavior because any automatic reclaim reintroduces a check-then-unlink race that can delete a replacement guard. Covered by `test_live_takeover_guard_prevents_a_second_takeover`, `test_unreadable_takeover_guard_fails_closed_with_manual_recovery`, `test_dead_owner_takeover_guard_is_not_reclaimed`, and `test_leftover_takeover_guard_blocks_fresh_acquisition_and_remains_intact` in `tests/unit/test_lock.py`.
- [x] **Backup rollback on unreadable state** — Fixed. `read_state` no longer auto-loads `run-state.bak.json`; the backup is the previous snapshot and may predate durable budget reservations or completed work. An unreadable primary now fails closed with the primary error and manual-recovery guidance; when a backup exists, its path and the reason it was not loaded are included. Covered by `tests/unit/test_state_store.py::test_corrupt_snapshot_does_not_load_older_backup_budget` and `test_corrupt_snapshot_and_backup_fail_closed`.
- [x] **Run artifacts in target repositories** — Fixed. `stage_all` runs `git add -A` and then unstages `.dag/runs` from the index, which works whether the path is ignored or not and also removes a force-added tracked artifact modification. `clean_untracked` preserves it. Covered by `test_run_artifacts_are_not_staged_or_cleaned` and `test_force_added_ignored_run_artifact_is_not_staged_or_cleaned` in `tests/integration/test_git_ops.py`.
- [x] **Integration branch provenance** — Fixed. A new/planned run refuses an existing integration branch whose head is not exactly the recorded base commit. Reconciliation halts on an unjournaled descendant unless an in-flight final-fix merge is proven by the recorded branch. Covered by `tests/integration/test_git_ops.py::test_existing_integration_with_foreign_commit_is_refused` and `tests/unit/test_reconcile.py::test_unjournaled_integration_descendant_halts`.

## Medium

- [x] **Containment on reordered resumed state** — Fixed. `propagate_pending_containment` iterates to a fixed point. Covered by `tests/unit/test_scheduler.py::test_reverse_ordered_resume_blocks_all_transitive_dependents`.
- [x] **Configurable branch prefix** — Fixed. Reconciliation, Tier 2 reset, and containment now use `run.spec_branch_prefix`. The preserved `repro_prefix_resume.py` now codes `T001` once. Covered by `tests/integration/test_resume_boundaries.py::test_resume_with_custom_branch_prefix_does_not_recall_tasks`.
- [x] **Read-only role assurance** — Improved. `tree_digest` now hashes untracked non-ignored file content, so edits to existing untracked files are detected. Ignored-file changes remain outside the digest and are documented in `README.md`. Covered by `tests/unit/test_git_repo.py`.
- [ ] **Tier 2 reservation interruption** — Deferred. A crash after reserving Tier 2 but before the post-mortem/reset can still consume the only rebuild and lead to containment. This is conservative spend, not a budget reset; fixing it requires a new durable rebuild-pending intent beyond the existing reset intent. Not changed to avoid an unrequested state mechanism.
- [x] **Persistence guarantees** — Fixed as scoped. `read_state` fails closed on an unreadable or schema-invalid primary and never loads the older backup automatically, preserving monotonic budgets. Attempt records are fsynced. The backup remains available for manual recovery, and the stale-budget regression is in `tests/unit/test_state_store.py`.
- [ ] **Formal model boundaries** — Deferred. Both EveryState reports, models, reproducers, and probe are preserved under `specs/006-audit-hardening/evidence/`, but no new line-by-line model-to-code reconciliation was performed. The passing models still cover only their stated abstractions.

## Low

- [ ] Add dedicated branch-change and parent-mismatch recovery regressions listed in the existing completion report. Deferred.
- [ ] Reassess product-wide spec coverage and live-model validation after these fixes. Deferred; the deterministic suite and earlier live run do not establish full product acceptance.

## Verification (manual-guard revision, 2026-12-11)

- `python -m pytest -q` — `162 passed, 1 skipped` in `227.42s`; the skip is the opt-in live OpenCode smoke test (`DAG_LIVE_OPENCODE=1`).
- `ruff check .` — `All checks passed!`
- `mypy src` — `Success: no issues found in 53 source files`
- Focused lock regression selection (`tests/unit/test_lock.py`) — `7 passed` in `0.12s`, covering live guard, unreadable guard, dead-owner guard left intact, fresh-lock leftover guard left intact with manual recovery, and successful takeover removing only the creator's guard.
- Earlier preserved-reproducer checks (Tier 2 resume without halt; custom prefix keeps `T001` coder calls at one) and the broader focused durability/Git/lock/resume selection remain recorded from the prior revision but were not re-run here.
- No project commit or push was performed.

## Review evidence

- Durable copies of the recovery report, reproducers, and models: `specs/006-audit-hardening/evidence/recovery/` (reproducers are stored as `.py.txt` archival copies so lint does not rewrite evidence).
- Durable copies of the scheduler report, models, and Python probe: `specs/006-audit-hardening/evidence/scheduler/` (the probe is stored as `.py.txt`).
- Original temporary paths remain under `%TEMP%/everystate-spec2build/` and `%TEMP%/everystate-dag-audit/`; the reports were written against the working tree at the time of the audit.
