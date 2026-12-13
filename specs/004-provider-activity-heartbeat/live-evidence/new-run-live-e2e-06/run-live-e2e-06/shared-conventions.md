# Shared Conventions

## Scope and precedence
- These conventions apply to every spec in this run. Where a spec conflicts with this document, the spec wins; where both are silent, follow the surrounding repository code.
- One spec equals one deliverable. Do not expand scope into adjacent features, packaging, or tooling changes.

## Repository layout
- Library code lives under `src/`. The importable package is `src/tinycalc/` and must import as `tinycalc` when `src` is on `sys.path`.
- `src/tinycalc/__init__.py` defines the package and should stay minimal (docstring, optional `__all__`); no side effects or heavy imports.
- One concern per module: `src/tinycalc/ranges.py` exposes `summarize_ranges`.
- Tests live in `tests/` as `test_*.py`. The independent checker lives in `checker/`.
- Never commit `__pycache__/`, `.mypy_cache/`, `.pytest_cache/`, or other generated artifacts; they are ignored by `.gitignore`.

## Python style
- Target the interpreter already used by the repo; start modules with `from __future__ import annotations`.
- Standard library only. No third-party runtime dependencies, no new packages, no network access.
- Four-space indentation, snake_case for functions/variables/modules, PascalCase only for classes, UPPER_SNAKE_CASE for constants, module-level docstrings on public modules.
- Keep functions small and single-purpose; prefer explicit loops and early exits over clever one-liners. Public functions get a concise docstring describing input, output, and edge cases.
- Pure and deterministic: no I/O, no printing, no logging, no randomness, no time or environment reads, no global mutable state. Inputs must not be mutated unless the spec explicitly requires it; copy before sorting or de-duplicating.

## Typing
- Annotate every function signature and return type; mypy strict over touched modules must pass with zero errors.
- Use built-in generics (`list[int]`, `dict[str, int]`), `str`/`int` as appropriate, and avoid `Any`; do not silence errors with `# type: ignore` unless unavoidable and justified in a comment.
- Prefer narrow helper functions with clear types over complicated inline expressions.

## Behavior and error handling
- Follow the spec's exact output contract character for character (separators, spaces, negative-number rendering).
- Handle documented edge cases explicitly: empty input, duplicates, single values, pairs, runs, negatives, unsorted input.
- Validate only what the spec requires; raise built-in exceptions with clear messages rather than silently coercing bad input. Never swallow exceptions.

## Tests
- Tests are deterministic, fast, and independent; no sleeps, network, or order dependence. Each test asserts one behavior and has a descriptive name.
- Cover the spec's exact examples plus at least one boundary case per rule; reuse table-driven cases where it reduces duplication.
- Do not weaken, delete, skip, or xfail existing tests. Do not edit `tests/test_ranges_contract.py` or `checker/check_ranges.py`; treat both as authoritative external oracles.
- New tests belong in new test files; modifying shared test files is allowed only when the spec explicitly permits it.

## Acceptance commands
Run from the repository root and require exit code 0:
- `python checker/check_ranges.py`
- `python -m pytest -q tests`
- `python -m compileall -q src`
- `mypy --strict src/tinycalc/ranges.py`

## Definition of done
- The spec's public API exists exactly as named and imports as documented.
- The implementation is a real implementation, not a stub, passthrough, or hardcoded lookup of the examples.
- All acceptance commands above pass locally, and the working tree contains no generated files or unrelated edits.
- Report any deviation from the spec instead of silently changing the contract.