# Shared Conventions

## Scope

These conventions apply to every spec in this plan. There is currently a single feature spec, `001-range-summary`, which has no prerequisites and therefore sits at the root of the DAG.

## Language and Runtime

- Target Python 3 with the standard library only. No third-party runtime dependencies.
- Source lives under `src/`. The package must import as `tinycalc` when `src` is on `sys.path` (e.g. `PYTHONPATH=src` or an installed editable package).
- Do not add I/O, printing, network access, randomness, time reads, environment reads, or global mutable state to library code. All library functions must be pure and deterministic.

## Layout

- Package: `src/tinycalc/` with `__init__.py`.
- Feature module: `src/tinycalc/ranges.py`.
- Tests: `tests/` (contract test `tests/test_ranges_contract.py`).
- Checker: `checker/check_ranges.py`.
- Never move or rename existing paths referenced by the spec.

## Protected Files

- `checker/check_ranges.py` and `tests/test_ranges_contract.py` are read-only inputs. Do not modify, weaken, delete, skip, or xfail any test or checker assertion.
- Do not edit configuration solely to make checks pass; fix the implementation instead.

## Code Style

- 4-space indentation, PEP 8 naming, module-level docstrings and concise function docstrings.
- Full type annotations on all public functions and on module-level helpers. No `Any` unless unavoidable, and no blanket `# type: ignore`.
- Prefer small pure helpers (e.g. dedupe/sort, group consecutive runs, render a run) over one large function, while keeping the implementation real and non-trivial.
- Keep public signatures exactly as specified; do not rename or add required parameters.
- No dead code, stubs, `pass`-only bodies, or passthrough wrappers.

## Behavioral Invariants

- Empty input yields the empty string.
- Inputs are deduplicated and sorted ascending before rendering.
- Runs of length 1 render as `n`; length 2 render as two comma-separated entries; length 3 or more render as `start-end`.
- Pieces are joined with a single comma and no spaces.
- Negative values are supported and ranges use plain `str(start) + "-" + str(end)` (e.g. `-3--1`).

## Verification

Run from the repo root before declaring the spec complete:

1. `python checker/check_ranges.py` (must exit 0)
2. `python -m pytest -q tests` (must exit 0)
3. `python -m compileall -q src` (must exit 0)
4. mypy in strict mode over `src/tinycalc/ranges.py` (must exit 0)

If `PYTHONPATH` is required for imports during local runs, prefer setting it in the command invocation rather than adding path hacks to library code.

## Testing Guidance

- Treat the existing contract test as authoritative; add coverage only if it does not conflict with protected files.
- Cover the spec's exact examples: `[]`, `[1]`, `[1,2]`, `[1,2,3]`, `[1,2,3,5]`, `[3,1,2,4,6,7]`, `[5,5,5]`, `[0,1,2,10,11,12,13]`, `[-3,-2,-1,1]`.
- Also cover duplicates interleaved with gaps, large gaps, single negative values, and long consecutive runs.

## Change Discipline

- Make the smallest change that satisfies the spec; do not refactor unrelated code.
- Keep commits focused on the spec and leave the working tree clean of stray artifacts (no `__pycache__`, `.pyc`, or scratch files committed).
- If a check fails, diagnose and fix the implementation rather than relaxing the check.