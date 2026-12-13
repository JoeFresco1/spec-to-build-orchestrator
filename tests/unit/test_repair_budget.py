from __future__ import annotations

from pathlib import Path

from dag.artifacts import RunPaths
from dag.models.run_state import RunState, SpecNode
from dag.repair.ladder import reserve_tier1, reserve_tier2
from dag.state.journal import Journal
from dag.state.reconcile import merge_budgets

SHA = "a" * 40


def state() -> RunState:
    return RunState(
        run_id="run-budget",
        run_status="running",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-budget",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[SpecNode(id="001", spec_dir="specs/001", spec_digest="e" * 64)],
    )


def test_budget_is_reserved_before_use_and_persists(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-budget")
    run = state()
    journal = Journal(paths.journal_path)
    assert reserve_tier1(paths=paths, state=run, spec=run.spec("001"), journal=journal)
    assert run.spec("001").tier1_fixes_used == 1
    assert any(event.type == "budget-reserved" for event in journal.read_events())
    assert reserve_tier1(paths=paths, state=run, spec=run.spec("001"), journal=journal)
    assert not reserve_tier1(paths=paths, state=run, spec=run.spec("001"), journal=journal)
    assert run.spec("001").tier1_fixes_used == 2


def test_tier2_is_at_most_one(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-budget")
    run = state()
    journal = Journal(paths.journal_path)
    assert reserve_tier2(paths=paths, state=run, spec=run.spec("001"), journal=journal)
    assert not reserve_tier2(paths=paths, state=run, spec=run.spec("001"), journal=journal)
    assert run.spec("001").tier2_rebuilds_used == 1


def test_monotonic_budget_merge_never_decrements(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-budget")
    journal = Journal(paths.journal_path)
    journal.append(
        "budget-reserved",
        {"tier1FixesUsed": 2, "tier2RebuildsUsed": 1},
        spec_id="001",
    )
    run = state()
    merge_budgets(paths, run, journal.read_events())
    assert run.spec("001").tier1_fixes_used == 2
    assert run.spec("001").tier2_rebuilds_used == 1
    run.spec("001").tier1_fixes_used = 1
    merge_budgets(paths, run, journal.read_events())
    assert run.spec("001").tier1_fixes_used == 2
