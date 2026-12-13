from __future__ import annotations

import sys
from pathlib import Path

from dag.process.watchdog import run_process


def test_zero_exit_and_captured_output(tmp_path: Path) -> None:
    outcome = run_process(
        [sys.executable, "-c", "print('hello')"],
        cwd=tmp_path,
        idle_timeout=5,
        wall_timeout=5,
    )
    assert outcome.exit_code == 0
    assert outcome.stdout.strip() == "hello"
    assert not outcome.timed_out


def test_idle_timeout_kills_silent_process(tmp_path: Path) -> None:
    outcome = run_process(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        idle_timeout=0.2,
        wall_timeout=10,
        grace_seconds=0.2,
        confirm_seconds=1,
    )
    assert outcome.timed_out
    assert outcome.idle_timed_out
    assert outcome.stop_confirmed


def test_wall_timeout_kills_active_process(tmp_path: Path) -> None:
    script = "import time\nfor _ in range(100):\n print('tick', flush=True)\n time.sleep(0.05)"
    outcome = run_process(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        idle_timeout=5,
        wall_timeout=0.25,
        grace_seconds=0.2,
        confirm_seconds=1,
    )
    assert outcome.timed_out
    assert not outcome.idle_timed_out
    assert "tick" in outcome.stdout


def test_activity_callback_receives_each_line(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []
    outcome = run_process(
        [sys.executable, "-c", "print('one'); print('two')"],
        cwd=tmp_path,
        idle_timeout=5,
        wall_timeout=5,
        on_activity=lambda stream, line: seen.append((stream, line)),
    )
    assert outcome.exit_code == 0
    assert outcome.stdout.splitlines() == ["one", "two"]
    assert [stream for stream, _line in seen] == ["stdout", "stdout"]
    assert [line.strip() for _stream, line in seen] == ["one", "two"]


def test_missing_executable_is_launch_error(tmp_path: Path) -> None:
    outcome = run_process(
        ["definitely-not-a-real-command-xyz"], cwd=tmp_path, idle_timeout=1, wall_timeout=1
    )
    assert outcome.launch_error is not None
    assert outcome.exit_code is None
