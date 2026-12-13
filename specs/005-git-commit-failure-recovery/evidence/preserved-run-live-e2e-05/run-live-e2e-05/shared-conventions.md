# Shared conventions

## Scope and source of truth
- The selected spec set is exactly `specs/001-range-summary/spec.md`. Implement only what that spec requires; do not add extra features, modules, or dependencies.
- `checker/check_ranges.py` and `tests/test_ranges_contract.py` are read-only acceptance artifacts. Never modify, weaken, skip, or xfail them.

## Repository layout
- All production code lives under `src/`, importable with `src` on `sys.path`.
- Create `src/tinycalc/__init__.py` (may be empty) and `src/tinycalc/ranges.py`.
- Do not add packaging files, CI config, or new top-level directories; the spec and the existing acceptance commands define the contract.
- Keep generated artifacts out of version control; `.dag/` is runtime state, not a deliverable. Do not edit files under `.dag/`.

## Python and typing
- Target Python 3.10+ but keep code portable: every module starts with `from __future__ import annotations`, so `list[int]` annotations are safe.
- Use only the Python standard library. No third-party imports, no `sys.path` manipulation inside library code.
- All public functions must be fully annotated on parameters and return types. The implementation must pass `python -m mypy --strict src/tinycalc/ranges.py` with no ignores, no `Any`, and no untyped helpers.
- Prefer straightforward, readable code over clever one-liners; helper functions must also be annotated.

## Implementation style
- Pure, deterministic functions only: no I/O, no printing, no logging, no environment or time access, no global mutable state, no caches with observable behavior.
- Do not mutate the caller's list: deduplicate and sort into a new sequence.
- Keep formatting logic explicit: rendered pieces joined with a single comma and no whitespace; ranges always `f"{start}-{end}"`, which yields `-3--1` for negative runs.
- Ordering guarantees: deduplicate, sort ascending, then walk consecutive runs. A run of 1 renders as the bare number, a run of 2 renders as two comma-separated numbers, and a run of 3+ renders as `start-end`.
- Handle the empty input by returning `""`; this must be the first behavior covered and must not rely on exceptions or special-casing downstream.
- Keep docstrings short and behavior-focused.

## Testing and validation
- Run the full acceptance set from the repository root before declaring the work done:
  - `python checker/check_ranges.py`
  - `python -m pytest -q tests`
  - `python -m compileall -q src`
  - `python -m mypy --strict src/tinycalc/ranges.py`
- All four commands must exit 0. The checker is independent evidence; never satisfy it by special-casing its inputs.
- If a dependency such as `pytest` or `mypy` is missing, report the environment gap instead of modifying tests or adding project configuration.
- Verify manually that the spec examples produce the exact expected strings, including `[] -> ""`, `[1, 2] -> "1,2"`, `[1, 2, 3] -> "1-3"`, and `[-3, -2, -1, 1] -> "-3--1,1"`.

## Change hygiene
- Keep the diff minimal: the feature should add the `tinycalc` package and nothing else.
- Do not reformat or edit existing checked-in files.
- Prefer small, focused commits if committing is requested; do not commit `.dag/` runtime state.
- If a spec requirement is ambiguous, follow the exact examples in `spec.md` as the authoritative behavior and note the interpretation in the commit message or final summary.
