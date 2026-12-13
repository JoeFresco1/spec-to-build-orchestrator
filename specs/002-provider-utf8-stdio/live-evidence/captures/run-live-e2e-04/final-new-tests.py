"""Supplementary example coverage for :func:`tinycalc.ranges.summarize_ranges`."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tinycalc.ranges import summarize_ranges  # noqa: E402


def test_empty_example() -> None:
    assert summarize_ranges([]) == ""


def test_single_value_example() -> None:
    assert summarize_ranges([1]) == "1"


def test_pair_example() -> None:
    assert summarize_ranges([1, 2]) == "1,2"


def test_triple_example() -> None:
    assert summarize_ranges([1, 2, 3]) == "1-3"


def test_range_plus_trailing_singleton_example() -> None:
    assert summarize_ranges([1, 2, 3, 5]) == "1-3,5"


def test_unsorted_mixed_example() -> None:
    assert summarize_ranges([3, 1, 2, 4, 6, 7]) == "1-4,6,7"


def test_all_duplicates_example() -> None:
    assert summarize_ranges([5, 5, 5]) == "5"


def test_two_runs_example() -> None:
    assert summarize_ranges([0, 1, 2, 10, 11, 12, 13]) == "0-2,10-13"


def test_negative_run_example() -> None:
    assert summarize_ranges([-3, -2, -1, 1]) == "-3--1,1"


def test_duplicates_interleaved_with_gaps() -> None:
    assert summarize_ranges([7, 1, 2, 2, 3, 7, 8, 8]) == "1-3,7,8"


def test_large_gap_splits_runs() -> None:
    assert (
        summarize_ranges([1, 2, 3, 1_000_000, 1_000_001, 1_000_002])
        == "1-3,1000000-1000002"
    )


def test_single_negative_value() -> None:
    assert summarize_ranges([-42]) == "-42"


def test_long_consecutive_run() -> None:
    assert summarize_ranges(list(range(1, 101))) == "1-100"
