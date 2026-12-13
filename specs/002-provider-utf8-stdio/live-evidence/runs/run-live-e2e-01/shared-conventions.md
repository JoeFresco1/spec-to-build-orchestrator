# Shared conventions

## Scope
These conventions apply to every spec in this plan. The plan currently contains a single foundation spec, `specs/001-range-summary`, which has no dependencies and must be completed first.

## Package layout
- Library code lives under `src/tinycalc/` and must import as `tinycalc` when `src` is on `sys.path`.
- Every module starts with `from __future__ import annotations`.
- Public functions carry full type annotations; no `Any` unless genuinely unavoidable.
- Use only the Python standard library. No third-party runtime dependencies.

## API and behavior contracts
- Match the exact public signatures named in each spec (for `001`: `summarize_ranges(numbers: list[int]) -> str` in `src/tinycalc/ranges.py`).
- Functions are pure and deterministic: no I/O, no `print`, no global mutable state, no randomness, no reliance on dict/set iteration order.
- Never mutate caller-supplied arguments; build new lists internally.
- Follow the spec's exact output formatting rules byte-for-byte (separators, spacing, signs, ordering).
- Prefer small helper functions with explicit names over dense one-liners.

## Testing
- Do not modify, weaken, skip, or xfail any existing test.
- Do not modify `checker/check_ranges.py` or `tests/test_ranges_contract.py`.
- New tests, if any, go under `tests/` and use pytest style (`test_*` functions with plain `assert`).
- Tests must be independent of working directory: derive paths from `Path(__file__).resolve().parents[1]` and insert `src` on `sys.path`.
- Cover the spec's exact examples plus edge cases (empty input, duplicates, negatives, single values, two-value groups).

## Code style
- 4-space indentation, LF endings, UTF-8, trailing newline at end of file.
- Keep lines under ~100 characters.
- Module-level docstring summarizing purpose; docstrings on public functions describing inputs/outputs rather than restating code.
- No dead code, no stubs, no passthrough placeholders � implementations must be real.

## Verification gates
Every spec must pass, from the repo root, before it is considered done:
1. `python checker/check_ranges.py` exits 0.
2. `python -m pytest -q tests` exits 0.
3. `python -m compileall -q src` exits 0.
4. `mypy --strict src/tinycalc/ranges.py` exits 0 (no untyped defs, no implicit `Any`).

## Workflow and change discipline
- Foundations first: implement the pure library function before wiring tests or broader tooling.
- Keep commits/patches focused on one spec at a time; do not reformat unrelated files.
- Do not add packaging metadata, CI config, or dependencies unless the spec asks for it.
- If a spec conflicts with an existing test or checker, fix the implementation, not the test.
- Re-run all four verification gates after the final edit and report exact command output.