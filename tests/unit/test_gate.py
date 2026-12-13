from __future__ import annotations

import sys
from pathlib import Path

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.execution.gate import run_spec_gate
from dag.models.run_state import SpecNode
from dag.state.journal import Journal
from tests.fixtures.fake_provider import CHECK
from tests.fixtures.repos import make_repo, spec_markdown


def spec() -> SpecNode:
    return SpecNode(id="001", spec_dir="specs/001", spec_digest="e" * 64)


def config(root: Path, command: list[str]):
    return build_config(
        checks={
            "global_build": command,
            "typecheck": command,
            "spec_tests": command,
            "prior_spec_tests": command,
        },
        repo_root=root,
    )


def test_four_checks_and_no_rerun_on_pass(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    paths = RunPaths(fixture.root, "run-gate")
    result = run_spec_gate(
        paths=paths,
        repo=fixture.git,
        config=config(fixture.root, CHECK),
        spec=spec(),
        journal=Journal(paths.journal_path),
    )
    assert result.passed
    assert not result.rerun
    assert [check.kind for check in result.checks] == [
        "spec-tests",
        "global-build",
        "typecheck",
        "prior-spec-tests",
    ]


def test_failed_gate_reruns_once_and_records_both_runs(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    script = (
        "from pathlib import Path;"
        "p=Path('.dag/runs/gate_count');"
        "p.parent.mkdir(parents=True,exist_ok=True);"
        "n=int(p.read_text())+1 if p.exists() else 1;"
        "p.write_text(str(n));"
        "raise SystemExit(0 if n > 4 else 1)"
    )
    paths = RunPaths(fixture.root, "run-gate")
    result = run_spec_gate(
        paths=paths,
        repo=fixture.git,
        config=config(fixture.root, [sys.executable, "-c", script]),
        spec=spec(),
        journal=Journal(paths.journal_path),
    )
    assert result.passed
    assert result.rerun
    assert sorted({check.gate_run for check in result.checks}) == [1, 2]
    assert len(result.checks) == 8


def test_unlaunchable_gate_check_never_passes(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    paths = RunPaths(fixture.root, "run-gate")
    result = run_spec_gate(
        paths=paths,
        repo=fixture.git,
        config=config(fixture.root, ["definitely-not-a-real-command-xyz"]),
        spec=spec(),
        journal=Journal(paths.journal_path),
    )
    assert not result.passed
    assert result.rerun
    assert all(check.outcome == "unlaunchable" for check in result.checks)
