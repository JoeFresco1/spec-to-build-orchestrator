# Feature Specification: Verify Tasks Without Diffs

**Feature Branch**: `003-verify-task-noop-commit`

**Created**: 2026-12-09

**Status**: Draft

**Input**: Live end-to-end run `run-live-e2e-03` reached task `t08-contract-tests-strict`, a `verify` task. Its local check passed (`5 passed`), it made no working-tree changes, and the runner then called `git commit` unconditionally. Git reported `no changes to commit`; the raised `GitError` escaped task execution, the run halted with exit 6, and no terminal report was written.

## Problem Statement

The architecture allows a `verify` task to pass with a passing check and captured evidence while producing no diff. The executor currently treats every passing task as requiring a commit. A no-change verify task therefore fails at the commit step even though its declared check passed. The failure is deterministic and occurs for a legitimate task type, so it blocks real runs.

## User Scenarios & Testing

### User Story 1 - Accept a passing verify task with no diff (Priority: P1)

An operator's JIT plan contains a build task followed by a verify task that runs tests and audits the tree without editing it. The build task commits normally. The verify task passes its check with non-empty evidence and no diff. The runner records it passed, creates no empty commit, and continues to the next task.

**Why this priority**: The live run stopped at the first no-diff verify task. Many plans use verification/audit tasks, so this blocks integration.

**Independent Test**: Execute a two-task plan with a scripted coder: the first task writes a file, the second is a `verify` task whose coder returns a non-empty summary and no changes. Assert both tasks pass, exactly one commit exists, the branch head is unchanged by the verify task, and the spec's last passing commit is the build commit.

**Acceptance Scenarios**:

1. **Given** a passing `verify` task with no working-tree changes, **When** the executor evaluates it, **Then** it records `passed` without calling `git commit` and continues.
2. **Given** a passing `build` task with changes, **When** the executor evaluates it, **Then** it still commits exactly once.
3. **Given** a passing `verify` task that did produce changes, **When** the executor evaluates it, **Then** it commits those changes.
4. **Given** a no-change verify task after a build task, **When** the plan completes, **Then** the spec commit SHA remains the last real commit and no empty commit exists.

### Edge Cases

- A verify task with a passing check but empty evidence remains `unverified-no-change` and consumes an attempt.
- A build task with no diff remains `unverified-no-change` and consumes an attempt.
- A verify task with changes commits them exactly like a build task.
- A verify task is the only task in a plan and makes no changes: the task passes, the spec keeps its integration head as its last passing head, and no commit is created.

## Requirements

### Functional Requirements

- **FR-001**: A passing task MUST create a commit only when the staged diff for that attempt is non-empty.
- **FR-002**: A passing `verify` task with no diff MUST be recorded `passed` when its check passed and its evidence is non-empty.
- **FR-003**: A passing `build` task MUST still require a non-empty diff, and a no-diff build task MUST remain `unverified-no-change`.
- **FR-004**: When no commit is created, `TaskExecutionState.lastPassingHead` and `SpecNode.lastPassingCommitSha` MUST point at the current branch head, and `SpecNode.commitSha` MUST NOT be cleared.
- **FR-005**: `ExecutionResult.commits` MUST contain only actual commits.
- **FR-006**: The `after-task-commit` failpoint MUST fire only when a commit was created.
- **FR-007**: The change MUST NOT weaken any check, gate, review, or budget behavior.

### Key Entities

- **TaskExecutionState**: Per-task status, attempts, and last passing head.
- **SpecNode**: Spec status and the last real commit SHA.
- **ExecutionResult**: Attempts and actual commit SHAs for one task plan execution.

## Success Criteria

- **SC-001**: The deterministic regression test for a no-diff verify task passes.
- **SC-002**: The full deterministic suite, `ruff check .`, and `mypy src` pass.
- **SC-003**: A live run that includes no-diff verify tasks reaches the spec gate, diff review, and integration.

## Assumptions

- The coder for a verify task may run checks and return a summary without modifying files.
- The executor already captures non-empty check output as evidence.
- No check or acceptance expectation is changed by this feature.
