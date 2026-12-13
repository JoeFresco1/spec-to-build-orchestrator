"""Summarize collections of integers as compact range strings."""

from __future__ import annotations


def _sorted_unique(numbers: list[int]) -> list[int]:
    """Return the input values deduplicated and sorted ascending."""
    unique: list[int] = []
    for value in sorted(numbers):
        if not unique or unique[-1] != value:
            unique.append(value)
    return unique


def _group_runs(values: list[int]) -> list[tuple[int, int]]:
    """Group ascending, already-deduplicated values into inclusive run tuples.

    A run is a maximal sequence in which each value equals the previous value
    plus one. Each run is returned as a ``(start, end)`` tuple with both
    endpoints included, so a lone value yields ``(value, value)``.
    """
    runs: list[tuple[int, int]] = []
    if not values:
        return runs
    start = values[0]
    end = start
    for value in values[1:]:
        if value == end + 1:
            end = value
        else:
            runs.append((start, end))
            start = value
            end = value
    runs.append((start, end))
    return runs


def _render_run(run: tuple[int, int]) -> str:
    """Render one inclusive run as a value, a pair, or a start-end range."""
    start, end = run
    length = end - start + 1
    if length == 1:
        return str(start)
    if length == 2:
        return str(start) + "," + str(end)
    return str(start) + "-" + str(end)


def summarize_ranges(numbers: list[int]) -> str:
    """Summarize integers as comma-separated singletons and ascending ranges."""
    if not numbers:
        return ""
    runs = _group_runs(_sorted_unique(numbers))
    return ",".join(_render_run(run) for run in runs)
