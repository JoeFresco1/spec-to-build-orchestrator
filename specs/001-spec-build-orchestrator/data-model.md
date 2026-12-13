# Data Model: Spec to Build Orchestrator

**Feature**: `specs/001-spec-build-orchestrator`  
**Date**: 2026-12-09  
**Sources**: `v2_data_schemas_llm_role_contracts.md` (baseline, extended here), `spec.md`, and [research.md](./research.md).

All persisted JSON uses camelCase keys to remain compatible with the supplied contracts. Python models use snake_case fields with Pydantic aliases; serialization is by alias. Every model carries `schemaVersion` at the document root. Unknown fields are rejected on read so drift is detected rather than silently ignored.

## 1. Entity Overview

```text
Run 1 ─── * SpecNode
 │            │
 │            ├── 0..1 TaskPlan 1 ─── * TaskNode
 │            │                       └── 0..* AttemptRecord
 │            ├── 0..* ReviewReport
 │            ├── 0..* CheckResult
 │            └── 0..1 PostMortem
 ├── 1 HandoffLog
 ├── 1 SharedConventions
 ├── 1 EventJournal
 └── 0..1 FinalReport
```

A `SpecNode` is the durable unit of scheduling. A `TaskPlan` is ephemeral: it exists only while its spec is being built and is removed after a successful merge (summary retained in the report). `AttemptRecord` and `CheckResult` are durable evidence referenced by the plan and the report. `EventJournal` is the append-only audit trail that makes state and Git effects reconcilable.

## 2. Enumerations

```python
RunStatus = Literal["planned", "running", "halted", "completed", "failed"]
SpecStatus = Literal["pending", "running", "done", "blocked", "failed"]
TaskStatus = Literal["pending", "running", "passed", "failed"]
AttemptOutcome = Literal[
    "passed", "failed", "timeout", "launch-error",
    "invalid-output", "unverified-no-change", "ambiguous",
]
AttemptKind = Literal[
    "initial", "local-retry", "tier1-fix", "tier2-rebuild", "final-fix",
]
CheckOutcome = Literal["passed", "failed", "missing", "unlaunchable", "timeout"]
CheckKind = Literal[
    "task-local", "spec-tests", "global-build", "typecheck",
    "prior-spec-tests", "e2e",
]
ReviewRole = Literal[
    "spec-order", "spec-coverage", "task-ordering-testability", "diff",
]
OperationType = Literal[
    "create-integration", "create-spec-branch", "checkout-spec",
    "reset-spec", "merge-spec", "append-handoff", "discard-task-plan",
    "budget-reserve", "final-fix-branch", "merge-final-fix",
    "write-report", "lock-takeover",
]
OperationState = Literal["intent", "applied", "failed", "reconciled"]
EventType = Literal[
    "run-created", "plan-locked", "state-transition", "review-recorded",
    "check-recorded", "attempt-recorded", "operation", "budget-reserved",
    "handoff-appended", "task-plan-discarded", "halted", "report-written",
]
```

## 3. RunState

Persisted at `.dag/runs/<run-id>/run-state.json`; previous snapshot at `run-state.bak.json`.

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `schemaVersion` | integer | yes | Must equal `1`; unknown version halts |
| `runId` | string | yes | `run-[A-Za-z0-9._-]+`; matches directory name |
| `runStatus` | `RunStatus` | yes | See run transitions |
| `createdAt` | ISO-8601 UTC | yes | Immutable |
| `updatedAt` | ISO-8601 UTC | yes | Monotonic; never earlier than previous |
| `baseCommitSha` | 40/64-hex string | yes | Resolved at planning; ancestor of integration head |
| `baseBranch` | string | yes | Branch checked out when planning began; never modified |
| `integrationBranch` | string | yes | Default `integration/<run-id>`; recorded |
| `integrationHead` | hex string | yes | Updated only after a confirmed merge/no-op create |
| `graphDigest` | hex string | yes | SHA-256 of canonical locked spec graph |
| `configDigest` | hex string | yes | SHA-256 of effective configuration |
| `specs` | `SpecNode[]` | yes | Unique IDs; every selected spec exactly once |
| `finalE2eFixUsed` | integer | yes | `0..1`; monotonic |
| `finalFixBranch` | string or null | no | Temporary final-fix branch retained when the final fix fails or is in progress |
| `haltReason` | string or null | no | Required when `runStatus == "halted"` |
| `unresolvedOperationId` | string or null | no | Set when resume cannot resolve an intent |
| `lastEventSeq` | integer | yes | Highest journal sequence incorporated into this snapshot |

**Run transitions**

| From | Event | To | Guards |
|------|-------|----|--------|
| — | planning accepted | `planned` | Valid locked graph, plan-only or about to build |
| `planned` | build starts | `running` | Integration branch created/reused, lock held |
| `running` | all specs terminal and final gate done | `completed` | Report written; no unresolved errors |
| `running` | spec failures but independent work finished | `failed` | Report written; parked evidence retained |
| `running` | unresolved stop | `halted` | `haltReason` set; no further mutation |
| `halted` | resume with reconciliation successful | `running` | Ack supplied if worker stop unconfirmed |
| `failed`/`completed` | resume | unchanged | Terminal; only `status`/`report` allowed |

## 4. SpecNode

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `id` | string | yes | Canonical directory basename; unique; branch-safe |
| `specDir` | string | yes | Repo-relative, forward slashes; contains readable `spec.md` |
| `specDigest` | hex string | yes | SHA-256 of `spec.md` at lock time |
| `dependsOn` | string[] | yes | Unique; every entry references another selected spec; no self-reference |
| `status` | `SpecStatus` | yes | See spec transitions |
| `commitSha` | hex string or null | no | Head of `spec/<id>` after the last passing task/gate |
| `mergeCommitSha` | hex string or null | no | Integration merge commit; required when `done` |
| `parkedBranch` | string or null | no | `spec/<id>` or `final-fix/<run-id>` when work is retained |
| `blockedBy` | string[] | no | Originating failed spec IDs; required when `blocked` |
| `blockingCause` | string or null | no | Human-readable cause copied to dependents |
| `postMortemPath` | string or null | no | Retained post-mortem path when repair/planning failed |
| `tier1FixesUsed` | integer | yes | `0..2`; monotonic |
| `tier2RebuildsUsed` | integer | yes | `0..1`; monotonic |
| `taskPlanRevision` | integer | yes | `0` before first plan; increments per plan/correction |
| `lastPassingCommitSha` | hex string or null | no | Branch head to restore after a failed attempt |
| `createdAt` | ISO-8601 UTC | yes | Set at lock |
| `updatedAt` | ISO-8601 UTC | yes | Updated on every transition |

**Invariants**

1. `id` unique across `specs`; `dependsOn` acyclic; at most one node per selected directory.
2. `done` requires `mergeCommitSha` and no `parkedBranch`; `commitSha` must be an ancestor of the merge commit.
3. `failed` requires `parkedBranch` and a post-mortem path once repair is exhausted.
4. `blocked` requires non-empty `blockedBy`; blocked specs never execute.
5. `tier1FixesUsed` and `tier2RebuildsUsed` never decrease and never exceed their maxima.
6. Completed specs are immutable on resume except for appended report references.

**Spec transitions**

| From | Event | To | Guards |
|------|-------|----|--------|
| `pending` | dependencies all `done` and selected | `running` | Controller lock held; branch created from integration head |
| `pending` | a dependency becomes `failed`/`blocked` | `blocked` | `blockedBy` = originating failed spec(s); cause recorded |
| `running` | merge confirmed and handoff appended | `done` | Gate + diff review passed; merge commit recorded |
| `running` | repairs exhausted / conflict / unprovable stop resolved as failure | `failed` | Branch parked; post-mortem retained (except unprovable stop → run halted first) |
| `running` | Tier 2 reset + replan starts | `running` | Counter incremented before reset; plan revision incremented |
| `failed` | resume | `failed` | Terminal |
| `blocked` | resume | `blocked` | Terminal unless its blocker is manually corrected before resume (not automatic) |
| `done` | resume | `done` | Terminal; never re-executed |

## 5. TaskPlan and TaskNode

Persisted at `.dag/runs/<run-id>/specs/<spec-id>/task-plan.json` while a spec is active.

```text
TaskPlan
├── schemaVersion: 1
├── specId: string
├── revision: integer
├── planDigest: hex string
├── createdAt: ISO-8601 UTC
├── tasks: TaskNode[]
└── execution: map<taskId, TaskExecutionState>
```

| TaskNode field | Type | Required | Rules |
|----------------|------|----------|-------|
| `id` | string | yes | Unique within plan; `[A-Za-z0-9._-]+` |
| `type` | `"build"` or `"verify"` | yes | Determines no-change semantics |
| `title` | string | yes | Non-empty, concise |
| `description` | string | yes | Action-oriented |
| `dependsOn` | string[] | yes | Unique; references exist; acyclic; no self-reference |
| `localCheckCmd` | string[] or null | no | argv list; `null` means no local check; `verify` requires a check or explicit evidence command |
| `acceptanceCriteria` | string[] | yes | Non-empty; phrased as observable outcomes |

`TaskExecutionState`:

| Field | Type | Rules |
|-------|------|-------|
| `status` | `TaskStatus` | `passed` only from a validated passing attempt |
| `attemptsUsed` | integer | `1..3` total including initial; monotonic |
| `lastPassingHead` | hex or null | Commit to restore before retry |
| `currentAttemptId` | string or null | Set while running; cleared on terminal outcome |
| `updatedAt` | ISO-8601 UTC | Monotonic |

**Validation**

1. Root schema validates; `specId` equals the owning spec.
2. IDs unique; every `dependsOn` resolves; no self-dependency; graph acyclic.
3. At least one task; every task has an applicable check or, for `verify`, a check/evidence obligation.
4. Verification tasks exist where acceptance spans multiple tasks (reviewer-enforced; planner prompt requirement).
5. Every task's local check must be executable after its declared predecessors only (ordering reviewer enforces; validator records the reviewer issue as a plan defect).
6. A plan with any unresolved `high`-severity reviewer issue after the single revision is invalid.

**Plan revisions** — a plan is revision `1` on first generation, `2` after the one targeted correction, and increments for each Tier 2 rebuild. The plan digest changes with content; execution state is keyed by task ID and reset only on Tier 2. A plan that is still invalid after its one targeted correction is a planning failure that is contained immediately: the runner records an invalid-plan post-mortem, parks the branch, marks the spec failed, and blocks transitive dependents. It never triggers a Tier 2 rebuild (FR-019/FR-037).

## 6. AttemptRecord

Append-only at `specs/<spec-id>/attempts.jsonl`.

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `schemaVersion` | integer | yes | `1` |
| `attemptId` | string | yes | UUID; idempotency key |
| `specId` | string | yes | Owning spec |
| `taskId` | string or null | no | Null for gate/diff attempts |
| `kind` | `AttemptKind` | yes | Initial/retry/tier1/tier2/final |
| `attemptNumber` | integer | yes | Per task: 1..3 |
| `startedAt` | ISO-8601 UTC | yes | Before launch |
| `endedAt` | ISO-8601 UTC or null | no | Null while running |
| `startHead` | hex string | yes | Branch HEAD before the attempt |
| `endHead` | hex string or null | no | Branch HEAD after the attempt |
| `diffDigest` | hex string or null | no | SHA-256 of the attempt diff |
| `exitCode` | integer or null | no | Null for timeouts/launch errors |
| `outcome` | `AttemptOutcome` or null | no | Null while running or ambiguous |
| `checkResultId` | string or null | no | Links to the task-local check |
| `evidenceDir` | string | yes | Repo-relative path under `evidence/` |
| `summary` | string | no | Short worker-reported summary (validated, never trusted alone) |
| `priorAttemptIds` | string[] | no | Required for Tier 1 fixer input |

**Rules**

- A record is written with `outcome: null` before launch; the terminal update is a new event referencing the same `attemptId` (or the record is rewritten atomically in the per-spec attempts file, with the journal carrying the authoritative event).
- `passed` requires: exit 0, local check passed, and type-specific evidence (build: non-empty diff; verify: non-empty evidence).
- `unverified-no-change` never counts as passed and consumes a retry.
- An attempt whose worker could not be proven stopped or whose outcome cannot be determined becomes `ambiguous`; the run halts, and resume requires operator acknowledgement.

## 7. ReviewReport and DiffReview

Plan reviews are persisted at `evidence/reviews/<review-id>.json`; diff reviews additionally record the diff digest.

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `schemaVersion` | integer | yes | `1` |
| `reviewId` | string | yes | UUID |
| `reviewType` | `"plan"` or `"diff"` | yes | Discriminator |
| `reviewerRole` | `ReviewRole` | yes | Plan roles or `diff` |
| `subjectId` | string | yes | Spec ID; for task reviews also the plan revision |
| `planRevision` | integer or null | no | Required for plan reviews |
| `approved` | boolean | yes | Diff reviews require `true` to merge |
| `issues` | `ReviewIssue[]` | yes | May be empty when approved |
| `summary` | string | no | Reviewer rationale |
| `inputDigest` | hex string | yes | Digest of the exact review input |
| `diffDigest` | hex string or null | no | Required for diff reviews |
| `createdAt` | ISO-8601 UTC | yes | |
| `evidencePath` | string | yes | Repo-relative |

`ReviewIssue`: `severity` (`high`/`medium`/`low`), `targetId` (spec/task/`diff`), `summary`, `suggestedFix`. Any unresolved `high` issue blocks approval. Diff review `high` issues include weakened assertions, skipped tests, type/lint suppression, and mocked code under test.

## 8. CheckResult

Persisted at `evidence/checks/<check-id>/` with `result.json`, `stdout.log`, `stderr.log`.

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `schemaVersion` | integer | yes | `1` |
| `checkId` | string | yes | UUID |
| `kind` | `CheckKind` | yes | |
| `specId` | string or null | no | Set for spec/locale checks |
| `taskId` | string or null | no | Set for task-local checks |
| `argv` | string[] | yes | Resolved argv, no shell |
| `cwd` | string | yes | Repo-relative |
| `startedAt` / `endedAt` | ISO-8601 UTC | yes | |
| `exitCode` | integer or null | no | Null for missing/unlaunchable/timeout |
| `outcome` | `CheckOutcome` | yes | |
| `timedOut` | boolean | yes | |
| `durationMs` | integer | yes | |
| `stdoutPath` / `stderrPath` | string | yes | Repo-relative evidence logs |
| `gateRun` | integer | no | `1` or `2` for spec-gate rerun |

A missing config key yields `missing`; a launch failure yields `unlaunchable`; neither is ever treated as a skip or a pass. A gate rerun records a second set of `CheckResult`s with `gateRun: 2`.

## 9. OperationRecord and EventJournal

Every journal line:

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `seq` | integer | yes | Strictly increasing from 1 |
| `eventId` | string | yes | UUID |
| `at` | ISO-8601 UTC | yes | |
| `type` | `EventType` | yes | |
| `opId` | string or null | no | Required for operation events |
| `specId` / `taskId` | string or null | no | Context |
| `payload` | object | yes | Type-specific; validated |
| `stateDigest` | hex string or null | no | Snapshot digest after a state transition |

Operation payloads include: `operationType`, `state` (`intent`/`applied`/`failed`/`reconciled`), `preHead`, `expectedIntegrationHead`, `postHead`, `branch`, `idempotencyKey`, and `paths`.

**Journal rules**

1. Append with flush + `fsync`; `seq` must be exactly previous + 1.
2. A final line without a trailing newline that fails to parse is a torn write and is ignored; any earlier malformed line halts the run.
3. Resume replays unpaired intents: inspect Git and artifacts; if exactly one outcome is provable, append `reconciled` with the evidence; otherwise set `unresolvedOperationId` and halt.
4. Budget reservations are journal events written before invocation; they are never removed on crash.

## 10. Handoff and Post-Mortem

`handoff.md` is append-only. Each merge appends:

```markdown
<!-- spec: <spec-id> merge: <merge-sha> -->
- <substantive bullet 1>
- <substantive bullet 2>
- <substantive bullet 3>
- <substantive bullet 4>
```

Bullet count is 4–6, enforced by model-output validation and a deterministic post-check. The marker and idempotency key `handoff:<spec-id>:<merge-sha>` prevent duplicates. Handoff entries survive task graph discard.

`postmortems/<spec-id>.md` contains: failing phase, attempts and diffs summary, root cause, constraints for the replan, and evidence links. It is required before a Tier 2 reset and retained on Tier 3 failure. A post-mortem is never generated for a successful spec.

## 11. FinalReport

Persisted as `report.json` and rendered to `report.md`.

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `schemaVersion` | integer | yes | `1` |
| `runId` | string | yes | |
| `runStatus` | `RunStatus` | yes | Final status at report time |
| `createdAt` / `finishedAt` | ISO-8601 UTC | yes | |
| `baseCommitSha` / `integrationHead` | hex string | yes | |
| `integrationBranch` | string | yes | |
| `specs` | `SpecReport[]` | yes | Every selected spec exactly once |
| `checks` | `CheckResult[]` | yes | All gate/e2e/local results retained |
| `finalGate` | object | yes | `{status: passed|failed|omitted, reason, suiteRun, fixUsed}` |
| `parkedBranches` | string[] | yes | Deduplicated |
| `postMortems` | string[] | yes | Paths |
| `unresolvedErrors` | string[] | yes | Empty on success |
| `effectiveConfigDigest` | hex string | yes | Matches run state |
| `artifacts` | object | yes | Paths to state, journal, frozen effective config, conventions, handoff, logs, report |

`SpecReport`: id, status, `commitSha`, `mergeCommitSha`, `parkedBranch`, `blockedBy`, `blockingCause`, `tier1FixesUsed`, `tier2RebuildsUsed`, and `taskCount`.

## 12. Durable Recovery Matrix

| Crash boundary | Evidence available | Resume action |
|----------------|--------------------|---------------|
| After a task commit, before state update | Journal intent with `preHead`; branch HEAD; commit exists | Confirm commit is on `spec/<id>` and matches the attempt; record `applied`; mark task passed once |
| After repair budget reservation, before fixer launch | Budget event with `opId` | Keep counter spent; if no attempt record, launch once under the same reservation or escalate; never decrement |
| During a Tier 1 fix | Attempt record without terminal outcome; branch diff | If worker confirmed stopped and diff/check outcome is provable, record it; else mark ambiguous and halt |
| After Tier 2 reset, before replan | Reset intent/applied, recorded integration head, plan revision | Confirm branch equals integration head; if applied, replan; if unknown, halt without further reset |
| After merge, before state update | Merge commit reachable from integration; branch recorded | Verify merge parents and SHA; mark spec done, record merge once |
| After merge/state, before handoff append | Handoff marker absent; journal merge applied | Append handoff exactly once |
| During handoff append | Marker present or partial line | Marker present → skip; partial write → truncate to last complete entry only if the marker is absent and the file ends mid-entry, else halt |
| During final-fix merge | Final-fix branch and integration head | Verify merge commit; record once; never re-merge |
| During report write | Intent, temp file | Rewrite report atomically; safe to overwrite |
| Corrupt current snapshot | `.bak.json`, journal | Do not auto-recover silently; report paths and halt |

## 13. Relationship to Supplied Contracts

The baseline `run-state.json` fields are preserved. Extensions are additive: `schemaVersion`, run status/timestamps/digests, `integrationHead`, `mergeCommitSha`, `specDigest`, `blockingCause`, `taskPlanRevision`, `lastPassingCommitSha`, `lastEventSeq`, `haltReason`, `unresolvedOperationId`, and effective config digest. The baseline `TaskNode` is preserved except `localCheckCmd` becomes an argv list (no shell) and the plan document gains a revision/digest/execution map. Reviewer output preserves the baseline roles and adds `reviewType`, subject, digests, and the `diff` role. These extensions are required by FR-010, FR-012, FR-024, FR-026, FR-031, FR-038, and FR-042.
