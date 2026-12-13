# Feature Specification: Provider Adapter UTF-8 Stdio

**Feature Branch**: `002-provider-utf8-stdio`

**Created**: 2026-12-09

**Status**: Draft

**Input**: Live end-to-end run `run-live-e2e-01` failed during JIT task planning. The OpenCode adapter produced a structured response containing U+2192 (`→`), then crashed while printing it to stdout under the Windows cp1252 locale. The task planning call failed, the spec was parked, and the run exited 4 before any coding task started.

## Problem Statement

The command-provider contract is JSON over stdin/stdout. The runner decodes provider output as UTF-8, but the adapter inherits the host's console encoding for its own stdio streams. When a model response contains a character that the host encoding cannot represent, the adapter raises `UnicodeEncodeError` while writing the otherwise valid response. The deterministic runner correctly treats that as a provider launch failure, but the build cannot proceed even though the model produced usable JSON.

This is a transport defect, not a planning or coding defect. It must be fixed in the adapter without changing role prompts, response schemas, agent selection, timeouts, or the runner's orchestration behavior.

## User Scenarios & Testing

### User Story 1 - Emit structured model output on any host locale (Priority: P1)

An operator runs a build on a Windows host whose console code page is cp1252. A model response contains a non-ASCII character such as `→` or `—`. The adapter must still deliver exactly one valid UTF-8 JSON object to the command provider, and the run must continue normally.

**Why this priority**: The defect blocks every live run whose model output contains a non-ASCII character. It was observed on the first live end-to-end coding attempt.

**Independent Test**: Launch the adapter with `PYTHONIOENCODING=cp1252` and a stub OpenCode binary whose response payload contains `→`. The command provider must receive the original payload intact and return exit status 0.

**Acceptance Scenarios**:

1. **Given** a non-ASCII structured payload and a cp1252 adapter stdout, **When** the adapter finishes, **Then** stdout contains one valid UTF-8 JSON object with the original characters and the process exits 0.
2. **Given** a non-ASCII request prompt on stdin, **When** the adapter reads the request, **Then** the decoded prompt is preserved and forwarded to OpenCode without replacement characters.
3. **Given** a non-ASCII diagnostic on stderr, **When** the adapter fails, **Then** it reports the diagnostic without raising a secondary encoding error.

### Edge Cases

- Stdio streams are already UTF-8: reconfiguration is a no-op.
- Stdio streams do not expose `reconfigure` (for example `StringIO` in tests): the adapter must not crash and must continue.
- The host locale is not cp1252: behavior must remain unchanged.
- The structured payload is ASCII-only: output must remain byte-for-byte valid JSON.

## Requirements

### Functional Requirements

- **FR-001**: The OpenCode adapter MUST configure its stdin, stdout, and stderr streams to UTF-8 before reading the request or writing any response or diagnostic.
- **FR-002**: Stdio reconfiguration MUST tolerate streams without `reconfigure` and MUST not mask the original adapter behavior if reconfiguration is unavailable.
- **FR-003**: The adapter MUST still write exactly one JSON object to stdout, with no diagnostic text on stdout.
- **FR-004**: Non-ASCII characters in a valid model payload MUST round-trip through the command-provider contract unchanged.
- **FR-005**: The fix MUST NOT change role prompts, response schemas, agent selection, timeout behavior, or the deterministic runner's control flow.
- **FR-006**: A deterministic regression test MUST reproduce the cp1252 failure and prove the payload round-trips.

### Key Entities

- **Provider request**: The JSON object read from stdin.
- **Provider payload**: The role-specific JSON object returned by OpenCode and written to stdout.
- **Stdio encoding**: The character encoding Python uses for `sys.stdin`, `sys.stdout`, and `sys.stderr`.

## Success Criteria

- **SC-001**: A deterministic adapter test with `PYTHONIOENCODING=cp1252` and a `→` payload passes.
- **SC-002**: The full deterministic suite, `ruff check .`, and `mypy src` pass.
- **SC-003**: A fresh disposable live end-to-end run reaches coding, checks, diff review, and integration without a provider-encoding failure.

## Assumptions

- The command provider and watchdog already decode child stdout/stderr as UTF-8.
- OpenCode itself is launched as a child process with the orchestrator's environment; this feature only fixes the adapter's own stdio.
- The live end-to-end rerun uses the same real model and a new disposable repository, not the project repository.
