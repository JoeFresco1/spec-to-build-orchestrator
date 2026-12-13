# Specification Quality Checklist: Spec to Build Orchestrator

**Purpose**: Assess readiness for planning  
**Created**: 2026-12-09  
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] User journeys and outcomes are described.
- [x] Mandatory sections are complete.
- [x] Exception accepted: the spec is **not** technology agnostic. It explicitly requires Python 3.12, Git branch behavior, and bounded model roles. Python/Git/model roles are approved project constraints, not open design questions; this is recorded as an explicit exception in R-1 and research D-25, not as a satisfied agnosticism criterion.

## Requirement Completeness

- [x] No clarification markers remain.
- [x] Requirements have observable outcomes and limits.
- [x] Success criteria and primary acceptance scenarios are measurable.
- [x] Failure, interruption and invalid input cases are addressed.
- [x] Scope, dependencies and assumptions are documented.
- [x] Planning must resolve command configuration and exact timeout values; the source material does not specify them. *Resolved: R-2.*
- [x] Planning must define how to distinguish an intentional no-change verification task from a failed implementation task, and how to recover when an external worker cannot be proven stopped. *Resolved: R-3 and R-4.*
- [x] Planning must specify durable attempt records, operation reconciliation and check evidence beyond the supplied state schema. *Resolved: R-5.*

## Feature Readiness

- [x] Primary journeys cover plan, execute, repair, resume and report.
- [x] This broad baseline needs an implementation plan and bounded task decomposition before implementation. Acceptance claims require exercising real runner paths, including failures and restart boundaries. *Resolved: R-6; acceptance remains conditional on the quickstart scenarios.*

## Notes

This checklist reviewed the written requirements during planning; implementation and acceptance results are now recorded in [completion-report.md](../completion-report.md). The Python/Git specificity is an explicit project constraint and a recorded exception to the technology-agnostic quality attribute; the spec is not claimed to be technology agnostic. Open design details above were resolved in the Planning Resolutions section and traced in the plan.

## Planning Resolutions (2026-12-09)

The unchecked planning details above are resolved by explicit, safe decisions. Full rationale and alternatives are in `research.md`; contracts are in `contracts/`.

- **R-1 — Technology constraint (exception)**: Python 3.12 is the deterministic control plane; Git branch behavior and bounded model roles are approved architecture constraints. This is an explicit exception to technology agnosticism, not an unresolved technology choice. See research D-01 and the constitution.
- **R-2 — Commands and timeouts**: Commands come from `.dag/config.toml` as argv lists (no shell). Required checks are global build, typecheck, current-spec tests, and prior-spec tests; E2E is optional. Defaults are 300 s idle / 1,800 s wall for model calls, 600 s idle / 3,600 s wall for workers, 1,800 s per check, 7,200 s for E2E, 15 s termination grace, 5 s confirmation. All are validated and recorded. See research D-03/D-04 and `contracts/config.md`.
- **R-3 — No-change task semantics**: A `build` task passes only with exit 0, a non-empty diff, and a passing local check. A `verify` task may have no diff but requires a passing check and non-empty evidence. Empty work is `unverified-no-change`, consumes a retry, and never passes. See research D-10.
- **R-4 — Unprovable worker stop**: The runner terminates the full process tree, waits, and confirms via psutil. If confirmation fails, it records `ambiguous`, sets the run to `halted`, and does not retry or mutate the branch. Resume requires `--acknowledge-worker-stopped` and reconciles first. See research D-11.
- **R-5 — Durable evidence**: `run-state.json` is an atomic snapshot with a backup; `events.jsonl` is the append-only journal. Destructive operations write `intent` → action → `applied`/`failed`, and resume reconciles open intents against Git and evidence. Attempts, task execution state, check results, review reports, and reports have explicit schemas in `contracts/`. See research D-07/D-13/D-14 and `data-model.md`.
- **R-6 — Plan and decomposition**: `plan.md` defines the architecture, module boundaries, and decisions; `tasks.md` provides 104 dependency-ordered tasks across setup, foundations, and US1–US5. Acceptance still requires exercising real runner paths, including failures and restart boundaries, as required by `quickstart.md`.

No unresolved planning markers remain. `spec.md` was not changed.
