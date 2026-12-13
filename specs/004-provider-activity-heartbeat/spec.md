# Feature Specification: Observable Provider Activity

**Feature Branch**: `004-provider-activity-heartbeat`

**Created**: 2026-12-10

**Status**: Implemented

**Input**: Preserved live run `C:\Users\Fresc\AppData\Local\Temp\opencode\dag-live-e2e-20261210T020033Z`, run `run-live-e2e-02`. Task planning failed with `provider timed out after 180111 ms`. The nested `task-reviewer` OpenCode session (`ses_da24f3257ffeeJmw1mt9otZYuf`) was still actively producing model output and tool calls when the outer command-provider watchdog killed it.

## Problem Statement

The command provider supervises the OpenCode adapter, not the nested OpenCode process. The adapter intentionally writes only one JSON object to stdout when the nested call finishes. While a nested OpenCode call is running, the adapter is silent even though the nested process is emitting `--format json` events and doing real work. The outer watchdog therefore measures adapter stdout/stderr silence rather than model activity. A long but healthy planning, review, or coding call can be killed as if it were hung.

The preserved run demonstrates the failure rather than assuming it from silence:

- `02:01:57.697Z` - nested `task-planner` CLI started. It completed successfully at `02:03:16.373Z`.
- `02:03:17.250Z` - nested `task-reviewer` CLI started.
- `02:03:18.333Z` - reviewer session created.
- `02:03:20.600Z` to `02:05:36.494Z` - the reviewer completed four assistant messages, including read-only tool calls and long reasoning steps.
- `02:05:36.514Z` - a final assistant response started; its first token arrived at `02:05:38.622Z`.
- `02:06:16.973Z` - the outer watchdog killed the provider after 180 seconds without adapter output, while that final response was still being generated.

The nested OpenCode `--format json` stream is observable. A direct probe showed `step_start` arriving 7 seconds after launch and `tool_use`/`step_finish` events arriving as they happened. The missing link is that the adapter does not relay that activity to the process its supervisor is watching.

## User Scenarios & Testing

### User Story 1 - A quiet adapter does not hide active nested work (Priority: P1)

An operator runs a real build. A nested OpenCode planning or review call takes longer than the configured idle window but keeps producing events and making progress. The adapter reports ongoing activity to its supervisor, so the outer watchdog does not kill the call. When the nested call finishes, the adapter returns exactly one JSON response and the run continues.

**Why this priority**: This false timeout stopped a real end-to-end run during task review. It can stop any long planning, review, or coding call.

**Independent Test**: Configure the command provider with a one-second idle timeout. Use a stub OpenCode binary that emits a JSON event every fraction of a second for several seconds before printing its final structured response. Before the fix the provider is killed at the idle deadline; after the fix the response is returned successfully.

**Acceptance Scenarios**:

1. **Given** a nested provider call that emits activity for longer than the outer idle timeout, **When** the command provider supervises the adapter, **Then** the call completes without an idle timeout.
2. **Given** a nested provider call that emits no activity and never exits, **When** the outer idle timeout expires, **Then** the process tree is still stopped and the result is reported as a timeout.
3. **Given** a nested provider call that finishes with a valid structured response, **When** the adapter relays activity, **Then** the adapter's stdout remains exactly one JSON object and the response validates unchanged.
4. **Given** the probe evidence and the preserved run, **When** the new live end-to-end build runs with a generous idle timeout, **Then** planning, review, task execution, gates, diff review, merge, and the terminal report complete or fail for a real product reason with retained evidence.

### Edge Cases

- Nested activity on stderr must count as activity just like stdout.
- A callback failure must not stop pipe draining or corrupt the provider contract.
- Activity heartbeats must not leak prompt, source, or model content; they are status-only lines.
- A silent, genuinely stuck nested process must still be killed by the configured idle timeout and proven stopped.
- The outer wall-clock timeout remains authoritative for total call duration.

## Requirements

### Functional Requirements

- **FR-001**: The process supervisor MUST expose an optional activity callback that is invoked when a line is read from either child stream.
- **FR-002**: Callback invocation MUST NOT prevent the line from being captured or cause a reader failure to leave the pipe undrained.
- **FR-003**: The OpenCode adapter MUST relay nested activity to its own stderr while a nested call is running, using status-only lines that contain no prompt, source, or model text.
- **FR-004**: Relayed activity MUST be rate-limited so a chatty event stream cannot produce unbounded diagnostic output.
- **FR-005**: The adapter's stdout MUST remain exactly one JSON object on success; heartbeats MUST NOT appear on stdout.
- **FR-006**: A nested call that produces no activity for the outer idle window MUST still time out, be terminated, and report a timeout.
- **FR-007**: The existing wall-clock timeout, termination, and stop-confirmation behavior MUST remain in force.
- **FR-008**: No check, gate, review, repair budget, or acceptance rule may be weakened.

### Key Entities

- **ProcessOutcome**: Existing process result; unchanged public fields plus the supervisor's activity behavior.
- **OpenCode adapter**: Protocol wrapper that reads one `ProviderRequest` and writes one structured response.
- **Command provider**: Outer deterministic supervisor that enforces idle and wall timeouts on the adapter.

## Success Criteria

- **SC-001**: A deterministic regression test proves an active nested call survives an outer idle timeout that is shorter than the call duration.
- **SC-002**: A deterministic regression test proves a silent nested call still times out and is proven stopped.
- **SC-003**: The full deterministic suite, `ruff check .`, and `mypy src` pass.
- **SC-004**: A fresh live end-to-end build with `opencode-go/deepseek-v4.1-flash`, at least 600 seconds of model idle timeout, and a wall timeout retains evidence and reaches a real terminal outcome.
- **SC-005**: The preserved `run-live-e2e-02` evidence and the new run are both retained; no prior run is overwritten.

## Assumptions

- OpenCode's `--format json` event stream is incremental; the probe confirmed `step_start` and tool events arrive during the call.
- The adapter is the only component allowed to convert nested OpenCode output into the command-provider contract.
- A status heartbeat is diagnostic only; it does not affect scheduling, retries, budgets, or acceptance.
- The new live run uses a disposable repository and does not commit or push the project repository.
