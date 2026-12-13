# Shared Conventions — tinycalc

## Repository layout
- `src/tinycalc/` — package source; modules must import as `tinycalc` when `src` is on `sys.path`.
- `tests/` — pytest suite; the contract test is read-only.
- `checker/` — deterministic acceptance checker; read-only.
- `specs/<NNN-feature>/` — Spec Kit feature specs, one directory per spec.

## Python and dependencies
- Python 3 with the **standard library only**. No third-party runtime dependencies, no new packages, no vendored code.
- Type hints on every public function and helper. Code must pass `mypy --strict` over the touched module.

## Style
- 4-space indentation, PEP 8, module docstring, `snake_case` functions, `UPPER_SNAKE` constants.
- Prefer small, pure, single-purpose functions with early returns and no deep nesting.
- No I/O, no printing, no logging, no global mutable state, no randomness, no clock, locale, or hash-order dependence.
- Implementations must be real: no stubs, passthroughs, `...`, `TODO`, or unreachable branches.

## Public API discipline
- Export exactly the documented names with the documented signatures; do not rename, re-order required parameters, or add required arguments.
- Treat every example in the spec as a mandatory test case, including edge cases (empty input, duplicates, negatives).
- Return exactly the specified text/shape — no extra whitespace, no trailing separators, no alternative formatting.

## Tests
- Never modify, weaken, delete, skip, `xfail`, or reorder `tests/test_ranges_contract.py`.
- Additional tests, if any, go in new files under `tests/` and are purely additive.
- Tests must be deterministic: no network, no filesystem writes, no timing assumptions.

## Do not modify
- `checker/check_ranges.py`
- `tests/test_ranges_contract.py`

## Verification commands (run from repo root)
- `python checker/check_ranges.py`
- `python -m pytest -q tests`
- `python -m compileall -q src`
- `mypy --strict src/tinycalc/ranges.py`

All four must exit 0 before the work is considered done.

## Encoding and formatting
- UTF-8 source files, matching the existing line endings in the repo, final newline present, no trailing whitespace.
- Keep diffs minimal and scoped to the files the spec owns.

## Definition of done
- All acceptance commands pass locally.
- Public import path verified: `from tinycalc.ranges import summarize_ranges`.
- No unrelated files changed, no debug output or commented-out code left behind.