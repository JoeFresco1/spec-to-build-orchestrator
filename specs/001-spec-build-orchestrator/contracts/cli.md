# CLI Contract

The executable is `dag` (console script) and is also available as `python -m dag`.

## Commands

### `dag build`

Start a new run or, with an existing run ID, resume it.

```text
dag build --spec <dir> [--spec <dir> ...]
          [--run-id <id>]
          [--plan-only]
          [--config <path>]
          [--json]
          [--no-color]
```

| Option | Required | Rules |
|--------|----------|-------|
| `--spec` | yes, at least one for a new run | Repo-relative or absolute feature directory containing `spec.md`; repeatable |
| `--run-id` | no | Validated `run-[A-Za-z0-9._-]+`, max 68; must not exist unless resuming |
| `--plan-only` | no | Plan, validate, lock, persist, print the graph, and exit 0 without creating an integration branch or invoking any worker |
| `--config` | no | Path to TOML config; defaults to `.dag/config.toml` |
| `--json` | no | Machine-readable stdout; errors also emit a JSON object |
| `--no-color` | no | Disable ANSI styling |

Behavior:

1. Resolve and validate configuration before reading specs.
2. Read and validate every selected spec; reject empty selection, duplicate IDs, and unreadable/missing `spec.md` before model calls.
3. Acquire the controller lock.
4. Generate, review, correct once, validate, and lock the spec graph.
5. Persist `run-state.json`, `shared-conventions.md`, the locked graph, and review evidence.
6. In plan-only mode, print the run ID and graph and exit 0. No integration branch, no worker, no task plan.
7. Otherwise create/reuse the recorded integration branch and execute ready specs until none remain, then run the final gate and write the report.

A new run requires at least one `--spec`. Resuming with `--run-id` ignores `--spec` unless it exactly matches the locked set; a mismatch is a usage error.

### `dag resume`

```text
dag resume --run-id <id> [--config <path>] [--acknowledge-worker-stopped] [--json]
```

- Loads the locked run, acquires the lock, reconciles journal/Git/worker evidence, then continues.
- Refuses without `--acknowledge-worker-stopped` when `runStatus` is `halted` specifically because a worker stop could not be confirmed.
- Never resets budgets, re-runs a `done` spec, or replans the spec DAG.
- Exit codes follow the table below.

### `dag status`

```text
dag status --run-id <id> [--json] [--config <path>]
```

Prints run status, integration branch/head, base commit, per-spec status and budgets, parked branches, and halt reason. Read-only; does not acquire the controller lock.

### `dag report`

```text
dag report --run-id <id> [--format md|json] [--config <path>]
```

Prints the persisted report. `--format json` is the default when `--json` is used; `md` is the default otherwise. Fails if no report exists and the run is not terminal.

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success, plan-only success, or terminal run with no failed/blocked/parked work and a passing final gate |
| `2` | Usage, configuration, or input validation error before execution |
| `3` | Spec planning rejected after the allowed correction (no execution started) |
| `4` | One or more specs failed or blocked; independent work may have completed |
| `5` | Final E2E gate failed or final fix exhausted |
| `6` | Run halted: unresolved ambiguity, unprovable worker stop, lock contention, or unreconcilable Git state |
| `7` | Controller lock held by a live or unprovable controller |

A run that completes with only done specs but a failed final gate exits `5`. A run with both failed specs and a failed final gate exits `5`; the report carries both facts.

A task commit failure halts the run with exit `6` and a terminal report. `COMMIT_FAILED` means Git proved no commit was created and the staged work is retained for resume; `COMMIT_AMBIGUOUS` means the commit result could not be proven and the tree must be inspected manually before resuming.

## Output Contract

With `--json`, stdout is a single JSON object and diagnostics go to stderr. Success object:

```json
{
  "ok": true,
  "command": "build",
  "runId": "run-20261209T120000Z-a1b2c3",
  "runStatus": "completed",
  "integrationBranch": "integration/run-20261209T120000Z-a1b2c3",
  "integrationHead": "<sha>",
  "runDir": ".dag/runs/run-20261209T120000Z-a1b2c3",
  "reportPath": ".dag/runs/run-20261209T120000Z-a1b2c3/report.md",
  "planOnly": false,
  "specs": [
    {"id": "001-foo", "status": "done", "mergeCommitSha": "<sha>", "parkedBranch": null}
  ]
}
```

Plan-only adds `"graph": {"specs": [...]}` and `"conventionsPath"`. Status adds `"haltReason"` and budget counters. Report output is exactly the report JSON from [report.schema.json](./report.schema.json).

Error object:

```json
{
  "ok": false,
  "command": "resume",
  "code": "LOCK_CONTENTION",
  "message": "Run ... is locked by pid 1234 on host ...; ...",
  "runId": "run-...",
  "runDir": ".dag/runs/run-...",
  "details": {}
}
```

Human-readable output must include the same identifiers and an actionable next step for error codes.

## Safety Rules

- `build` and `resume` never check out or commit to the operator's original branch.
- `build --plan-only` never creates a branch.
- No command interprets configured check or provider commands through a shell.
- `status` and `report` never mutate state.
- Destructive Git operations require a clean working tree (excluding `.dag/`), the expected branch, and the recorded head; otherwise the command halts with exit 6 and does not proceed.
