# Quickstart: Spec to Build Orchestrator

This guide defines the runnable validation scenarios that prove the feature works end to end. It is a validation guide, not implementation code. Scenarios 1–10 run locally and use the deterministic fake provider and temporary Git repositories, so they require no network. The optional live OpenCode smoke test in Scenario 11 requires the real CLI and model access and is never part of deterministic acceptance.

## Prerequisites

- Python 3.12+
- Git 2.30+
- A shell with the repository checked out
- No uncommitted changes when exercising Git scenarios (run artifacts under `.dag/` are ignored)

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# POSIX:   source .venv/bin/activate
pip install -e ".[dev]"
```

Verify the control plane:

```bash
python -m dag --help
python -m pytest tests/unit -q
ruff check .
mypy src
```

Expected: help lists `build`, `resume`, `status`, and `report`; all unit tests pass; lint and typecheck are clean.

Use `.dag/config.fake.toml` for the deterministic scenarios; it uses `provider.kind = "fake"` and `fixture = "tests/fixtures/provider_responses.json"`. The checked-in `.dag/config.toml` uses the real OpenCode adapter. See [contracts/config.md](./contracts/config.md).

## Scenario 1 — Plan only

```bash
python -m dag build \
  --spec specs/001-spec-build-orchestrator \
  --plan-only \
  --config .dag/config.fake.toml \
  --json
```

Expected:

- Exit code `0`; `ok: true`, `planOnly: true`, a run ID, and a graph with the selected spec exactly once.
- `.dag/runs/<run-id>/run-state.json` has `runStatus: "planned"`, a locked graph digest, and no `done`/`running` specs.
- `shared-conventions.md` exists and is approximately one page.
- Two plan-review records exist with distinct roles and `approved: true`.
- No integration branch or `spec/<id>` branch was created; no worker invocation is recorded.

Then:

```bash
python -m dag status --run-id <run-id> --json
```

Expected: status is `planned`; budgets are zero; no integration head beyond the recorded base.

## Scenario 2 — Single-spec build and integration

```bash
python -m pytest tests/integration/test_single_spec_build.py -q
```

The test creates a temporary repository with one spec, a scripted provider, and passing checks. It runs the same `dag build` path with a plan (not `--plan-only`).

Expected:

- Tasks execute sequentially in topological order; each passing task produces exactly one commit on `spec/<id>`.
- The spec gate runs current spec tests, global build, typecheck, and prior specs once, all pass; one diff review approves.
- `spec/<id>` merges into `integration/<run-id>` with a merge commit; the spec becomes `done`; `commitSha` and `mergeCommitSha` are recorded.
- `handoff.md` contains 4–6 bullets and exactly one marker `<!-- spec: <id> merge: <merge-sha> -->`.
- The task plan is removed after merge (default `keep_task_graphs = false`), while gate/check evidence remains.
- The operator's original branch and HEAD are unchanged.
- `report.md` and `report.json` are written and validate against `report.schema.json`.

## Scenario 3 — Gate failure, deterministic rerun, and diff rejection

```bash
python -m pytest tests/integration/test_single_spec_build.py -q -k "gate or diff"
```

Scripted variants:

1. First gate run fails, second passes: the spec continues to diff review, both gate runs are recorded (`gateRun: 1` and `gateRun: 2`), and no repair budget is consumed.
2. Diff reviewer rejects a skipped test or weakened assertion: no merge occurs, the spec enters repair, and the rejection appears in the evidence and report.

Expected: a failing check is never reported as a pass; a rejected diff never results in a merge or `done` status.

## Scenario 4 — Repair ladder and containment

```bash
python -m pytest tests/integration/test_repair_and_containment.py -q
```

The fixture has spec A (dependent) and spec B (independent), with a worker that fails persistently for a third spec C. The runner must:

1. Exercise Tier 1 exactly twice, each time reserving the budget before invocation and receiving failure logs plus prior attempt diffs.
2. Generate one post-mortem, verify the branch/integration head, run `git reset --hard <integration-head>`, replan Tier 2 once, and fail again.
3. Park `spec/<C-id>`, mark C `failed`, mark A `blocked` with `blockedBy: [C]`, and still complete B.
4. Exit `4`; the report lists the parked branch, post-mortem, blocked cause, and independent success.

Expected budgets: `tier1FixesUsed: 2`, `tier2RebuildsUsed: 1`, and no more attempts after exhaustion.

## Scenario 5 — Resume at crash boundaries

```bash
python -m pytest tests/integration/test_resume_boundaries.py -q
```

Controlled interruptions are injected:

- after a task commit but before the state snapshot,
- after a repair budget reservation but before the fixer starts,
- after a merge but before the spec status update,
- after the status update but before the handoff append,
- during the final-fix merge.

Expected for each: `dag resume --run-id <id>` reconciles the journal against Git/evidence, records the operation once, does not re-run completed specs, does not duplicate the handoff entry, and does not replenish any budget. An unresolvable ambiguity exits `6` with `unresolvedOperationId` and an actionable message.

## Scenario 6 — Final gate

```bash
python -m pytest tests/integration/test_final_gate.py -q
```

Variants:

- At least one merge and a configured E2E suite passes: `finalGate.status = "passed"`, `suiteRun = 1`.
- E2E fails once then passes: `suiteRun = 2`, no final fix used.
- E2E fails twice, one final fix is made on `final-fix/<run-id>`, reviewed, and the suite passes: merge recorded, `fixUsed = 1`.
- E2E still fails after the fix: the fix branch and logs are parked, the run fails, exit `5`.
- No merged specs or no E2E configured: `finalGate.status = "omitted"` with a reason, and no suite is run.

## Scenario 7 — Controller lock

Start two `dag build` processes against the same run. The second must exit `7` with the lock owner's PID/host and instructions. A lock left by a dead same-host PID is taken over with a `lock-takeover` journal event; a lock from another host is never stolen.

```bash
python -m pytest tests/unit/test_lock.py -q
```

## Scenario 8 — Invalid planning input

```bash
python -m pytest tests/integration/test_plan_only.py -q -k invalid
```

Covers empty selection, unreadable `spec.md`, duplicate IDs, unknown dependency, self-dependency, and a cycle. Expected: exit `3`, a specific error naming the offending spec(s), no integration branch, no worker invocation, and a planning report. After one targeted correction still fails, planning stops; it does not loop.

## Scenario 9 — No-change and worker-stop safety

```bash
python -m pytest tests/unit/test_watchdog.py tests/unit/test_check_runner.py -q
```

- A `build` task that exits 0 with no diff is recorded `unverified-no-change` and consumes a retry.
- A `verify` task with a passing check and captured evidence may have no diff and passes.
- A worker that ignores graceful termination is killed as a process tree; if termination cannot be confirmed, the run halts with exit `6` and does not retry. `dag resume` without `--acknowledge-worker-stopped` refuses; with the flag, it reconciles before doing anything else.

## Scenario 10 — Schema and CLI contracts

```bash
python -m pytest tests/contract -q
```

Expected:

- `run-state.json`, `task-plan.json`, review evidence, and `report.json` validate against the schemas in `contracts/`.
- CLI `--json` output matches [cli.md](./contracts/cli.md) for success, plan-only, failure, and error cases.
- Unknown fields and unknown schema versions are rejected, not ignored.

## Scenario 11 — Optional live OpenCode plan-only smoke

```bash
DAG_LIVE_OPENCODE=1 python -m pytest tests/integration/test_live_opencode_plan_only.py -q
```

The test creates a temporary Git repository with one tiny spec, runs the real OpenCode adapter through `dag` in `--plan-only` mode, and asserts a locked one-spec graph, two plan reviews, non-empty conventions, and no integration/spec branch. The model defaults to `opencode-go/deepseek-v4.1-flash`; override it with `DAG_OPENCODE_MODEL` or `provider.model`. This live result is reported separately and does not replace deterministic acceptance.

## Full Acceptance Run

Before accepting implementation:

```bash
python -m pytest -q
ruff check .
mypy src
```

Then execute Scenarios 1–10 against the final code. Acceptance requires real runner paths, including failures and restart boundaries. Record the exact commands and outcomes in the final report; do not claim completion from unit tests alone.

## Success-Criteria Traceability

| Criterion | Scenarios |
|-----------|-----------|
| SC-001 single and 10+ specs through the same pipeline | 2, plus the multi-spec variant in `test_repair_and_containment.py` |
| SC-002 failed spec parks, dependent blocks, peer completes | 4 |
| SC-003 interruptions preserve budgets and avoid duplicates | 5 |
| SC-004 invalid graph/check/test/diff never marks done or merges | 1, 3, 8 |
| SC-005 every completed run reports all specs, integration, checks, parked branches | 2, 4, 6 |
| SC-006 repair limits hold across restarts | 4, 5, 6 |
