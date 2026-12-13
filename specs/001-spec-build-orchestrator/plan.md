# Implementation Plan: Spec to Build Orchestrator

**Branch**: `001-spec-build-orchestrator` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-spec-build-orchestrator/spec.md`, plus `v2_architecture_handoff_brief.md`, `v2_data_schemas_llm_role_contracts.md`, `agent_rules_engineering_guardrails.md`, and `.specify/memory/constitution.md`.

## Summary

Build a local Python CLI (`dag`) that turns selected Spec Kit feature directories into a reviewed, locked spec DAG, then executes each ready spec through a just-in-time task DAG on an ephemeral `spec/<id>` branch. A deterministic Python control plane owns scheduling, validation, retries, timeouts, state transitions, Git operations, repair budgets, containment, and final reporting. LLMs are limited to planning, reviewing, coding, repair, diff review, and post-mortem synthesis, always behind runtime-validated adapter contracts.

The implementation is split into five increments that map to the user stories: locked planning (US1), per-spec build and integration (US2), bounded repair and containment (US3), crash-safe resume (US4), and final gate/reporting (US5). Completed work stays on the run's integration branch; the operator's branch is never modified automatically.

## Technical Context

**Language/Version**: Python 3.12 (`requires-python = ">=3.12"`), fully type-annotated.

**Primary Dependencies**: Pydantic 2.x (runtime schema validation and JSON serialization), psutil 5.x (process-tree inspection and termination confirmation). Standard library for CLI (`argparse`), TOML (`tomllib`), JSON, subprocess, filesystem, and concurrency primitives. Dev: pytest 8.x, pytest-timeout, ruff, mypy.

**Storage**: Local filesystem run directory `.dag/runs/<run-id>/` containing an atomic `run-state.json` snapshot, append-only `events.jsonl` journal, per-spec task/attempt evidence, Markdown artifacts (`shared-conventions.md`, `handoff.md`, post-mortems, final report), and captured check logs. Git is the durable source of truth for branches and commits.

**Testing**: pytest. Deterministic unit tests for graph algorithms, schema validation, state transitions, locking, journal replay, budget persistence, and config parsing. Integration tests use temporary real Git repositories plus a scripted fake provider and fake workers, so no network or paid model calls are required. Contract tests assert CLI output and persisted JSON against the schemas in `contracts/`. Adapter protocol tests use a stub executable in place of the OpenCode binary. One opt-in live `@pytest.mark.live` plan-only smoke test runs the real OpenCode CLI against a temporary Git repository when the operator explicitly enables it; it is never part of the default deterministic suite.

**Target Platform**: Local developer workstations; Windows first-class (process-tree termination via `taskkill /T /F`) and Linux/macOS (process groups). Git 2.30+ and Python 3.12+ required.

**Project Type**: Single-project Python CLI application with an importable library core.

**Performance Goals**: Control-plane operations (state read/write, graph validation, topo sort, scheduling decisions) complete under 100 ms for 60 spec nodes and 2,000 cumulative task nodes. No throughput target for model or check subprocesses; they are bounded by configured timeouts.

**Constraints**: One controller mutates a run at a time; one task executes at a time. No parallel worktrees, automatic conflict resolution, wave checkpoints, deferred composed checks, or dynamic mid-run spec replanning. No shell interpretation of configured commands (argv lists only). No automatic merge to the operator's original branch. Repair and retry budgets are monotonic across resume.

**Scale/Scope**: 1–60 specs per run, approximately 10–30 tasks per spec, runs lasting hours. Artifacts retained after completion for human review.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | No model controls scheduling, validation, retries, timeouts, state, or Git | PASS | `graph/`, `state/`, `git/`, `execution/`, `repair/ladder.py`, and `runner.py` are deterministic Python. Model calls are invoked only through `providers/`. |
| II. Bounded Model Responsibilities | Every structured model output validated at runtime | PASS | Pydantic models in `models/` and role adapters validate planner, reviewer, diff-review, fixer, and post-mortem output before use; invalid output is recorded and bounded recovery applies. |
| III. Just-In-Time Spec Execution | Lock spec graph once; plan one spec at a time; discard task graph after merge | PASS | `planning/spec_plan.py` locks the spec DAG; `planning/task_plan.py` runs per ready spec; `execution/tasks.py` archives summary then removes the ephemeral task plan after merge. |
| IV. Durable State and Bounded Recovery | Persist state and budgets; resume never resets budgets or completed specs; park exhausted work | PASS | Atomic snapshots plus intent/applied journal; monotonic budget merge on resume; `repair/ladder.py` parks and blocks dependents. |
| V. Evidence-Based Acceptance | Run specified checks; never weaken tests; report exact checks | PASS | `execution/gate.py`, `review/diff_review.py`, and `report.py` record commands, exit codes, logs, and review issues; diff reviewer explicitly rejects weakened assertions, skipped tests, and type/lint bypasses. |
| VI. Small, Typed Components | Focused, strictly typed modules; no excluded Flow 3 mechanisms | PASS | Single-purpose modules listed below; mypy strict; no worktrees, conflict resolver, wave checkpoints, or composed checks. |
| Tech: Python control plane | Model/provider calls are bounded adapters | PASS | `providers/base.py` protocol; `providers/command.py` and `providers/fake.py`. |
| Tech: `spec/<id>` branches, integration retained | Never auto-merge to user branch | PASS | `git/branches.py` and `git/merge.py`; no command targets the operator's original branch. |
| Tech: deterministic tests | Cover graph, state, budgets, Git recovery | PASS | Test tasks exist in every story phase and in Polish. |

No violations. Complexity Tracking is intentionally empty.

## Project Structure

### Documentation (this feature)

```text
specs/001-spec-build-orchestrator/
├── plan.md              # This file
├── research.md          # Phase 0 decisions (all clarifications resolved)
├── data-model.md        # Phase 1 entities, state machines, validation, artifacts
├── quickstart.md        # Phase 1 end-to-end validation guide
├── contracts/           # Phase 1 CLI, config, provider, and JSON contracts
│   ├── README.md
│   ├── cli.md
│   ├── config.md
│   ├── provider-adapter.md
│   ├── run-state.schema.json
│   ├── task-plan.schema.json
│   ├── attempt.schema.json
│   ├── check-result.schema.json
│   ├── review-report.schema.json
│   └── report.schema.json
├── checklists/
│   └── requirements.md  # Planning resolutions appended
└── tasks.md             # Phase 2 output ($speckit-tasks)
```

### Source Code (repository root)

```text
pyproject.toml
README.md
.dag/
└── config.toml                 # Example/default configuration committed for this project

src/dag/
├── __init__.py
├── __main__.py                 # `python -m dag`
├── cli.py                      # argparse commands, exit codes, JSON output
├── config.py                   # TOML loading, precedence, command/timeout validation
├── errors.py                   # Typed error hierarchy and actionable messages
├── logging.py                  # Run-scoped logging setup
├── runner.py                   # Deterministic run loop and orchestration entry
├── artifacts.py                # Run directory layout and path resolution
├── models/
│   ├── __init__.py
│   ├── run_state.py            # RunState, SpecNode, RunStatus
│   ├── plan.py                 # SpecDAG, SpecTaskPlan, TaskNode
│   ├── review.py               # ReviewReport, ReviewIssue, DiffReview
│   ├── attempt.py              # AttemptRecord, OperationRecord
│   ├── check.py                # CheckResult, CommandSpec
│   └── report.py               # FinalReport models
├── graph/
│   ├── __init__.py
│   ├── validate.py             # Schema, IDs, references, self-deps, cycles
│   ├── topo.py                 # Stable Kahn topological sort
│   └── containment.py          # Transitive dependent blocking
├── state/
│   ├── __init__.py
│   ├── store.py                # Atomic snapshot read/write + backup
│   ├── lock.py                 # Controller lock and stale-lock policy
│   ├── journal.py              # Append-only intent/applied event log
│   └── reconcile.py            # Resume reconciliation of Git/worker/operations
├── git/
│   ├── __init__.py
│   ├── repo.py                 # Git command wrapper, clean-tree and HEAD checks
│   ├── branches.py             # Integration/spec branch create, checkout, reset
│   └── merge.py                # No-ff merge, conflict abort, parking
├── process/
│   ├── __init__.py
│   ├── watchdog.py             # Idle/wall-clock timeouts, process-tree termination
│   └── checks.py               # Missing/unlaunchable/timeout check execution
├── providers/
│   ├── __init__.py
│   ├── base.py                 # Provider protocol and role payloads
│   ├── command.py              # External command provider, stdin JSON/stdout JSON
│   ├── opencode.py             # OpenCode CLI adapter speaking the command contract
│   └── fake.py                 # Deterministic scripted provider for tests
├── planning/
│   ├── __init__.py
│   ├── spec_plan.py            # Upfront spec DAG, reviewers, one revision, lock
│   └── task_plan.py            # JIT task DAG, reviewers, one revision, correction
├── review/
│   ├── __init__.py
│   ├── plan_review.py          # Spec-order/coverage/ordering-testability reviews
│   └── diff_review.py          # Spec-gate diff review and anti-cheating checks
├── execution/
│   ├── __init__.py
│   ├── tasks.py                # Sequential task execution, retries, commits
│   ├── gate.py                 # Spec gate, deterministic rerun, prior spec tests
│   └── final_gate.py           # Slow E2E, one rerun, one bounded final fix
├── repair/
│   ├── __init__.py
│   ├── ladder.py               # Tier 1/Tier 2/Tier 3 decisions and budgets
│   └── postmortem.py           # Post-mortem generation and persistence
└── report.py                   # Markdown/JSON final report writer

tests/
├── conftest.py
├── fixtures/
│   ├── repos.py                # Temporary Git repo/spec fixtures
│   └── fake_provider.py        # Scripted provider responses
├── unit/
│   ├── test_graph_validation.py
│   ├── test_topo_sort.py
│   ├── test_containment.py
│   ├── test_config.py
│   ├── test_run_state_models.py
│   ├── test_task_plan_models.py
│   ├── test_state_store.py
│   ├── test_lock.py
│   ├── test_journal.py
│   ├── test_watchdog.py
│   ├── test_check_runner.py
│   ├── test_providers.py
│   ├── test_opencode_adapter.py
│   ├── test_scheduler.py
│   ├── test_spec_planning.py
│   ├── test_task_execution.py
│   ├── test_gate.py
│   ├── test_repair_budget.py
│   ├── test_reconcile.py
│   ├── test_report.py
│   └── test_performance.py
├── integration/
│   ├── test_git_ops.py
│   ├── test_plan_only.py
│   ├── test_single_spec_build.py
│   ├── test_repair_and_containment.py
│   ├── test_resume_boundaries.py
│   ├── test_final_gate.py
│   └── test_live_opencode_plan_only.py  # opt-in real OpenCode plan-only smoke
└── contract/
    ├── test_cli_contract.py
    └── test_schema_contracts.py
```

**Structure Decision**: Single Python package under `src/dag/` with `tests/` at repository root. The package name matches the required `dag` CLI entry point. Run artifacts are outside source and tests under `.dag/runs/`. Modules are split along deterministic control-plane responsibilities and model boundaries so graph, state, Git, and process behavior can be unit-tested without model calls.

## Implementation Strategy

Phases mirror the architecture brief but are sequenced by user-story value:

1. **Phase A (Foundational)** — package skeleton, config, Pydantic models, graph math, atomic state, journal, controller lock, Git wrapper, watchdog, provider protocol/fake. Blocks all stories.
2. **Phase B (US1)** — spec discovery, spec planner + two reviewers + one revision, validation/correction, locked graph, `--plan-only`.
3. **Phase C (US2)** — JIT task planning/review/validation, branch lifecycle, sequential task execution with local retries and per-task commits, spec gate + rerun + diff review, merge + handoff + task graph discard.
4. **Phase D (US3)** — repair ladder with durable budgets, post-mortems, clean-slate reset, parking, and transitive dependent blocking.
5. **Phase E (US4)** — lock contention behavior, journal replay, Git/worker reconciliation at every crash boundary, idempotent handoff, budget-preserving resume.
6. **Phase F (US5)** — final E2E gate, one bounded final fix, final Markdown/JSON report, status/report CLI.
7. **Provider Increment (post-MVP)** — implement the real OpenCode CLI adapter behind the existing command contract, add `provider.kind = "opencode"` configuration without removing `command`/`fake`, cover it with a stub-executable protocol/error/mutation test suite, and add an opt-in live plan-only smoke test.
8. **Polish** — docs, full quickstart run, strict typecheck/lint/test pass, message and evidence audit.

US2's happy path can be implemented and demonstrated before US3; on an unhandled failure it parks and fails the spec without the tactical ladder. US3 then inserts the ladder without changing the scheduling pipeline. US4 hardens all previously created transition boundaries; it must not require rewriting the state schema.

## Key Design Decisions

All decisions are expanded in [research.md](./research.md). The ones that shape every module:

- **Durable state protocol**: `run-state.json` is an atomic snapshot (temp file + fsync + `os.replace`, with a `.bak` copy). `events.jsonl` is the append-only source of truth. Every destructive Git or artifact operation writes an `intent` event, performs the operation, then writes `applied`/`failed`. Resume reconciles open intents before any new action and halts on unresolved ambiguity.
- **Run and branch identity**: Run IDs are `run-<UTC compact timestamp>-<6 hex>`. The integration branch defaults to `integration/<run-id>` (overridable), so runs never collide with or overwrite a user-owned `integration` branch. Spec branches remain `spec/<id>` as required; if a branch exists and is not recorded in this run's state, the runner stops instead of overwriting it.
- **Command configuration**: `.dag/config.toml` with argv-list commands and explicit timeouts; CLI overrides config, config overrides defaults. Required checks must be configured; a missing required command is a gate failure, not a skip. Commands never run through a shell.
- **No-change semantics**: `type: "build"` tasks require exit 0, a non-empty diff against the task-start HEAD, and a passing local check. `type: "verify"` tasks may have an empty diff but require a passing check plus captured non-empty evidence. A zero exit with no diff and no evidence is never sufficient.
- **Unprovable worker stop**: escalation is polite terminate → grace wait → hard kill of the full process tree → confirmation. If confirmation fails, the run halts (`runStatus: halted`) without retry or branch mutation; resume requires `--acknowledge-worker-stopped`.
- **Correction and containment**: one targeted correction each for spec and task graph validation. A still-invalid spec graph stops the run. A still-invalid task plan is contained immediately per FR-019/FR-037: the runner writes an invalid-plan post-mortem, parks `spec/<id>`, marks the spec failed, blocks transitive dependents with the originating cause, and continues independent specs. It does **not** trigger a Tier 2 rebuild; Tier 2 is only reached after Tier 1 exhaustion on an execution/gate/review failure.
- **Conflict handling**: merge conflicts after gate/review abort the merge, retain the spec branch and evidence, and fail the spec. No LLM conflict resolution and no automatic merge retry.
- **Budgets**: counters are persisted before an invocation and merged monotonically on resume (`max(snapshot, evidence-derived)`); they never decrease or reset.
- **Real provider adapter**: `provider.kind = "opencode"` builds a command adapter that runs `python -m dag.providers.opencode` behind the existing JSON stdin/stdout `CommandProvider` contract. The adapter maps each role to an OpenCode agent (`plan` for read-only roles, `build` for coder/fixer roles), appends role-specific response-schema instructions and the role inputs to the prompt, parses the OpenCode `--format json` event stream, and emits exactly one validated JSON object. The model is configurable (`provider.model` or `DAG_OPENCODE_MODEL`); `opencode-go/deepseek-v4.1-flash` is only the example/default value, not a hard-coded requirement. The fake provider remains available for deterministic tests and dry runs. Read-only mutation is still rejected by the runner's tree digest, and repo-mutating roles are never allowed to merge, reset, or checkout; the deterministic runner owns Git.

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Crash between Git operation and state write | Intent/applied journal plus resume reconciliation; no replayed destructive op without proof |
| External worker survives termination | psutil process-tree confirmation; halt instead of retry when unproven |
| Model output drifts from schema | Pydantic role schemas, one bounded correction, runtime rejection with recorded evidence |
| Target repo has unrelated dirty/untracked files | Clean-tree precondition excludes only `.dag/`; stop before checkout/reset/merge |
| Provider or check hangs | Idle and wall-clock timeouts, captured output, explicit timeout outcomes |
| Handoff duplicated on resume | Journal idempotency key plus `<!-- spec: <id> merge: <sha> -->` marker scan before append |
| Budget replenishment via replay | Monotonic max-merge from snapshot and attempts; budgets reserved before invocation |
| Two runs collide on `spec/<id>` | Detect existing branch not owned by this run and stop with actionable message |

## Post-Design Constitution Re-Check

| Principle | Result | Post-design evidence |
|-----------|--------|----------------------|
| I. Deterministic Control Plane | PASS | All control flow lives in `runner.py`, `graph/`, `state/`, `git/`, `process/`, `execution/`, and `repair/ladder.py`; provider calls return data only. |
| II. Bounded Model Responsibilities | PASS | Four role contracts plus fixer/post-mortem; all outputs validated in `models/` and `providers/base.py`. |
| III. Just-In-Time Spec Execution | PASS | Locked spec DAG in `planning/spec_plan.py`; one ephemeral task plan at a time in `planning/task_plan.py`; discard after merge. |
| IV. Durable State and Bounded Recovery | PASS | `state/store.py`, `state/journal.py`, `state/reconcile.py`; monotonic budgets; containment in `graph/containment.py`. |
| V. Evidence-Based Acceptance | PASS | `process/checks.py`, `execution/gate.py`, `review/diff_review.py`, and `report.py` capture commands and outcomes; no bypass path. |
| VI. Small, Typed Components | PASS | Module tree above; no excluded Flow 3 mechanism appears in the plan. |

## Completion Gate

Implementation is not complete until `ruff check`, `mypy src`, and `pytest` pass, the quickstart scenarios in [quickstart.md](./quickstart.md) have been exercised against real temporary Git repositories, and the final report cites the exact commands and outcomes. Deterministic fake/stub tests prove control-plane and adapter-protocol behavior; they do not prove live model behavior. The opt-in live OpenCode smoke is reported separately, and live coder/fixer/repair paths remain unverified until exercised. Per project instructions, these planning artifacts are not committed or pushed.
