# Shared conventions

## Environment

- Target Python 3.10+ (the code uses builtin generics such as `list[int]` and `from __future__ import annotations`).
- Run all commands from the repository root; on Windows use PowerShell syntax.
- Standard library only. No third-party runtime dependencies; `pytest`/`mypy` are tooling only, not imports.
- Do not add packaging metadata (`pyproject.toml`, `setup.py`) unless a spec explicitly asks for it.

## Repository layout

- Source lives under the `src` layout: `src/tinycalc/<module>.py`.
- The package must import as `tinycalc`, so tests and checkers prepend `src` to `sys.path` (`sys.path.insert(0, str(ROOT / "src"))`). Do not rely on an installed package.
- One focused module per feature; for the current feature the module is `src/tinycalc/ranges.py`.
- Contract tests live in `tests/`; independent checkers live in `checker/`. Both are read-only inputs.

## Code style

- Start modules with `from __future__ import annotations`.
- Fully annotate every public function and its return type; keep `mypy --strict` clean.
- Prefer small pure, deterministic functions. No I/O, printing, network access, filesystem writes, RNG, or global mutable state.
- No stubs, placeholders, or passthrough bodies: the implementation must really compute the described behavior.
- Formatting: 4-space indentation, double-quoted strings, a single trailing newline, no trailing whitespace, lines comfortably under 100 characters.
- Favor explicit, readable control flow over clever one-liners; comment only non-obvious rationale.
- Public names are contract. Do not rename, move, or change the signature of an exported function (`summarize_ranges(numbers: list[int]) -> str`).

## Verification (each must exit 0)

- `python checker/check_ranges.py`
- `python -m pytest -q tests`
- `python -m compileall -q src`
- `mypy --strict src/tinycalc/ranges.py`

Run the full set before declaring a spec complete, and report the exact commands and outcomes.

## Guardrails

- Never modify, weaken, delete, skip, or xfail anything under `checker/` or `tests/`.
- Never edit files under `specs/`; they are the source of truth.
- When a check fails, fix the source module, not the test or checker.
- Keep changes additive and scoped to the spec; avoid touching unrelated modules.
- Leave the working tree free of scratch files, caches, and debug output (`.gitignore` already excludes generated artifacts).