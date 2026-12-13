# Spec to Build Orchestrator Constitution

## Core Principles

### I. Deterministic Control Plane
Scheduling, dependency handling, DAG validation, topological sorting, retries, timeouts, state transitions, and Git operations are deterministic Python code. Models do not control orchestration or monitor execution.

### II. Bounded Model Responsibilities
Models may plan, review, implement bounded tasks, repair failures within the configured budget, and write post-mortems. Validate every model-produced structured value against a runtime schema before using it.

### III. Just-In-Time Spec Execution
Plan and lock the selected spec dependency graph once. For each ready spec, plan its task graph just in time, execute tasks in dependency order, run the spec gate and diff review, then discard the task graph after the spec is merged into the run's integration branch.

### IV. Durable State and Bounded Recovery
Persist run state and repair counters. Resuming a run must not reset retry or repair budgets or alter already completed specs. Exhausted work is parked with its evidence; independent ready specs may continue.

### V. Evidence-Based Acceptance
Acceptance requires the specified checks and review. Tests must not be weakened or bypassed to pass a gate. Report the exact checks run and distinguish verified results from incomplete work.

### VI. Small, Typed Components
Keep modules focused and strictly typed. Prefer the smallest design that satisfies the approved spec and architecture; do not reintroduce mechanisms explicitly excluded by the v2 architecture.

## Technology and Workflow Constraints

- The control plane is Python; model/provider calls are bounded adapters.
- Work on `spec/<id>` branches created from `integration`; keep completed work on `integration` for human review.
- Never automatically merge to the user's branch.
- Use Spec Kit feature specifications, plans, and task lists as the implementation contract.
- Cover graph algorithms, state transitions, resume budgets, and Git recovery with deterministic tests as those components are built.

## Governance

This baseline is derived from the architecture and engineering guardrails supplied with the project. If an implementation spec conflicts with this constitution or those source documents, stop and resolve the conflict before coding. Amend this file when an approved architectural decision changes a principle.

**Version**: 1.0.0 | **Status**: Project baseline | **Last Updated**: 2026-12-09
