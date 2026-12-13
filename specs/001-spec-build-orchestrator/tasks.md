# Tasks: Spec to Build Orchestrator

**Input**: Design documents from `specs/001-spec-build-orchestrator/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: Required. The specification and constitution demand deterministic coverage of graph behavior, state transitions, budget persistence, Git recovery, and real runner paths.

**Organization**: Tasks are grouped by user story. Setup and Foundational phases block every story. Story phases are dependency-ordered; US2 requires the locked graph from US1, US3 extends US2 failures, US4 hardens all prior boundaries, and US5 evaluates merged work.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Parallelizable with other `[P]` tasks in the same phase (different files, no incomplete dependency).
- **[Story]**: `[US1]`–`[US5]` maps to `spec.md`.
- Every task names the exact file or directory it changes.

## Path Conventions

Single project: `src/dag/` for product code, `tests/` for tests, `.dag/` for runtime artifacts and configuration at repository root.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create the package, tooling, test harness, and example configuration.

- [x] T001 Create `pyproject.toml` with Python 3.12 requirement, Pydantic/psutil runtime dependencies, pytest/pytest-timeout/ruff/mypy dev dependencies, `dag` console script, and strict tool configuration
- [x] T002 Create the package skeleton in `src/dag/__init__.py`, `src/dag/__main__.py`, and all subpackage `__init__.py` files listed in plan.md
- [x] T003 [P] Add `.gitignore` entries for `.venv/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `__pycache__/`, and `.dag/runs/`
- [x] T004 [P] Create the development `.dag/config.toml` using the example in `contracts/config.md` with the fake provider
- [x] T005 [P] Implement the typed error hierarchy and exit-code mapping in `src/dag/errors.py`
- [x] T006 [P] Implement run-scoped logging and secret redaction in `src/dag/logging.py`
- [x] T007 [P] Create `tests/conftest.py` with temporary-repo, clock, and provider fixture wiring
- [x] T008 [P] Implement temporary Git repository and Spec Kit fixture builders in `tests/fixtures/repos.py`
- [x] T009 [P] Implement the scripted deterministic provider fixture loader in `tests/fixtures/fake_provider.py`

**Checkpoint**: `python -m dag --help`, `ruff check .`, and `mypy src` run without import errors.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Durable models, graph math, state/journal/lock, Git wrapper, process watchdog, provider protocol, scheduler, and CLI skeleton.

**Warning**: No user story work can begin until this phase is complete.

### Models

- [x] T010 Implement `RunState`, `SpecNode`, statuses, invariants, and camelCase aliases in `src/dag/models/run_state.py`
- [x] T011 Implement `SpecDAG`, `SpecTaskPlan`, `TaskNode`, `TaskExecutionState`, and plan invariants in `src/dag/models/plan.py`
- [x] T012 [P] Implement `ReviewReport`, `ReviewIssue`, `DiffReview`, and anti-cheating validation in `src/dag/models/review.py`
- [x] T013 [P] Implement `AttemptRecord`, `OperationRecord`, and outcome enums in `src/dag/models/attempt.py`
- [x] T014 [P] Implement `CheckResult`, `CommandSpec`, and check outcome enums in `src/dag/models/check.py`
- [x] T015 [P] Implement `FinalReport` and `SpecReport` models in `src/dag/models/report.py`
- [x] T016 [P] Add run-state model and invariant tests in `tests/unit/test_run_state_models.py`
- [x] T017 [P] Add task-plan model, no-self-reference, and attempts-bound tests in `tests/unit/test_task_plan_models.py`

### Configuration

- [x] T018 Implement TOML loading, precedence, defaults, argv validation, placeholder rules, safety caps, and canonical digest in `src/dag/config.py`
- [x] T019 Add configuration precedence, missing-command, timeout, and unsafe-cap tests in `tests/unit/test_config.py`

### Graph

- [x] T020 Implement schema/ID/reference/self-dependency validation in `src/dag/graph/validate.py`
- [x] T021 Implement stable Kahn topological sort with locked-order tie-breaking in `src/dag/graph/topo.py`
- [x] T022 Implement transitive dependent blocking and cause propagation in `src/dag/graph/containment.py`
- [x] T023 [P] Add cycle, duplicate, unknown-reference, and invalid-ID tests in `tests/unit/test_graph_validation.py`
- [x] T024 [P] Add stable-order and multi-root topo-sort tests in `tests/unit/test_topo_sort.py`
- [x] T025 [P] Add transitive blocking and independent-peer tests in `tests/unit/test_containment.py`

### State, Journal, and Lock

- [x] T026 Implement the run-directory layout and safe path resolution in `src/dag/artifacts.py`
- [x] T027 Implement atomic snapshot read/write, backup, schema version check, and digest verification in `src/dag/state/store.py`
- [x] T028 Implement atomic controller lock, owner metadata, same-host dead-PID takeover, and refusal rules in `src/dag/state/lock.py`
- [x] T029 Implement append-only journal write, sequence checks, torn-tail handling, and event validation in `src/dag/state/journal.py`
- [x] T030 [P] Add atomic-write, backup, corrupt-snapshot, and unknown-version tests in `tests/unit/test_state_store.py`
- [x] T031 [P] Add live-contention, dead-PID takeover, and cross-host refusal tests in `tests/unit/test_lock.py`
- [x] T032 [P] Add sequence, fsync, torn-tail, and malformed-line tests in `tests/unit/test_journal.py`

### Git

- [x] T033 Implement the Git command wrapper, clean-tree/HEAD/branch checks, and sanitized error capture in `src/dag/git/repo.py`
- [x] T034 Implement integration/spec branch creation, safe reuse, checkout, reset verification, and parking in `src/dag/git/branches.py`
- [x] T035 Implement no-ff merge, pre-merge head verification, conflict abort, and merge commit recording in `src/dag/git/merge.py`
- [x] T036 Add temporary-repository Git tests for branch creation, unexpected movement, reset targeting, merge, and conflict abort in `tests/integration/test_git_ops.py`

### Process Supervision

- [x] T037 Implement idle/wall-clock monitoring, output activity tracking, process-tree termination, and stop confirmation in `src/dag/process/watchdog.py`
- [x] T038 Implement check execution with `shell=False`, timeout, missing/unlaunchable detection, and evidence capture in `src/dag/process/checks.py`
- [x] T039 [P] Add idle timeout, wall timeout, zero-exit, and unconfirmed-stop tests in `tests/unit/test_watchdog.py`
- [x] T040 [P] Add missing, unlaunchable, timeout, and captured-output check tests in `tests/unit/test_check_runner.py`

### Providers

- [x] T041 Implement the provider protocol, role request envelope, response validation dispatch, and read-only mutation guard in `src/dag/providers/base.py`
- [x] T042 [P] Implement the external command provider with JSON stdin/stdout, `DAG_ROLE`, timeouts, and outcomes in `src/dag/providers/command.py`
- [x] T043 [P] Implement the fixture-driven fake provider in `src/dag/providers/fake.py`
- [x] T044 Add provider protocol tests for valid, invalid, oversized, non-zero, and read-only-mutation responses in `tests/unit/test_providers.py`

### Scheduling and CLI Skeleton

- [x] T045 Implement ready-spec selection with locked-order stability and blocked/dependency filtering in `src/dag/scheduler.py`
- [x] T046 Add scheduler tests for single-spec, multi-spec, blocked dependency, and stable ready order in `tests/unit/test_scheduler.py`
- [x] T047 Implement argparse commands, options, JSON envelope, exit codes, and stubs in `src/dag/cli.py`
- [x] T048 Add CLI help, usage-error, exit-code, and JSON-envelope tests in `tests/contract/test_cli_contract.py`

**Checkpoint**: Foundational tests pass; graph/state/Git/process components are usable without any model invocation.

---

## Phase 3: User Story 1 — Inspect a locked build plan (Priority: P1) MVP

**Goal**: Select specs, plan and review the spec DAG once, correct once, validate, lock, and return it in plan-only mode without branches or workers.

**Independent Test**: Plan three known specs with the fake provider; inspect a valid graph, two review records, shared conventions, and no integration branch or worker invocation. Force an invalid graph and confirm a specific stop.

### Tests for User Story 1 (write first)

- [x] T049 [P] [US1] Add plan-only integration tests for valid graph, no branches/workers, and locked state in `tests/integration/test_plan_only.py`
- [x] T050 [P] [US1] Add invalid-input and single-correction-stop tests in `tests/unit/test_spec_planning.py`

### Implementation for User Story 1

- [x] T051 [US1] Implement spec selection, directory resolution, baseline `spec.md` reads, duplicate/hash checks, and input rejection in `src/dag/planning/spec_plan.py`
- [x] T052 [US1] Implement the spec-planner request, prompt construction, `SpecPlanResponse` validation, and conventions length check in `src/dag/planning/spec_plan.py`
- [x] T053 [US1] Implement the two independent spec reviewers and per-role input construction in `src/dag/review/plan_review.py`
- [x] T054 [US1] Implement the single planner revision that receives both review reports in `src/dag/planning/spec_plan.py`
- [x] T055 [US1] Implement graph validation, one targeted correction, and final planning stop/report in `src/dag/planning/spec_plan.py`
- [x] T056 [US1] Persist `run-state.json`, locked graph, `shared-conventions.md`, review evidence, and graph digest in `src/dag/planning/spec_plan.py`
- [x] T057 [US1] Implement the plan-only runner path that returns the run ID/graph and creates no branch in `src/dag/runner.py`
- [x] T058 [US1] Wire `dag build --plan-only` and JSON graph output in `src/dag/cli.py`

**Checkpoint**: US1 is independently demonstrable with the fake provider and satisfies FR-001–FR-007.

---

## Phase 4: User Story 2 — Build and integrate a spec (Priority: P1)

**Goal**: Plan a ready spec just in time, execute tasks sequentially with checks and commits, pass the spec gate and diff review, merge into integration, append handoff, and discard the task graph.

**Independent Test**: Run one spec with controlled fake workers; inspect ordered commits, gate evidence, diff approval, merge commit, and one handoff entry. Confirm a failing gate/review never merges.

### Tests for User Story 2 (write first)

- [x] T059 [P] [US2] Add task retry, restore-last-passing, no-change, and per-task commit tests in `tests/unit/test_task_execution.py`
- [x] T060 [P] [US2] Add four-check gate, missing/unlaunchable, rerun, and both-outcomes tests in `tests/unit/test_gate.py`
- [x] T061 [P] [US2] Add the single-spec happy-path integration test in `tests/integration/test_single_spec_build.py`
- [x] T062 [US2] Add gate-failure, rerun-success, and diff-rejection integration variants in `tests/integration/test_single_spec_build.py`

### Implementation for User Story 2

- [x] T063 [US2] Implement task-planner request, `TaskPlanResponse` validation, task/verify rules, and plan persistence in `src/dag/planning/task_plan.py`
- [x] T064 [US2] Implement coverage and ordering/testability reviewers plus one planner revision and correction in `src/dag/review/plan_review.py` and `src/dag/planning/task_plan.py`
- [x] T065 [US2] Implement per-task execution state, attempt recording, retry budget, and last-passing-head restoration in `src/dag/execution/tasks.py`
- [x] T066 [US2] Implement branch creation/checkout preconditions and refusal on unowned `spec/<id>` in `src/dag/git/branches.py`
- [x] T067 [US2] Implement sequential task execution, worker invocation, task-local checks, and commit-per-passing-task in `src/dag/execution/tasks.py`
- [x] T068 [US2] Implement build-vs-verify no-change semantics, diff digests, and non-empty evidence requirements in `src/dag/execution/tasks.py`
- [x] T069 [US2] Implement the spec gate with current-spec tests, global build, typecheck, prior-spec tests, and one full rerun in `src/dag/execution/gate.py`
- [x] T070 [US2] Implement the diff reviewer, anti-cheating flags, inconsistent-response rejection, and durable review evidence in `src/dag/review/diff_review.py`
- [x] T071 [US2] Implement no-ff merge, handoff append (4–6 bullets plus marker), merge/commit recording, and task-plan discard in `src/dag/git/merge.py` and `src/dag/execution/tasks.py`
- [x] T072 [US2] Implement the per-spec loop and deterministic control flow in `src/dag/runner.py`
- [x] T073 [US2] Implement merge-conflict abort, branch parking, spec failure, and evidence retention in `src/dag/git/merge.py` and `src/dag/runner.py`
- [x] T074 [US2] Wire non-plan `dag build` to the runner and return the spec/merge summary in `src/dag/cli.py`

**Checkpoint**: US2 completes the happy path and safe failure paths; completed work is only on `integration/<run-id>`.

---

## Phase 5: User Story 3 — Recover and continue independent work (Priority: P1)

**Goal**: Apply the bounded repair ladder, preserve post-mortems and evidence, park exhausted specs, block only transitive dependents, and continue independent ready specs.

**Independent Test**: A persistent failure in a graph with a dependent and an independent peer yields two Tier 1 fixes, one Tier 2 rebuild, a parked branch, a blocked dependent, and a completed peer.

### Tests for User Story 3 (write first)

- [x] T075 [P] [US3] Add budget reservation, exhaustion, and no-reset tests in `tests/unit/test_repair_budget.py`
- [x] T076 [P] [US3] Add repair-ladder, post-mortem, parking, and independent-peer integration tests in `tests/integration/test_repair_and_containment.py`

### Implementation for User Story 3

- [x] T077 [US3] Implement durable Tier 1/Tier 2 budget reservation and monotonic counters in `src/dag/repair/ladder.py`
- [x] T078 [US3] Implement Tier 1 fixer invocation with failure logs, current diff, and all prior attempt diffs in `src/dag/repair/ladder.py`
- [x] T079 [US3] Implement Tier 2 post-mortem generation, validation, and persistence in `src/dag/repair/postmortem.py`
- [x] T080 [US3] Implement verified Tier 2 reset to the recorded integration head and post-mortem-constrained replan in `src/dag/repair/ladder.py`
- [x] T081 [US3] Implement Tier 3 parking, spec failure, transitive dependent blocking, and continuation in `src/dag/repair/ladder.py` and `src/dag/graph/containment.py`
- [x] T082 [US3] Wire repair decisions after task exhaustion, gate failure, and diff rejection, and direct immediate containment (park, fail, block dependents, no Tier 2) for a still-invalid task plan in `src/dag/runner.py`
- [x] T083 [US3] Ensure every repair path returns to the full spec gate and diff review before any merge in `src/dag/repair/ladder.py`

**Checkpoint**: US3 satisfies FR-033–FR-038 and SC-002/SC-006 without parallel worktrees or conflict resolution.

---

## Phase 6: User Story 4 — Resume after interruption (Priority: P1)

**Goal**: Reconcile durable state, Git history, and worker evidence on resume; preserve budgets and completed specs; avoid duplicate merges/handoff entries; halt safely on ambiguity.

**Independent Test**: Interrupt at task commit, repair reservation, merge, and handoff boundaries; resume each and compare state with Git and evidence.

### Tests for User Story 4 (write first)

- [x] T084 [P] [US4] Add journal-replay, branch-movement, completed-merge, and ambiguous-worker tests in `tests/unit/test_reconcile.py`
- [x] T085 [P] [US4] Add interruption-at-boundary integration tests in `tests/integration/test_resume_boundaries.py`

### Implementation for User Story 4

- [x] T086 [US4] Implement `dag resume`, lock contention messaging, and `--acknowledge-worker-stopped` gating in `src/dag/cli.py` and `src/dag/runner.py`
- [x] T087 [US4] Implement open-intent replay and one-outcome reconciliation in `src/dag/state/reconcile.py`
- [x] T088 [US4] Implement Git reconciliation for completed merges, unexpected branch movement, reset state, and spec branch ownership in `src/dag/state/reconcile.py`
- [x] T089 [US4] Implement attempt/worker ambiguity detection and halt-without-redispatch behavior in `src/dag/state/reconcile.py`
- [x] T090 [US4] Implement monotonic budget merge (`max(snapshot, evidence)`) and completed-spec immutability on load in `src/dag/state/store.py`
- [x] T091 [US4] Implement idempotent merge/handoff replay using journal keys and handoff markers in `src/dag/state/reconcile.py`

**Checkpoint**: US4 satisfies FR-010–FR-013, FR-038, and SC-003/SC-006 across restart boundaries.

---

## Phase 7: User Story 5 — Review final outcome (Priority: P2)

**Goal**: Run the final E2E gate when warranted, apply at most one reviewed final fix, and report every spec, check, branch, post-mortem, and unresolved error.

**Independent Test**: Finish a run with a successful spec, a parked spec, and a failing final check; inspect the final suite outcome and complete report.

### Tests for User Story 5 (write first)

- [x] T092 [P] [US5] Add report-content and omission-reason tests in `tests/unit/test_report.py`
- [x] T093 [P] [US5] Add final-gate pass/rerun/fix/park/omit integration tests in `tests/integration/test_final_gate.py`

### Implementation for User Story 5

- [x] T094 [US5] Implement the final E2E gate, one deterministic rerun, and omission reasons in `src/dag/execution/final_gate.py`
- [x] T095 [US5] Implement the single final-fix branch, diff review, return to E2E, merge-or-park flow, and persisted budget in `src/dag/execution/final_gate.py`
- [x] T096 [US5] Implement Markdown and JSON report writing for every terminal state in `src/dag/report.py`
- [x] T097 [US5] Wire `dag status` and `dag report` read-only output in `src/dag/cli.py`
- [x] T098 [US5] Add schema-contract tests for run state, task plan, attempt, check-result, review, and report artifacts in `tests/contract/test_schema_contracts.py`

**Checkpoint**: US5 satisfies FR-039–FR-043 and SC-005.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, safety audit, performance sanity, and final verification.

- [x] T099 Update `README.md` and add a concise operator section covering config, run artifacts, `build`/`resume`/`status`/`report`, and the no-auto-merge policy
- [x] T100 Audit all user-facing errors for run ID, offending path/check, current state, and next safe action in `src/dag/errors.py` and `src/dag/cli.py`
- [x] T101 Add a 60-spec/2,000-task graph performance sanity test measuring graph/state control-plane operations in `tests/unit/test_performance.py`
- [x] T102 Audit `src/dag/` for excluded Flow 3 mechanisms and forbidden model-controlled control flow; document the result in the final task notes
- [x] T103 Run `ruff check .`, `mypy src`, and `pytest -q`; fix failures without weakening assertions or bypassing checks
- [x] T104 Execute every scenario in `quickstart.md` against the final code and record exact commands and outcomes in the feature completion report

---

## Phase 9: Real OpenCode CLI Provider Adapter (Post-MVP Increment)

**Purpose**: Replace the fake-only delivery with a usable real provider adapter that keeps the deterministic fake provider for tests, speaks the existing command provider JSON stdin/stdout contract, and makes the model/agent configurable.

**Why**: The delivered default exercised only scripted fake responses, so a real build could not run against an agent CLI. The control plane is already provider-agnostic; what is missing is the concrete adapter and the configuration/dispatch to select it.

### Tests for Phase 9 (write first)

- [x] T105 [P] [PROV] Add stub-executable adapter tests for stdin request parsing, exactly-one-JSON-object stdout, role-specific schema instructions, reviewer role injection, and `--model`/agent selection in `tests/unit/test_opencode_adapter.py`
- [x] T106 [P] [PROV] Add adapter error tests for launch failure, non-zero OpenCode exit, empty event stream, malformed text, non-object JSON, and invalid structured output passthrough for role validation in `tests/unit/test_opencode_adapter.py`
- [x] T107 [P] [PROV] Add a runner/stub-executable mutation-boundary test proving a read-only role that writes is rejected by the existing tree-digest guard, and a mutating role is allowed to edit only through the spec checkout in `tests/integration/test_single_spec_build.py` or `tests/unit/test_opencode_adapter.py`
- [x] T108 [P] [PROV] Add adapter watchdog test proving a hung stub executable is bounded and terminated by the existing model timeout in `tests/unit/test_opencode_adapter.py`
- [x] T109 [P] [PROV] Add configuration tests for `provider.kind = "opencode"`, default model, explicit model override, `DAG_OPENCODE_MODEL`, missing/invalid agent names, and command-provider equivalence in `tests/unit/test_config.py`
- [x] T110 [P] [PROV] Add an opt-in live plan-only smoke test using the real OpenCode CLI against a temporary Git repository, marked `live` and skipped unless `DAG_LIVE_OPENCODE=1`, in `tests/integration/test_live_opencode_plan_only.py`

### Implementation for Phase 9

- [x] T111 [PROV] Implement `src/dag/providers/opencode.py`: read one `ProviderRequest` from stdin, select `plan`/`build` agents by role, append role-specific response-schema instructions and inputs, invoke `opencode run --format json --model ... --agent ...`, parse the JSON event stream, extract the final assistant JSON object, and write exactly one JSON object to stdout with diagnostics on stderr
- [x] T112 [PROV] Enforce workspace boundaries in the adapter prompt and process setup: read-only roles receive the read-only agent and explicit no-write instructions; mutating roles receive the build agent and may edit only under `inputs.workdir`; the adapter never commits, merges, resets, or checks out
- [x] T113 [PROV] Add `provider.kind = "opencode"` to `src/dag/config.py` with configurable `model`, `binary`, `read_only_agent`, `mutating_agent`, and extra args, including environment fallbacks and validation; keep `command` and `fake` unchanged
- [x] T114 [PROV] Dispatch the new kind in `src/dag/runner.py` by constructing the adapter command for `CommandProvider`, preserving the effective-config digest and resume behavior
- [x] T115 [PROV] Preserve the fake provider for tests/dry runs and update `.dag/config.toml`, `README.md`, `contracts/config.md`, and `contracts/provider-adapter.md` with an example OpenCode configuration and the model-override rules
- [x] T116 [PROV] Run `ruff check .`, `mypy src`, the focused adapter/config/integration tests, and the full deterministic suite; report exact outcomes without claiming acceptance from fakes
- [x] T117 [PROV] Run the opt-in live plan-only smoke test against the real OpenCode CLI in a temporary Git repository and record the exact model, command, run ID, graph result, and any limitation separately from the deterministic suite

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies.
- **Foundational (Phase 2)**: Depends on Setup; blocks all user stories.
- **US1 (Phase 3)**: Depends on Foundational. Produces the locked spec graph used by every later story.
- **US2 (Phase 4)**: Depends on US1 (locked graph, conventions, state). Produces branches, execution, gate, and merge.
- **US3 (Phase 5)**: Depends on US2 (failure paths and merge/gate hooks). Adds the repair ladder.
- **US4 (Phase 6)**: Depends on US1–US3 (all transition boundaries must exist before reconciliation is complete).
- **US5 (Phase 7)**: Depends on US2 for merges and US4 for reliable terminal state; can be developed against fake terminal state once US2 is stable.
- **Polish (Phase 8)**: Depends on all desired stories.
- **OpenCode Adapter (Phase 9)**: Depends on Foundational (provider protocol, command provider, watchdog) and US1 (plan-only path for the live smoke). It does not change the deterministic scheduling, graph, state, repair, or Git designs.

### User Story Dependency Graph

```text
Setup -> Foundational -> US1 -> US2 -> US3 -> US4 -> US5 -> Polish
                                  \-> US5 (reporting can begin after US2)
```

US1's plan-only result is independently useful (MVP). US2's happy path is independently demonstrable before US3, but a US2 failure without US3 parks and fails immediately; US3 replaces that placeholder with the ladder. US4 must not change the state schema, only the reconciliation and resume behavior. US5 can start report modeling after US2 merges are recorded, but final acceptance waits for US4.

### Within Each User Story

- Tests first, expected to fail.
- Models/protocols before services.
- Deterministic control flow before CLI wiring.
- Story checkpoint validated independently before the next story.

### Parallel Opportunities

- Setup: T003, T004, T005, T006, T007, T008, T009.
- Foundational models: T012–T017; graph tests T023–T025; state tests T030–T032; process tests T039–T040; providers T042–T043.
- US1 tests: T049–T050.
- US2 tests: T059–T062.
- US3 tests: T075–T076.
- US4 tests: T084–T085.
- US5 tests: T092–T093.
- Polish: T099, T100, T101, T102 are independent files/checks.
- OpenCode adapter: T105–T110 are independent test files (or independent test sections) and can start from the existing command-provider contract; T111–T117 follow implementation order.

No two `[P]` tasks modify the same file.

---

## Parallel Example: Foundational Models

```text
Task: "Implement ReviewReport models in src/dag/models/review.py"
Task: "Implement AttemptRecord models in src/dag/models/attempt.py"
Task: "Implement CheckResult models in src/dag/models/check.py"
Task: "Implement FinalReport models in src/dag/models/report.py"
```

## Parallel Example: User Story 2

```text
Task: "Add task execution tests in tests/unit/test_task_execution.py"
Task: "Add gate tests in tests/unit/test_gate.py"
Task: "Add happy-path integration test in tests/integration/test_single_spec_build.py"
```

## Parallel Example: User Story 3

```text
Task: "Add repair budget tests in tests/unit/test_repair_budget.py"
Task: "Add repair and containment integration tests in tests/integration/test_repair_and_containment.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 (Setup).
2. Complete Phase 2 (Foundational).
3. Complete Phase 3 (US1).
4. **STOP and VALIDATE**: run Scenario 1 and the invalid-plan variant from `quickstart.md`.
5. The MVP proves locked, reviewed planning with no branches or workers.

### Incremental Delivery

1. Setup + Foundational → deterministic core ready.
2. US1 → plan-only MVP.
3. US2 → single-spec build and integration.
4. US3 → bounded repair and containment.
5. US4 → crash-safe resume.
6. US5 → final gate and report.
7. Polish → full checks and quickstart acceptance.

### Parallel Team Strategy

After Foundational:

- Developer A: US1 spec planning.
- Developer B: US2 task planning/execution can start against a hand-built locked graph fixture, then integrate with US1.
- Developer C: US5 report models can start once US2's report inputs are defined; final gate waits for US4.

US3 and US4 should have one owner because they share the journal, budget, and transition boundaries.

---

## Notes

- `[P]` means different files and no incomplete dependency.
- Every task ends with focused tests or is followed by the phase checkpoint.
- Do not implement, commit, push, or alter `spec.md` as part of this planning work.
- Do not add parallel worktrees, automatic conflict resolution, deferred composed checks, wave checkpoints, or dynamic mid-run spec replanning.
- Do not weaken assertions, skip tests, or bypass type/lint checks to satisfy a task.
- The deterministic suite must never require network or paid model calls. The live OpenCode smoke test is opt-in via `DAG_LIVE_OPENCODE=1` and must be reported separately; passing fake/stub tests does not establish full live acceptance.
