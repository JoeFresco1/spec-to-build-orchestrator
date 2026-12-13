# Research: Spec to Build Orchestrator

**Feature**: `specs/001-spec-build-orchestrator`  
**Date**: 2026-12-09  
**Status**: Complete — no unresolved planning markers remain.

This document records the implementation decisions that the specification left to planning, including the unchecked items in `checklists/requirements.md`. Each decision favors stopping safely over guessing, and preserves the architecture's deterministic control plane.

## Decision Summary

| # | Topic | Decision |
|---|-------|----------|
| D-01 | Runtime and tooling | Python 3.12, Pydantic 2, psutil, pytest, ruff, mypy strict |
| D-02 | CLI surface | `dag build`, `dag resume`, `dag status`, `dag report`; `--plan-only` on `build` |
| D-03 | Configuration | `.dag/config.toml`, argv-list commands, explicit timeouts, CLI > env > file > defaults |
| D-04 | Timeouts | Idle 300 s for model calls, 600 s for workers; wall 1,800 s model, 3,600 s worker, 1,800 s check, 7,200 s E2E |
| D-05 | Provider adapter | Pluggable protocol; external command adapter (JSON stdin/stdout) plus deterministic fake |
| D-06 | Run/branch identity | `run-<UTC>-<hex>`; integration `integration/<run-id>`; spec branches `spec/<id>`; never overwrite unowned branches |
| D-07 | Durable state | Atomic snapshot + append-only journal; intent/applied around every destructive operation |
| D-08 | Controller lock | Atomic lock file with PID/host/token; refuse live or unprovable contention; same-host dead PID takeover only |
| D-09 | Spec discovery | Explicit feature directories; canonical ID = directory basename; duplicates and unreadable inputs rejected |
| D-10 | No-change semantics | `build` requires diff + check; `verify` requires check + non-empty evidence |
| D-11 | Unprovable worker stop | Kill tree, confirm; otherwise halt and require explicit resume acknowledgement |
| D-12 | Graph correction | One targeted correction for spec and task graphs; invalid spec graph stops run; still-invalid task plan is contained immediately (no Tier 2 rebuild) |
| D-13 | Task retries | Initial attempt + at most 2 local retries, counted per task and persisted |
| D-14 | Spec gate | Current spec tests + global build + typecheck + prior spec tests, aggregated; one full deterministic rerun |
| D-15 | Diff review | One strict review; rejects weakened assertions, skipped tests, and type/lint bypasses |
| D-16 | Repair ladder | Tier 1 max 2, Tier 2 max 1, Tier 3 park/block; budgets reserved before invocation and monotonic |
| D-17 | Merge conflicts | Abort merge, retain branch/evidence, fail spec; no LLM conflict resolution |
| D-18 | Final gate | E2E only if merged specs > 0 and configured; one rerun, one final fix, persisted budget |
| D-19 | Handoff idempotency | Marker scan + journal idempotency key; 4–6 bullets appended once per merged spec |
| D-20 | Reporting | Markdown plus JSON under the run directory; exact checks, outcomes, branches, post-mortems |
| D-21 | Concurrency | One controller, one task at a time; reviewers are separate sequential invocations |
| D-22 | Testing | Deterministic unit tests plus temporary-real-Git integration tests with fake provider/workers |
| D-23 | Command safety | No shell; argv only; cwd and environment recorded; missing/unlaunchable commands fail gates |
| D-24 | Artifact retention | Retain state, journal, logs, checks, post-mortems, reports; discard only the ephemeral task graph after merge |

---

## D-01 Runtime and Tooling

**Decision**: Python 3.12 with Pydantic 2.x, psutil 5.x, pytest 8.x, ruff, and mypy strict. `pyproject.toml` defines the `dag` console script and tool configuration.

**Rationale**: The architecture mandates Python for the control plane. Pydantic provides the required strict runtime validation and JSON Schema generation. psutil is the only reliable cross-platform way to inspect process trees and confirm termination, which FR-024/FR-025 require. Python 3.12 supplies `tomllib`, avoiding a TOML dependency.

**Alternatives considered**:
- Python 3.11 — viable, but 3.12 is current and available; no 3.11-only dependency need.
- dataclasses + manual validation — more code and weaker error reporting than Pydantic.
- Typer/Click — unnecessary dependency for four subcommands; `argparse` is deterministic and sufficient.
- psutil avoided via OS commands — unreliable for confirmation on Windows and harder to test.

## D-02 CLI Surface

**Decision**:

```text
dag build --spec <dir> [--spec <dir> ...] [--run-id <id>] [--plan-only] [--config <path>] [--json]
dag resume --run-id <id> [--config <path>] [--acknowledge-worker-stopped] [--json]
dag status --run-id <id> [--json]
dag report --run-id <id> [--format md|json]
```

Exit codes: `0` success or plan-only, `2` usage/config error, `3` planning rejected, `4` one or more specs failed/parked, `5` final gate failed, `6` halted/unresolved ambiguity, `7` controller lock contention.

**Rationale**: FR-001 requires build, plan-only, and named resume. `status` and `report` make FR-042/FR-043 artifacts discoverable without inspecting internals. `--json` supports scripted verification and contract tests. `build` and `resume` share the same runner after planning.

**Alternatives considered**:
- Separate `dag plan` command — redundant with `build --plan-only`; the architecture names `build --spec`.
- Interactive prompts — unsuitable for deterministic automation and tests.
- Resume by "latest run" — ambiguous and unsafe; named runs only.

## D-03 Configuration

**Decision**: `.dag/config.toml`, with `--config` overriding the path and `DAG_CONFIG` as an environment fallback. Structure:

```toml
[run]
integration_branch_prefix = "integration"
spec_branch_prefix = "spec"
max_tier1_fixes = 2
max_tier2_rebuilds = 1
max_task_retries = 2
handoff_bullets_min = 4
handoff_bullets_max = 6

[checks]
global_build = ["python", "-m", "compileall", "-q", "src"]
typecheck = ["mypy", "src"]
spec_tests = ["pytest", "-q", "{spec_dir}"]
prior_spec_tests = ["pytest", "-q", "tests"]
e2e = ["pytest", "-q", "-m", "e2e"]   # optional

[timeouts]
model_idle_seconds = 300
model_wall_seconds = 1800
worker_idle_seconds = 600
worker_wall_seconds = 3600
check_seconds = 1800
e2e_seconds = 7200
terminate_grace_seconds = 15
terminate_confirm_seconds = 5

[provider]
kind = "command"                      # or "fake"
command = ["python", "-m", "my_provider_adapter"]
cwd = "repo"

[retention]
keep_task_graphs = false
```

All command values are argv lists. `{spec_dir}` and `{spec_id}` are substituted as single arguments, never through a shell. Required keys: `global_build`, `typecheck`, `spec_tests`, `prior_spec_tests`. `e2e` is optional. Missing required keys fail configuration validation before planning; a key present but its command unavailable fails the gate with the check identified.

**Rationale**: FR-027 and FR-042 require configured commands and exact reporting. argv lists prevent shell injection and make evidence reproducible. Explicit timeouts satisfy FR-024 and resolve the checklist's timeout gap.

**Alternatives considered**:
- YAML/JSON config — TOML is stdlib-readable in 3.12 and supports comments.
- Per-spec command discovery from task plans — task planners are models; gate commands must not be model-controlled.
- Shell strings — non-deterministic quoting and injection risk.

## D-04 Timeout Values

**Decision**: Defaults are 300 s idle / 1,800 s wall for model calls; 600 s idle / 3,600 s wall for coder and fixer workers; 1,800 s for each check; 7,200 s for E2E; 15 s polite-termination grace and 5 s post-kill confirmation. All are configurable and recorded per run.

**Rationale**: A coder/agent legitimately runs long tool calls, so worker idle time is larger than model idle time. The values are conservative for local development and bounded enough to detect a stuck process. The effective configuration is frozen in `effective-config.json` and identified by `configDigest`; resume with a different digest halts (only the logging level may change) so behavior remains reproducible.

**Alternatives considered**:
- No idle timeout, wall clock only — would wait the full hour on a dead worker.
- Very short idle timeout — would kill legitimate long tool calls, contrary to FR-025.
- Per-role matrices — unnecessary complexity; role-specific overrides can be added later without changing the contract.

## D-05 Provider Adapter

**Decision**: A `Provider` protocol with role-specific request objects and Pydantic response validation. Two implementations ship:

1. `CommandProvider`: spawns the configured argv, sets `DAG_ROLE`, writes a JSON request to stdin (prompt, role, schema version, allowed paths), reads a JSON response from stdout. The process runs in the configured cwd and is bounded by the model watchdog. Coder/fixer roles run with cwd at the spec checkout and may modify files; their response reports a summary, not code.
2. `FakeProvider`: scripted responses loaded from a JSON fixture, used by all tests and `--provider fake` dry runs.

All responses pass role-specific runtime validation. Invalid JSON, schema errors, provider launch failure, timeout, and non-zero exit are recorded as `invalid-output`, `launch-error`, or `timeout` and consume the applicable bounded recovery step.

**Rationale**: The repository does not contain the existing provider implementation, so binding to one SDK would be speculative. A command adapter can wrap any existing agent CLI, keeps the orchestration core provider-agnostic, and is easy to fake deterministically. Role-specific schemas satisfy FR-026 and the constitution.

**Alternatives considered**:
- Direct OpenAI/Anthropic SDK — adds credentials/network coupling and provider lock-in; not required by the spec.
- Provider plugin entry points — unnecessary for the first implementation; the protocol leaves room.
- Free-form text plus parsing heuristics — violates strict runtime validation.

## D-06 Run and Branch Identity

**Decision**: Run ID format `run-YYYYMMDDTHHMMSSZ-<6 lowercase hex>`, generated once and persisted. `--run-id` may supply a custom ID matching `run-[A-Za-z0-9._-]+` (max 68 chars) and must not already exist unless resuming. Integration branch defaults to `integration/<run-id>` and is recorded in state; an explicit `--integration-branch` override is allowed only if it does not exist or is already recorded for this run. Spec branches are `spec/<id>` per FR-014. If `spec/<id>` exists and is not recorded as owned by this run, the runner stops with an actionable message.

**Rationale**: A per-run integration branch prevents two runs from corrupting a shared `integration` ref and avoids overwriting a user branch. Keeping `spec/<id>` follows the explicit requirement; collision detection supplies safety without inventing a new naming scheme. Recording the integration head in state is required for safe reset and merge reconciliation.

**Alternatives considered**:
- Literal shared `integration` branch — satisfies the diagram but risks cross-run and user-work collisions.
- `spec/<run-id>/<id>` — safer naming but contradicts FR-014 and the architecture's reset/merge examples.
- Force-delete existing spec branches — destructive and forbidden by FR-015.

## D-07 Durable State Protocol

**Decision**:

- `run-state.json` is written to a sibling temporary file, flushed and `fsync`ed, then atomically `os.replace`d. The previous valid snapshot is retained as `run-state.bak.json`.
- `events.jsonl` is append-only, one JSON object per line, flushed and `fsync`ed after each event. It records intents, applied/failed results, reviews, checks, attempts, transitions, budget reservations, and report generation.
- Every potentially destructive operation (checkout, reset, merge, handoff append, task-graph discard, report finalization) uses an operation ID: `intent` first, action, then `applied` or `failed`. Operation payloads include pre/post HEADs and the expected state digest.
- A malformed or truncated final journal line is ignored only if it is the last line and lacks a newline; any other malformed line halts the run.
- A corrupt snapshot is never silently replaced. The runner reports both snapshot paths and stops; the journal remains available for operator inspection.

**Rationale**: FR-010 forbids treating a partial write as valid. Atomic replace makes partial snapshots effectively impossible; the journal closes the gap between Git/artifact effects and snapshot updates, which FR-012 and US4 require. Recording pre/post HEADs enables reconciliation without guessing.

**Alternatives considered**:
- Single JSON file rewritten in place — can truncate on crash.
- SQLite — robust, but adds schema/migration complexity and is unnecessary for one controller.
- Journal-only, rebuild state on every read — slower and more complex; snapshot plus journal is simpler and auditable.

## D-08 Controller Lock

**Decision**: Acquire `.dag/runs/<run-id>/controller.lock` atomically with `O_CREAT|O_EXCL`. Contents: PID, hostname, process start time, random token, timestamp. On contention:

- Same host and PID alive → refuse with the lock contents and exit code 7.
- Same host and PID dead (or start time mismatch) → take over, write a `lock-takeover` journal event, and continue.
- Different host, unreadable lock, or liveness unprovable → refuse; the operator must verify and remove the lock manually.

The lock is refreshed in the journal at major transitions (not by a background thread), and released on normal exit. No auto-stealing across hosts.

**Rationale**: FR-011 requires one mutating controller. The asymmetric stale policy avoids the unsafe case (a remote or unverifiable process may still be running) while recovering automatically from the common local crash.

**Alternatives considered**:
- OS file locks — released automatically on process death, but do not protect against another machine on a network share and are awkward on Windows.
- Time-based staleness — a long-running legit controller would be wrongly preempted.
- No lock — violates FR-011.

## D-09 Spec Discovery and IDs

**Decision**: The operator supplies one or more feature directories, either repo-relative (`specs/001-foo`) or absolute. Each must contain a readable, non-empty `spec.md`. The canonical spec ID is the directory basename (`001-foo`), preserved exactly for display and branch naming; duplicate IDs are rejected. IDs used in branch names are validated against `[A-Za-z0-9._-]+`; invalid IDs fail planning rather than being silently rewritten. `specDir` is stored repo-relative with forward slashes. Specs are read fresh for planning but the selected directory and spec content digest are recorded in the locked graph.

**Rationale**: FR-002 requires retaining directory and unique ID and rejecting unreadable input. Directory basename is the only stable identifier common to all Spec Kit layouts in this repo. Rejecting invalid branch characters is safer than silent rewriting because branch names appear in evidence and reports.

**Alternatives considered**:
- Parse IDs from headings/frontmatter — not consistently present and could change.
- Auto-sanitize IDs — creates a mismatch between the operator's spec and recorded branches.
- Discover all specs automatically — violates explicit operator selection.

## D-10 No-Change Semantics

**Decision**: Task outcome depends on `type`:

- `build`: success requires exit code 0, a non-empty diff (`git diff --stat` against the task-start HEAD), and a passing local check. No diff means `unverified-no-change`.
- `verify`: success requires a passing local check and captured non-empty evidence (stdout/stderr or a produced evidence file). An empty diff is allowed. If check output and evidence are both empty, the attempt is `unverified-no-change`.

A zero exit code alone never establishes success. Both task types record the starting HEAD, ending HEAD, diff digest, check result, and logs.

**Rationale**: Directly resolves the checklist question and FR-025/US-2 edge case. Verification tasks often only run tests and produce no diff; implementation tasks that produce nothing are suspicious and must not pass silently.

**Alternatives considered**:
- Treat all no-diff tasks as failures — would make legitimate verification tasks impossible.
- Trust exit code plus model summary — allows empty work to pass.
- Require a diff for verify — contradicts the purpose of verification-only tasks.

## D-11 Unprovable Worker Stop

**Decision**: Termination escalates: request graceful stop → wait `terminate_grace_seconds` → terminate the full process tree (POSIX process group; Windows `taskkill /T /F`) → wait `terminate_confirm_seconds` → confirm via psutil that no PID in the tree remains alive and that the process group is gone. If confirmation fails:

1. Record a `worker-stop-unconfirmed` event with PIDs and evidence path.
2. Set `runStatus = halted` and `haltReason`; do not retry, reset, merge, or commit.
3. Exit code 6.
4. `dag resume` refuses unless `--acknowledge-worker-stopped` is supplied; even then, resume first reconciles the branch and attempt evidence and will not redispatch an attempt whose outcome is ambiguous.

**Rationale**: Resolves the checklist question and FR-024/FR-025. Retrying while a worker might still write to the branch could corrupt committed work. Halting makes the danger explicit and gives the operator a controlled path.

**Alternatives considered**:
- Best-effort kill then retry — risks concurrent writes.
- Wait indefinitely — hangs the run.
- Mark the task failed automatically — loses the distinction between a failed task and an unsafe-to-continue environment.

## D-12 Graph Correction and Containment

**Decision**:

- Spec graph: planner output → schema/ID/reference/cycle validation. If invalid, one targeted correction prompt containing validator errors. If still invalid, stop the run (`runStatus: failed`, exit 3) and write a planning report. No execution occurs.
- Task graph: planner output → validation. If invalid, one targeted correction. If still invalid, contain the spec immediately (FR-019/FR-037): write a deterministic invalid-plan post-mortem, park `spec/<id>`, mark the spec `failed`, block transitive dependents with the originating cause, and continue independent ready specs. A still-invalid task graph does **not** consume or trigger a Tier 2 clean-slate rebuild; Tier 2 is only for repairs after Tier 1 exhaustion. No tasks execute from an invalid plan.
- "Targeted correction" changes only the reported structural errors and must return a complete replacement graph, not a patch.

**Rationale**: FR-005 and FR-019 allow exactly one correction. Stopping the whole run for an invalid spec DAG is required because no valid schedule exists. FR-019, FR-037, and the source diagram explicitly require containment when the corrected task graph remains invalid; routing it into Tier 2 would contradict the specification and would misrepresent a planning defect as an execution failure. Complete replacement graphs are easier to validate than patches.

**Alternatives considered**:
- Deterministic auto-fix of cycles — would invent dependencies the planner did not intend.
- More than one correction — violates FR-005/FR-019.
- Tier 2 rebuild for an invalid task graph — rejected: FR-019/FR-037 and the source diagram require containment, and a rebuild would spend repair budget meant for execution failures.

## D-13 Task Retry Accounting

**Decision**: Each task gets one initial attempt plus at most two local retries (`max_task_retries = 2`). Attempt numbers are per task, stored in `specs/<id>/attempts.jsonl`, and the count is mirrored in the task execution state. A retry starts only after the failed attempt's evidence is persisted and the branch is restored to the last passing commit. Timeouts, launch errors, invalid worker output, and `unverified-no-change` all consume a retry. Exhaustion escalates to repair.

**Rationale**: FR-022 requires at most two local retries after the initial attempt and persistence across resume. Restoring to the last passing commit prevents a failed attempt's partial edits from contaminating the retry.

**Alternatives considered**:
- Retry only on timeouts — would ignore deterministic failures that a second attempt may not fix, and violates a uniform budget.
- Count retries per spec — FR-022 is per task.
- Reset partial work with `git clean -fd` outside the spec branch — broader than necessary and risks user files.

## D-14 Spec Gate

**Decision**: Run all four required checks (current spec tests, global build, typecheck, prior spec tests) in a fixed order, recording each result even if an earlier check fails. The gate fails if any check is missing, unlaunchable, times out, or exits non-zero. On any failure, rerun the entire gate once deterministically, recording both runs. If the rerun passes, continue to diff review (flake recovery). If it fails, enter repair.

The current-spec test command uses the `{spec_dir}`/`{spec_id}` substitution. The prior-spec test command is a configured repository-wide suite that covers previously committed specs; the runner additionally records the per-spec test command of each merged spec so the report can show coverage.

**Rationale**: FR-027/FR-028 require these checks and one rerun with both outcomes. Aggregating all checks gives better failure evidence than stopping at the first. Rerunning the whole gate is deterministic and avoids ambiguous partial reruns. A config-level prior-suite command is simpler and more reliable than reconstructing commands from model output.

**Alternatives considered**:
- Short-circuit on first failure — faster but hides concurrent breakage and weakens evidence.
- Rerun only failed checks — ambiguous when a flake affects ordering or shared state.
- Derive prior tests from task plans — task graphs are ephemeral and untrusted.

## D-15 Diff Review

**Decision**: After the gate passes, exactly one diff reviewer receives the spec, `shared-conventions.md`, and `git diff integration...spec/<id>` plus a list of changed test/config files. It returns a validated object with `approved` and `issues`. The prompt and post-validation guard explicitly require rejection of deleted/weakened assertions, skipped or xfailed tests added to bypass failures, suppressed type/lint errors, and mocks of the code under test. Rejection enters repair; no merge occurs.

**Rationale**: FR-029 and constitution principle V. One review matches the architecture. Passing the diff itself, not a model-authored summary, keeps the review grounded.

**Alternatives considered**:
- Multiple diff reviewers — not required and increases cost.
- Static-only anti-cheating checks — useful but insufficient; the reviewer covers intent and coverage.
- Let the planner self-review — not independent.

## D-16 Repair Ladder and Budgets

**Decision**:

- Enter repair on task exhaustion, gate failure, or diff-review rejection. An invalid task plan after its one correction is contained immediately, not repaired (see D-12).
- Before any Tier 1 fixer invocation, increment and persist `tier1FixesUsed` (max 2) and write a budget-reservation journal event. If the process dies after reservation, the budget remains spent.
- Tier 1 fixer receives failure logs, the current diff, and all prior attempt diffs for the spec. It patches `spec/<id>`; the runner then reruns the full spec gate and diff review. It does not re-execute the task DAG.
- After Tier 1 exhaustion, Tier 2 (max 1) generates a concise post-mortem, persists it, records the intent, runs `git reset --hard <recorded integration head>` only after verifying the branch is exactly `spec/<id>`, replans with the post-mortem as a hard constraint, and re-executes.
- Tier 3 parks `spec/<id>`, keeps the post-mortem and logs, marks the spec `failed`, marks transitive dependents `blocked` with the originating spec and cause, and continues independent ready specs.
- On resume, each counter is `max(persisted snapshot, attempts/journal-derived)`; it never decreases.

**Rationale**: FR-033–FR-038 and the guardrails. Reserving before invocation is the only interpretation that preserves budgets across a crash during a fix. `git reset --hard` is scoped by an exact branch check and recorded integration head, satisfying FR-036.

**Alternatives considered**:
- Increment after the fixer returns — a crash would replenish budget.
- Reset to a branch name without verifying HEAD — could wipe the wrong work.
- Automatically retry a parked spec — violates "park and continue".
- LLM decides the next tier — violates the deterministic control plane.

## D-17 Merge Conflicts

**Decision**: Merge with `--no-ff` on a clean integration checkout. Before merging, verify the integration head equals the recorded head and the spec branch is the expected branch. On conflict, run `git merge --abort`, record the conflicted paths and both HEADs, park the spec branch, mark the spec failed, block transitive dependents, and continue. No LLM or marker-based conflict resolution is attempted.

**Rationale**: FR-030 requires conflicts to stop integration and retain evidence; the architecture explicitly excludes automatic conflict resolution. Failing and containing is safer than leaving a half-merged integration branch.

**Alternatives considered**:
- Ask an LLM to resolve conflicts — excluded by the architecture.
- Retry the merge after a Tier 1 fix — cannot guarantee a conflict-free result and risks integration corruption.
- Leave the merge in progress — unsafe for subsequent specs.

## D-18 Final Gate

**Decision**: When no runnable specs remain (all are done, failed, or blocked), run E2E if at least one spec merged and `[checks].e2e` is configured. On failure, rerun once. If it still fails and `finalE2eFixUsed == 0`, reserve the budget, create `final-fix/<run-id>` from the current integration head, run the fixer with E2E logs, run one diff review, and return to the E2E suite. Passing E2E with a fix branch merges it to integration with `--no-ff` and records the commit. If the final budget is spent or the fix/review fails, park `final-fix/<run-id>`, retain logs, mark the run failed, and report.

If no spec merged or E2E is not configured, do not run it and state the reason in the report.

**Rationale**: FR-039–FR-041 and SC-006. A dedicated temporary branch keeps the final fix off integration until reviewed and green. Persisting `finalE2eFixUsed` prevents replenishment on resume.

**Alternatives considered**:
- Fix directly on integration — violates review-before-merge.
- Multiple final fixes — violates the budget.
- Run E2E with zero merged specs — produces meaningless failures.

## D-19 Handoff Idempotency

**Decision**: After a successful merge, append 4–6 substantive bullets to `handoff.md` under a marker `<!-- spec: <id> merge: <merge-sha> -->`. Before appending, scan the file for the marker and check the journal for a completed handoff operation with the same idempotency key (`handoff:<spec-id>:<merge-sha>`). If either exists, skip. Appends are flushed and fsynced. On resume after a merge but before handoff, the marker/merge SHA reconciliation appends exactly once.

**Rationale**: FR-031 and FR-032 require the handoff and no duplicates. The marker survives state loss and is human-readable; the journal key covers the window before the file write.

**Alternatives considered**:
- A separate JSON index only — less readable and can drift from the Markdown.
- Rewrite the whole handoff file — risks losing human edits; append-only is safer.
- Rely on state only — state may lag the file after a crash.

## D-20 Reporting

**Decision**: `report.md` and `report.json` are written at the end of every run, including failed and halted runs. They contain: run ID, run status, creation time, base and integration commits, integration branch, every selected spec with status/commit/parked branch/blocking cause/budgets, review summaries, every check (command, exit code, outcome, evidence path), final gate result or omission reason, post-mortem paths, unresolved errors, and the exact effective configuration. `dag report --format json` prints the JSON; `dag status` prints a concise summary. Evidence paths are relative to the run directory.

**Rationale**: FR-042/FR-043 and SC-005. Writing on failure/halt as well as success ensures the operator can always explain the outcome. The frozen effective configuration is stored as `effective-config.json` and linked from the report so a digest is never the only record of what ran.

**Alternatives considered**:
- Report only on success — loses failure diagnostics.
- Markdown only — harder to assert in tests and tooling.
- Absolute paths — not portable across machines.

## D-21 Concurrency and Independence

**Decision**: The controller executes one task at a time and does not create worktrees. The two spec reviewers and the two task reviewers are separate provider invocations with no shared conversation or memory; they run sequentially for determinism. Reviewer independence means independent inputs and no visibility into each other's output until the planner revision. `handoff.md` is the only cross-spec context passed forward.

**Rationale**: The architecture excludes parallel worktrees. Sequential reviewer calls are still independent judgments, are simpler to record, and avoid provider rate-limit nondeterminism. FR-004/FR-018 require both reports reach the planner, not concurrent execution.

**Alternatives considered**:
- Thread pool for reviewers — nondeterministic logging and provider throttling; not needed.
- Shared reviewer conversation — destroys independence.
- Parallel specs — explicitly out of scope.

## D-22 Testing Strategy

**Decision**: Deterministic tests with no network and no paid calls:

- Unit: graph schema/ID/reference/cycle validation, stable topo sort, transitive blocking, state models, atomic store, lock contention/stale takeover, journal replay, config precedence/missing commands, watchdog idle/wall/termination, check outcomes, scheduler readiness, budget reservation/monotonic merge, handoff idempotency, report contents.
- Integration: temporary real Git repositories with scripted fake provider and fake worker scripts. Cover plan-only, one-spec happy path, gate failure and rerun, diff rejection, Tier 1/Tier 2/Tier 3, independent peer continuation, interruptions at task commit/repair dispatch/merge/handoff, final gate pass/fail/omit.
- Contract: CLI exit codes/JSON shape and persisted artifact schemas against `contracts/*.schema.json`.

Every test asserts exact outcomes, not just non-zero exits. No test weakens a product assertion to pass.

**Rationale**: Constitution and guardrails require deterministic coverage of graph math, transitions, budgets, and Git recovery. Temporary real repos catch Git-state bugs that mocks hide.

**Alternatives considered**:
- Mock-only Git tests — cannot validate reset/merge/recovery semantics.
- Live model tests — nondeterministic and costly; fake provider is sufficient for control-plane behavior.
- Snapshot-only tests — do not prove safety properties.

## D-23 Command Execution Safety

**Decision**: All configured commands and checks are argv lists executed with `subprocess` and `shell=False`. Substitution placeholders are replaced inside a single argv element. Cwd is explicit (repo root or spec checkout). The effective command, cwd, environment overrides, start/end times, exit code, timeout flag, and stdout/stderr paths are recorded. Launch failures (`FileNotFoundError`, permission errors) and missing config keys are distinct outcomes. Environment inherits the parent with a recorded allowlist of overrides (for example `DAG_ROLE`).

**Rationale**: Prevents shell injection from config or model output, and satisfies FR-024/FR-027 evidence requirements. Distinct outcomes let the report identify exactly which check was missing versus failing.

**Alternatives considered**:
- Shell execution for convenience — unsafe and hard to reproduce.
- Trust model-provided check strings — violates deterministic control and review rules.

## D-24 Artifact Layout and Retention

**Decision**:

```text
.dag/runs/<run-id>/
├── run-state.json
├── run-state.bak.json
├── events.jsonl
├── effective-config.json
├── controller.lock
├── shared-conventions.md
├── handoff.md
├── report.md
├── report.json
├── planning/
│   ├── spec-dag.json
│   └── reviews/
├── specs/<spec-id>/
│   ├── task-plan.json
│   ├── task-reviews/
│   ├── attempts.jsonl
│   └── checks/
├── postmortems/<spec-id>.md
├── evidence/
│   ├── checks/<check-id>/{result.json,stdout.log,stderr.log}
│   └── reviews/<review-id>.json
└── logs/
```

After a spec merges, the task graph and per-task attempt detail are summarized into the report and removed (`keep_task_graphs = false` default). Locked spec DAG, conventions, handoff, post-mortems, gate evidence, and reports are retained. Failed/blocked specs retain their task plans and attempts for diagnosis.

**Rationale**: FR-031 requires discarding the ephemeral task graph; FR-043 requires locating all evidence from the run ID. A predictable tree supports the quickstart and report links. Removing task detail only after a successful merge prevents unbounded growth without losing failure evidence.

**Alternatives considered**:
- Keep everything forever — unbounded growth.
- Delete everything on failure — loses the evidence needed for repair and human review.
- Store artifacts in the target's tracked files — pollutes the repository and risks commits.

## D-25 Requirements Checklist Resolutions

**Decision**: Append explicit resolutions to `checklists/requirements.md` and check the previously open items:

1. **Technology-agnostic spec** — **exception, not a satisfied quality attribute**: the spec is explicitly Python/Git-specific and is therefore not technology agnostic. Python 3.12, Git branch behavior, and bounded model roles are accepted project constraints from the constitution and architecture, recorded here as an approved exception rather than restated as agnosticism.
2. **Command configuration and exact timeouts** — resolved by D-03 and D-04.
3. **Intentional no-change verification vs failed implementation** — resolved by D-10.
4. **External worker cannot be proven stopped** — resolved by D-11.
5. **Durable attempt records, operation reconciliation, check evidence** — resolved by D-07, D-13, D-14, and the schemas in `contracts/`.
6. **Implementation plan and bounded task decomposition** — resolved by `plan.md` and `tasks.md`; acceptance still requires exercising real runner paths, as stated in the checklist.

**Rationale**: The checklist is the planning gate; leaving it open would contradict a complete plan. The resolutions are traceable to decisions and do not alter `spec.md`.

**Alternatives considered**:
- Delete the checklist items — destroys the audit trail.
- Leave them unchecked — planning would be reported complete while known details remain unresolved.

---

## Resolved Unknowns

No item from `plan.md` Technical Context remains unresolved. The implementation can begin with Phase A foundations and proceed through the user-story tasks without further design decisions, except operator-supplied values (target repo, provider command, and check commands) that are configuration by design.
