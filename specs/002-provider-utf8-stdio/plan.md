# Implementation Plan: Provider Adapter UTF-8 Stdio

**Branch**: `002-provider-utf8-stdio` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/002-provider-utf8-stdio/spec.md` and the live failure evidence from `run-live-e2e-01`.

## Summary

Make the OpenCode adapter's JSON stdin/stdout contract locale-independent. Add a small helper that reconfigures the three standard streams to UTF-8 at adapter startup, guard it for streams that cannot be reconfigured, and add a deterministic regression test that launches the real adapter under `PYTHONIOENCODING=cp1252` with a stub OpenCode binary returning a payload containing `→`.

The runner and command provider already use UTF-8 for child pipes. The defect is confined to the adapter process. No orchestration, schema, prompt, agent, or timeout behavior changes.

## Technical Context

**Language/Version**: Python 3.12+ (project requirement), typed with mypy strict.

**Primary Dependencies**: Standard library only for this change. Existing provider, watchdog, and test fixtures are reused.

**Storage**: N/A; this is a process-stdio fix.

**Testing**: pytest. A deterministic adapter-level regression test uses the existing `stub_binary` helper, a non-ASCII response payload, and `PYTHONIOENCODING=cp1252` in the adapter's environment.

**Target Platform**: Local developer workstations; Windows cp1252 is the observed failure case, and POSIX UTF-8 must remain unaffected.

**Project Type**: Single-project Python CLI application with an importable library core.

**Performance Goals**: No measurable cost; three stream reconfigurations at process startup.

**Constraints**: The adapter must remain a normal command provider. stdout must contain exactly one JSON object. No shell interpretation. No change to role contracts.

**Scale/Scope**: One adapter module and one test module.

## Constitution Check

| Principle | Gate | Result | Evidence |
|-----------|------|--------|----------|
| I. Deterministic Control Plane | No model controls orchestration | PASS | The change only configures process stdio; the runner remains unchanged. |
| II. Bounded Model Responsibilities | Structured output validated at runtime | PASS | The response is still parsed and validated by `validate_response`; the fix only transports the bytes. |
| III. Just-In-Time Spec Execution | No new scheduling path | PASS | No planning or scheduling behavior changes. |
| IV. Durable State and Bounded Recovery | No state or budget change | PASS | No state, journal, or repair logic changes. |
| V. Evidence-Based Acceptance | Real checks; no weakening | PASS | A deterministic regression test reproduces the failure and the live rerun exercises the real path. |
| VI. Small, Typed Components | Smallest focused change | PASS | One helper in `providers/opencode.py` plus one test. |

## Project Structure

### Documentation (this feature)

```text
specs/002-provider-utf8-stdio/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/dag/providers/opencode.py       # configure adapter stdio to UTF-8
tests/unit/test_opencode_adapter.py # cp1252 regression test
```

## Design

1. Add `_configure_utf8_stdio() -> None` to `src/dag/providers/opencode.py`.
   - For each of `sys.stdin`, `sys.stdout`, and `sys.stderr`, call `reconfigure(encoding="utf-8", errors=...)` when the stream exposes it.
   - Use `errors="replace"` for stdin, `errors="strict"` for stdout, and `errors="backslashreplace"` for stderr so a diagnostic can never crash the adapter.
   - Catch `ValueError`/`OSError` per stream and continue; never mask the adapter's real result.
2. Call the helper at the very start of `main()`, before argument parsing or reading stdin.
3. Add `test_adapter_emits_non_ascii_payload_under_cp1252_stdio` to `tests/unit/test_opencode_adapter.py`:
   - Build a stub OpenCode binary whose role response is a valid `spec-planner` payload containing `→`.
   - Set `PYTHONIOENCODING=cp1252` for the adapter child.
   - Invoke through `make_provider(...).invoke(...)` and assert the payload round-trips and stdout parsing succeeds.
4. Keep `ensure_ascii=False`; the contract is UTF-8 JSON, and escaping would hide but not fix stdin/diagnostic encoding.

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| A test stream lacks `reconfigure` | Guard with `getattr`; no-op when unavailable. |
| Reconfiguration masks a real adapter error | Only encoding/errors are changed; all existing exception and exit-code paths remain. |
| Windows `.cmd` stub differences | Reuse the existing `stub_binary` helper, which already handles Windows and POSIX. |
| Non-ASCII text in diagnostics | stderr uses `backslashreplace`, guaranteeing a writable diagnostic. |

## Completion Gate

- Focused adapter tests pass, including the new cp1252 regression.
- `python -m pytest -q`, `ruff check .`, and `mypy src` pass.
- A fresh disposable live end-to-end run is executed through the real Runner/CLI and the real `opencode-go/deepseek-v4.1-flash` provider. Evidence is retained; the live result is reported separately from deterministic acceptance.
