from __future__ import annotations

import json
from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.errors import StateError
from dag.models.run_state import RunState, SpecNode
from dag.state.store import read_state, save_state

SHA = "a" * 40


def make_state() -> RunState:
    return RunState(
        run_id="run-store",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-store",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(
                id="001",
                spec_dir="specs/001",
                spec_digest="e" * 64,
                depends_on=[],
            )
        ],
    )


def test_atomic_write_read_and_backup(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-store")
    state = make_state()
    save_state(paths, state)
    assert read_state(paths).run_id == "run-store"
    state.run_status = "running"
    save_state(paths, state)
    assert paths.backup_state_path.exists()
    assert read_state(paths).run_status == "running"


def test_corrupt_snapshot_raises(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-store")
    paths.ensure()
    paths.state_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StateError, match="unreadable"):
        read_state(paths)


def test_corrupt_snapshot_does_not_load_older_backup_budget(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-store")
    state = make_state()
    save_state(paths, state)
    state.spec("001").tier1_fixes_used = 2
    state.spec("001").tier2_rebuilds_used = 1
    state.run_status = "running"
    save_state(paths, state)

    backup = json.loads(paths.backup_state_path.read_text(encoding="utf-8"))
    assert backup["specs"][0]["tier1FixesUsed"] == 0
    assert backup["specs"][0]["tier2RebuildsUsed"] == 0
    assert backup["runStatus"] == "planned"

    paths.state_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StateError, match="refusing to load backup"):
        read_state(paths)


def test_corrupt_snapshot_and_backup_fail_closed(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-store")
    state = make_state()
    save_state(paths, state)
    state.run_status = "running"
    save_state(paths, state)
    paths.state_path.write_text("{not json", encoding="utf-8")
    paths.backup_state_path.write_text("{also not json", encoding="utf-8")
    with pytest.raises(StateError, match="refusing to load backup"):
        read_state(paths)


def test_unknown_schema_version_raises(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-store")
    paths.ensure()
    paths.state_path.write_text('{"schemaVersion": 2}', encoding="utf-8")
    with pytest.raises(StateError, match="schemaVersion"):
        read_state(paths)
