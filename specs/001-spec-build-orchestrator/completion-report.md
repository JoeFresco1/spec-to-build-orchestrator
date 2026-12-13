# Implementation Completion Report

**Feature**: `specs/001-spec-build-orchestrator`  
**Date**: 2026-12-09  
**Status**: Implemented and verified; not committed or pushed.

## Planning corrections applied before implementation

1. **FR-019 / FR-037 / source diagram containment rule** — corrected all conflicting design text:
   - A task graph that is still invalid after its one targeted correction is contained immediately: deterministic invalid-plan post-mortem, `spec/<id>` parked, spec failed, transitive dependents blocked, independent specs continue.
   - It does **not** consume or trigger a Tier 2 clean-slate rebuild. Tier 2 is reserved for repair after Tier 1 exhaustion on execution, gate, or diff-review failures.
   - Updated `research.md` (D-12, D-16), `plan.md`, `tasks.md` (T082), `data-model.md`, and the implementation.
2. **Checklist truthfulness** — the spec is recorded as an accepted **exception**: it is not technology agnostic because Python 3.12, Git branching, and bounded model roles are explicit project constraints. It is no longer falsely asserted as agnostic.

## Delivered implementation

- Python package `src/dag/` with deterministic control plane, Pydantic runtime contracts, atomic state, journal, controller lock, Git lifecycle, process watchdog, provider adapters, spec/task planning, sequential execution, spec gate, diff review, repair ladder, containment, resume reconciliation, final E2E gate, reporting, and CLI.
- Tests cover graph math, state/lock/journal, config, providers, watchdog/checks, planning, execution retries/commits, gate reruns, diff rejection, repair budgets, containment, resume boundaries, final gate, CLI/schema contracts, and 60-spec/2,040-task control-plane performance.
- Added `tests/fixtures/provider_responses.json` so the documented development config can run plan-only dry runs.
- README now documents installation, CLI, configuration, artifacts, and the no-auto-merge policy.

## Actual verification results

Environment: Python 3.14.0 (project requires >=3.12), Git 2.55.0, virtualenv `.venv`.

| Command | Result |
|---|---|
| `ruff check .` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 51 source files` |
| `python -m pytest -q` | `103 passed in 113.31s` |

Quickstart scenarios, executed against the final code:

| Scenario | Command | Result |
|---|---|---|
| 1 — Plan only | `python -m dag build --spec specs/001-spec-build-orchestrator --plan-only --config .dag/config.toml --json` | Exit 0; run `run-20261209T191555Z-8eb8ed`; `planned`; one spec; two approved reviews (`spec-order`, `spec-coverage`); no integration/spec branch created |
| 1 — Status | `python -m dag status --run-id run-20261209T191555Z-8eb8ed --json` | `planned`; zero budgets; no integration head beyond base |
| 2 — Single-spec build | `python -m pytest tests/integration/test_single_spec_build.py -q` | `3 passed in 14.94s` |
| 3 — Gate rerun / diff rejection | `python -m pytest tests/integration/test_single_spec_build.py -q -k "gate or diff"` | `2 passed, 1 deselected in 12.71s` |
| 4 — Repair and containment | `python -m pytest tests/integration/test_repair_and_containment.py -q` | `3 passed in 35.24s` |
| 5 — Resume boundaries | `python -m pytest tests/integration/test_resume_boundaries.py -q` | `6 passed in 24.31s` |
| 6 — Final gate | `python -m pytest tests/integration/test_final_gate.py -q` | `5 passed in 18.65s` |
| 7 — Controller lock | `python -m pytest tests/unit/test_lock.py -q` | `3 passed in 0.24s` |
| 8 — Invalid planning input | `python -m pytest tests/integration/test_plan_only.py -q -k invalid` | `1 passed, 1 deselected in 1.58s` |
| 9 — No-change / worker stop | `python -m pytest tests/unit/test_watchdog.py tests/unit/test_check_runner.py -q` | `8 passed in 1.35s`; ambiguous-stop integration test also passes in resume suite |
| 10 — Schema / CLI contracts | `python -m pytest tests/contract -q` | `4 passed in 8.16s` |

Additional evidence:
- `test_ten_spec_run_uses_the_same_pipeline` passes: 10 specs, 10 merges, 10 handoff markers, exit 0.
- `test_still_invalid_task_plan_is_contained_without_tier2` passes: 3 planner calls, 0 Tier 1 fixes, 0 Tier 2 rebuilds, 0 post-mortem model calls, dependent blocked.
- `test_repair_ladder_parks_bad_blocks_dependent_and_completes_peer` passes with `tier1FixesUsed: 2`, `tier2RebuildsUsed: 1`, failed spec parked, dependent blocked, independent peer done.
- `test_unconfirmed_worker_stop_halts_and_requires_acknowledgement` passes: run halts with report; resume refuses without acknowledgement and still refuses to redispatch an unprovable attempt with acknowledgement.

## Cross-cutting audit

- **Excluded Flow 3 mechanisms**: `rg` over `src/` and `tests/` found no worktrees, wave checkpoints, conflict resolvers, deferred composed checks, producer reopening, evidence identity freezing, or split completion state machines.
- **Deterministic control**: scheduling, retries, timeouts, graph validation, state transitions, Git operations, budgets, containment, and reporting live in ordinary Python modules. Provider calls are isolated in `planning/`, `review/`, `execution/`, and `repair/` adapters and return validated data only.
- **Model boundaries**: all structured outputs are Pydantic-validated; read-only roles are checked for repository mutation; worker success is decided by diff/check/evidence rules, never by model summaries.
- **No auto-merge**: only `integration/<run-id>` receives merges; the operator branch is never targeted. Final E2E fixes merge only after review and a passing suite.
- **Budgets**: Tier 1/Tier 2/final-fix counters are persisted before invocation and merged monotonically on resume; completed specs are skipped during budget reconciliation.

## Provider increment: real OpenCode CLI adapter

**Status**: Implemented and verified for the plan-only live path; not committed or pushed.

### Delivered

- `src/dag/providers/opencode.py`: a real OpenCode adapter behind the existing command-provider JSON stdin/stdout contract. It selects the `plan` agent for read-only roles and `build` for coder/fixer roles, appends role-specific response schemas and inputs, passes the prompt on stdin (preserving multi-line diffs through Windows npm shims), parses the `--format json` event stream, and emits exactly one structured JSON object.
- `provider.kind = "opencode"` in `src/dag/config.py` with configurable `model`, `binary`, `read_only_agent`, `mutating_agent`, and `extra_args`; defaults come from `DAG_OPENCODE_MODEL`/`DAG_OPENCODE_BIN` and fall back to `opencode-go/deepseek-v4.1-flash` and `opencode`. The model is not forced; any `provider/model` can be supplied.
- `.dag/config.toml` now uses the real OpenCode adapter; `.dag/config.fake.toml` preserves the deterministic fake provider for tests and dry runs.
- `tests/unit/test_opencode_adapter.py` and new config tests cover protocol success, role/agent routing, reviewer role injection, extra-arg forwarding, non-zero exit, empty/malformed/non-object output, error events, invalid structured output passthrough, read-only mutation rejection, and watchdog termination using a stub executable.
- `tests/integration/test_live_opencode_plan_only.py` is an opt-in (`DAG_LIVE_OPENCODE=1`) live smoke test that runs a real plan-only pass in a temporary Git repository.

### Exact verification (fresh run)

| Command | Result |
|---|---|
| `ruff check .` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 52 source files` |
| `pytest -q` | `123 passed, 1 skipped in 122.79s`; the skip is the opt-in live test |
| `pytest tests/unit/test_opencode_adapter.py tests/unit/test_config.py -q` | `27 passed in 9.28s` |
| `DAG_LIVE_OPENCODE=1 pytest tests/integration/test_live_opencode_plan_only.py -q -s` | `1 passed in 56.34s` |

### Live smoke result

- Environment: OpenCode `v2.4.1`, Python `3.14.0`; model/agent: `opencode-go/deepseek-v4.1-flash`, read-only agent `plan`, binary `opencode`.
- Run ID: `run-live-smoke`; status `planned`.
- Graph: one spec (`001-live-smoke`), no dependencies; graph digest `6fcc8788289dfc2bb372a982cf09c331d596446deb91f54cb12df154053db3fe`.
- Reviews: `spec-order` and `spec-coverage`, both `approved: true`, no issues.
- No `integration/run-live-smoke` or `spec/001-live-smoke` branch was created.
- Effective config recorded `provider.kind = "opencode"`, model `opencode-go/deepseek-v4.1-flash`, config digest `37a370103c5b93777fa8acf02ad5ef86f2e722681f8c36ddc82be0538ef9229e`.

### Remaining limitations

- The live smoke exercises only the plan-only planner/reviewer path. Live coder, Tier 1 fixer, Tier 2 post-mortem, diff-reviewer, and final-fixer behavior against a real model is **not** claimed as verified.
- Live model output is inherently nondeterministic; the deterministic suite uses the fake provider and stub executable. Passing fake/stub tests does not constitute full live acceptance.
- The adapter instructs mutating roles not to commit/checkout/merge/reset; Git remains owned by the runner. A misbehaving external agent remains bounded by the runner's gates and tree checks rather than a sandbox.

## Notes

- No commit or push was performed, per instruction.
- The implementation uses Python 3.14 locally; code and tooling target Python 3.12+.
- The deterministic fake provider remains available in `.dag/config.fake.toml` and in all tests. The real adapter is selected with `provider.kind = "opencode"` (the checked-in `.dag/config.toml`) or any `provider.kind = "command"` adapter that implements the JSON stdin/stdout contract.
