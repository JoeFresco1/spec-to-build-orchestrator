from __future__ import annotations

import sys
from pathlib import Path

from dag.artifacts import RunPaths
from dag.process.checks import run_check


def paths(tmp_path: Path) -> RunPaths:
    return RunPaths(tmp_path, "run-checks")


def test_missing_check_is_not_a_skip(tmp_path: Path) -> None:
    result = run_check(
        paths=paths(tmp_path),
        kind="global-build",
        argv=None,
        cwd=tmp_path,
        repo_root=tmp_path,
        timeout_seconds=5,
    )
    assert result.outcome == "missing"
    assert result.exit_code is None


def test_unlaunchable_check(tmp_path: Path) -> None:
    result = run_check(
        paths=paths(tmp_path),
        kind="typecheck",
        argv=["definitely-not-a-real-command-xyz"],
        cwd=tmp_path,
        repo_root=tmp_path,
        timeout_seconds=5,
    )
    assert result.outcome == "unlaunchable"


def test_timeout_check(tmp_path: Path) -> None:
    result = run_check(
        paths=paths(tmp_path),
        kind="spec-tests",
        argv=[sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        repo_root=tmp_path,
        timeout_seconds=0.2,
        grace_seconds=0.2,
        confirm_seconds=1,
    )
    assert result.outcome == "timeout"
    assert result.timed_out


def test_captured_output_and_gate_run(tmp_path: Path) -> None:
    result = run_check(
        paths=paths(tmp_path),
        kind="spec-tests",
        argv=[sys.executable, "-c", "print('out'); print('err', file=__import__('sys').stderr)"],
        cwd=tmp_path,
        repo_root=tmp_path,
        timeout_seconds=5,
        gate_run=2,
    )
    assert result.outcome == "passed"
    assert result.gate_run == 2
    assert "out" in (tmp_path / result.stdout_path).read_text(encoding="utf-8")
    assert "err" in (tmp_path / result.stderr_path).read_text(encoding="utf-8")
