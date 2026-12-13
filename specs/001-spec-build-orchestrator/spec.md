# Feature Specification: Spec to Build Orchestrator

**Feature directory**: `specs/001-spec-build-orchestrator`  
**Created**: 2026-12-09  
**Status**: Draft  
**Input**: Architecture brief, contracts, engineering guardrails, and the decision to use Python.

## User Scenarios & Testing

### User Story 1 - Inspect a locked build plan (Priority: P1)

An operator selects Spec Kit features and requests a plan before implementation. Independent test: plan three known specs and inspect the graph, review records and conventions without starting a coder.

1. **Given** valid specs, **When** planning succeeds, **Then** each appears once in a locked dependency graph reviewed by two reviewers, with shared conventions.
2. **Given** an invalid graph after one targeted correction, **When** validation runs again, **Then** planning stops with a specific error and no tasks execute.
3. **Given** plan-only mode, **When** planning completes, **Then** the run ID and graph are available and no implementation branch is created.

### User Story 2 - Build and integrate a spec (Priority: P1)

The operator starts a build and the runner plans a ready spec against the current repository, executes its tasks and verifies the result. Independent test: run a single spec with controlled workers and inspect commits, checks and handoff.

1. **Given** an approved valid task plan, **When** execution starts, **Then** tasks execute sequentially in dependency order on the spec branch.
2. **Given** all task checks, the spec gate and diff review pass, **When** the branch merges, **Then** the spec is recorded done with the integration commit and one handoff entry.
3. **Given** a failed gate or rejected review, **When** the runner evaluates the outcome, **Then** it does not merge and enters bounded repair.

### User Story 3 - Recover and continue independent work (Priority: P1)

The operator expects failures to receive bounded repairs and independent specs to continue. Independent test: force a persistent failure in a graph with a dependent and an independent spec.

1. **Given** a persistent failure, **When** repair is exhausted, **Then** no more than two tactical fixes and one clean-slate rebuild were attempted, and the failed branch and post-mortem are retained.
2. **Given** the failed spec has a dependent and an independent peer, **When** containment runs, **Then** its transitive dependent is blocked and the peer remains eligible.
3. **Given** a tactical fix, **When** the fixer starts, **Then** it receives failure logs and prior attempt diffs.

### User Story 4 - Resume after interruption (Priority: P1)

The operator resumes a run without repeating completed work or replenishing budgets. Independent test: interrupt at task, repair, merge and handoff boundaries and compare state against Git and retained evidence.

1. **Given** completed specs and spent repair budget, **When** the runner resumes, **Then** completed specs do not rerun and counters retain their values.
2. **Given** a merge completed before its state update, **When** the runner resumes, **Then** it reconciles the actual branch history and records the outcome once.
3. **Given** an earlier worker outcome is ambiguous, **When** the runner resumes, **Then** it resolves the attempt before redispatch or stops with an actionable reason.

### User Story 5 - Review final outcome (Priority: P2)

The operator receives a report of accepted, failed and blocked work and the final check. Independent test: finish a run with a successful spec, a parked spec and a failing final check.

1. **Given** at least one merged spec and a configured final suite, **When** no runnable specs remain, **Then** the suite runs and its outcome is reported.
2. **Given** a persistent final failure after one rerun and one permitted fix, **When** the run finishes, **Then** the fix branch and logs are parked and the failure is reported.
3. **Given** no merged specs or no configured suite, **When** the run finishes, **Then** the report states why the final suite was not run.

### Edge Cases

- Empty selection, unreadable spec, duplicate IDs, unknown dependencies, self-dependencies and cycles stop planning with specific errors.
- Unavailable reviewers or malformed model output cannot produce an accepted plan.
- A missing, unlaunchable or failed required check fails the gate and identifies the check.
- A successful worker exit with empty output or no diff is evaluated against the task's expected outcome and recorded; exit status alone does not establish success.
- Dirty working files, unexpected branch movement or an unknown reset target stop potentially destructive Git operations.
- A quiet worker may be inside a long tool call. The watchdog records its evidence and confirms termination before a retry.
- Interrupted persistence, branch operations and reporting are reconciled against durable evidence. Ambiguous outcomes stop safely.

## Requirements

### Functional Requirements

**Input and upfront planning**

- **FR-001**: The operator MUST be able to select one or more Spec Kit feature directories, start a build, request plan-only mode, and resume a named run.
- **FR-002**: The runner MUST read each selected spec, retain its directory and unique ID, and reject missing or unreadable inputs before execution.
- **FR-003**: A spec planner MUST produce a graph containing every selected spec exactly once and approximately one page of shared conventions.
- **FR-004**: Two independent reviewers MUST assess spec ordering and hard cross-spec conflicts. The planner MUST receive both reports and revise once.
- **FR-005**: The runner MUST validate the graph schema, unique IDs, dependency references, self-dependencies and cycles. It MUST allow at most one targeted correction and stop if validation still fails.
- **FR-006**: The accepted graph and conventions MUST be persisted and locked before execution. Resume MUST reuse the locked graph.
- **FR-007**: Plan-only MUST return the saved graph and run ID without creating an integration branch or invoking implementation workers.

**State and scheduling**

- **FR-008**: Run state MUST record the run ID, creation time, base commit, integration branch, graph, spec statuses, commit and parked branch references, blocking causes and repair counters.
- **FR-009**: The runner MUST select only pending specs whose dependencies are done, using a stable order for multiple ready specs. Single-spec and multi-spec runs use the same pipeline.
- **FR-010**: State MUST be durably saved at transitions needed for safe resume. A partial state write MUST NOT be treated as valid state.
- **FR-011**: At most one controller MAY mutate a run at a time. A competing controller MUST refuse with an actionable message.
- **FR-012**: Resume MUST compare recorded state with actual Git and worker evidence, reconcile confirmed operations and stop on unresolved ambiguity before replay.
- **FR-013**: Completed specs MUST stay completed on resume. A spec MUST NOT execute while a dependency is pending, running, failed or blocked.

**Git and just-in-time planning**

- **FR-014**: The runner MUST create or safely reuse the run integration branch from the recorded base and create each `spec/<id>` branch from current integration. Tasks MUST NOT run on integration.
- **FR-015**: Before checkout, reset or merge, the runner MUST verify repository and branch state and stop on unexpected changes rather than overwrite user work.
- **FR-016**: The task planner MUST receive the current spec, live repository, shared conventions and cumulative handoff. After a clean-slate failure it MUST also receive the post-mortem as a constraint.
- **FR-017**: Each task MUST have an ID, type, description, dependencies and acceptance criteria, plus an applicable local check. Plans SHOULD target 10–30 vertical tasks when warranted; smaller specs MAY have fewer.
- **FR-018**: Separate coverage and ordering/testability reviewers MUST independently review the plan. The planner MUST receive both reports and revise once.
- **FR-019**: The runner MUST validate task schema, IDs, references and acyclicity, allow at most one targeted graph correction and contain a still-invalid plan as a spec failure.
- **FR-020**: Plans MUST include verification tasks where acceptance spans tasks. Each task check MUST be executable after its declared predecessors without depending on later work.

**Execution and checks**

- **FR-021**: Tasks MUST execute sequentially in a valid topological order, with attempts, outcomes, logs and checks recorded.
- **FR-022**: Each task MAY receive at most two local retries after its initial attempt. The count MUST persist across resume.
- **FR-023**: Each passing task MUST be committed on its spec branch before the next begins. Failed attempts MUST retain evidence and allow safe restoration of the last passing state.
- **FR-024**: Worker and model calls MUST have configured idle and wall-clock limits, capture output and exit status, and record launch and timeout failures. Termination MUST be confirmed before retry.
- **FR-025**: The watchdog MUST distinguish observed activity from silence and allow configured time for long tool calls. A zero exit status or empty response alone MUST NOT establish success.
- **FR-026**: Structured model output MUST pass role-specific runtime schema validation before use. Invalid output or provider failure MUST be recorded and follow bounded recovery.

**Acceptance and integration**

- **FR-027**: The spec gate MUST run current-spec tests, the configured global build and typecheck, and previously committed spec tests. Missing, unlaunchable or failing required checks fail the gate.
- **FR-028**: A failed spec gate MUST receive one deterministic rerun before escalation, with both outcomes recorded.
- **FR-029**: After checks pass, one diff reviewer MUST assess coverage and reject weakened assertions, skipped tests, and type or lint bypasses. Rejection prevents integration.
- **FR-030**: Only a spec passing the gate and diff review MAY merge into integration. Conflicts stop integration and retain the branch and evidence.
- **FR-031**: After merge the runner MUST record the integration commit, mark the spec done, append approximately 4–6 substantive handoff bullets and discard its ephemeral task graph. Resume MUST avoid duplicate handoff entries.
- **FR-032**: Completed work MUST remain on the run integration branch for human review and MUST NOT be automatically merged into the operator's original branch.

**Repair and containment**

- **FR-033**: A failed task, gate or diff review enters a repair ladder with at most two Tier 1 tactical fixes per spec. Each fixer receives failure logs, current diff and prior attempt diffs.
- **FR-034**: Each tactical fix MUST return to the spec gate and diff review. Its budget MUST be reserved durably before invocation.
- **FR-035**: After Tier 1 exhaustion, at most one Tier 2 clean-slate rebuild is permitted. The runner MUST preserve a post-mortem and failure evidence, reset the spec branch to integration, and replan using the post-mortem.
- **FR-036**: Reset MUST target only the verified spec branch and recorded integration head. If either cannot be established, the runner MUST stop and report the issue.
- **FR-037**: When repairs are exhausted or the corrected task graph remains invalid, the runner MUST park the branch and post-mortem, mark the spec failed, block its transitive dependents with the originating cause and continue independent ready specs.
- **FR-038**: Repair counters and prior evidence MUST survive interruption during a fix, reset or replan.

**Final gate and reporting**

- **FR-039**: When no runnable specs remain, the configured slow end-to-end suite MUST run if at least one spec merged. Otherwise the report MUST state why it was omitted.
- **FR-040**: A failed final suite MUST rerun once. If still failing, at most one final fix on a temporary branch, one diff review and a return to the suite are permitted. The fix budget MUST survive resume.
- **FR-041**: A final fix MUST merge to integration only after its review and final suite pass. Exhausted failures MUST retain the fix branch and logs.
- **FR-042**: The final report MUST identify the run, base and integration commits, every spec outcome, blocking causes, parked branches and post-mortems, check outcomes, final gate and unresolved errors.
- **FR-043**: The operator MUST be able to locate run state, conventions, handoff, post-mortems, logs and final report from the run ID.

### Key Entities

- **Run**: Locked graph, base, integration branch, progress, configuration, budgets and final outcome.
- **Spec node**: Feature directory, dependencies, status, commit or parked branch, blocking causes and repair counters.
- **Task plan and task**: Ephemeral per-spec graph with criteria, checks, attempts and commits.
- **Review and check result**: Role or command, inputs, outcome, issues or exit status, and evidence location.
- **Handoff and post-mortem**: Context from merged specs and preserved failure diagnosis.

## Success Criteria

### Measurable Outcomes

- **SC-001**: A one-spec run and a run with at least ten specs complete through the same pipeline in controlled end-to-end scenarios.
- **SC-002**: In a graph with a failed spec, dependent and independent peer, the failure is parked, the dependent is blocked and the independent spec can complete.
- **SC-003**: Controlled interruptions before and after task commit, repair dispatch, integration merge and handoff update preserve budgets and produce no duplicate completed spec or handoff entry.
- **SC-004**: An invalid graph, missing required check, failed test or rejected diff never results in that spec being marked done or merged.
- **SC-005**: Every completed run reports all selected specs, the integration branch, check outcomes and parked branches.
- **SC-006**: A persistent failing spec receives no more than two tactical fixes and one clean-slate rebuild, including across restarts. A final suite receives no more than one final fix.

## Assumptions

- The operator provides a local Git repository, usable base commit, selected Spec Kit specs, provider access and required check commands.
- One controller runs one task at a time. Parallel worktrees, automatic conflict resolution, wave checkpoints, deferred composed checks and mid-run spec graph replanning are outside this scope.
- Two local retries means two additional attempts after the initial attempt. A repair invocation consumes its budget when reserved, including interruption.
- Run artifacts live under a run directory such as `.dag/runs/<run-id>/`. Provider selection, timeout values, command configuration and CLI option syntax beyond the supplied commands are resolved in planning.
- The supplied state contracts are a baseline. Planning must extend them for attempts, evidence, durable operation boundaries and crash reconciliation.
- The initial product is a local CLI with Python control flow. Existing provider and spec discovery behavior can inform Python adapters.
