from __future__ import annotations

import json
import os
import socket
from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.errors import LockContentionError
from dag.state.journal import Journal
from dag.state.lock import TAKEOVER_GUARD_SUFFIX, ControllerLock


def stale_lock_record() -> dict[str, object]:
    return {
        "pid": 99999999,
        "host": socket.gethostname(),
        "token": "dead-token",
        "createdAt": "2026-01-01T00:00:00Z",
        "processStartTime": None,
    }


def guard_record(pid: int, token: str = "guard-token") -> dict[str, object]:
    return {
        "pid": pid,
        "host": socket.gethostname(),
        "token": token,
        "createdAt": "2026-01-01T00:00:00Z",
        "processStartTime": None,
    }


def guard_path(paths: RunPaths) -> Path:
    return paths.lock_path.with_name(paths.lock_path.name + TAKEOVER_GUARD_SUFFIX)


def test_live_contention_refuses(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    first = ControllerLock(paths, Journal(paths.journal_path))
    first.acquire()
    try:
        second = ControllerLock(paths, Journal(paths.journal_path))
        with pytest.raises(LockContentionError, match="locked by pid"):
            second.acquire()
    finally:
        first.release()


def test_dead_same_host_pid_is_taken_over(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    paths.lock_path.write_text(
        json.dumps(
            {
                "pid": 99999999,
                "host": socket.gethostname(),
                "token": "dead-token",
                "createdAt": "2026-01-01T00:00:00Z",
                "processStartTime": None,
            }
        ),
        encoding="utf-8",
    )
    journal = Journal(paths.journal_path)
    lock = ControllerLock(paths, journal)
    lock.acquire()
    try:
        assert lock.token != "dead-token"
        assert any(event.type == "lock-takeover" for event in journal.read_events())
        assert not guard_path(paths).exists()
    finally:
        lock.release()


def test_cross_host_lock_is_never_stolen(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    paths.lock_path.write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "host": "other-host.invalid",
                "token": "remote",
                "createdAt": "2026-01-01T00:00:00Z",
                "processStartTime": None,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(LockContentionError, match="cross-host"):
        ControllerLock(paths).acquire()


def test_live_takeover_guard_prevents_a_second_takeover(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    stale = stale_lock_record()
    paths.lock_path.write_text(json.dumps(stale), encoding="utf-8")
    guard = guard_path(paths)
    guard_record_value = guard_record(os.getpid())
    guard.write_text(json.dumps(guard_record_value), encoding="utf-8")
    with pytest.raises(LockContentionError, match="already exists"):
        ControllerLock(paths).acquire()
    assert json.loads(paths.lock_path.read_text(encoding="utf-8")) == stale
    assert json.loads(guard.read_text(encoding="utf-8")) == guard_record_value
    guard.unlink()
    lock = ControllerLock(paths)
    lock.acquire()
    try:
        assert lock.token != "dead-token"
    finally:
        lock.release()


def test_unreadable_takeover_guard_fails_closed_with_manual_recovery(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    stale = stale_lock_record()
    paths.lock_path.write_text(json.dumps(stale), encoding="utf-8")
    guard = guard_path(paths)
    guard.write_text("other contender\n", encoding="utf-8")
    with pytest.raises(LockContentionError, match=r"remove .*manually"):
        ControllerLock(paths).acquire()
    assert json.loads(paths.lock_path.read_text(encoding="utf-8")) == stale
    assert guard.exists()


def test_dead_owner_takeover_guard_is_not_reclaimed(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    stale = stale_lock_record()
    paths.lock_path.write_text(json.dumps(stale), encoding="utf-8")
    guard = guard_path(paths)
    dead_guard = guard_record(99999999)
    guard.write_text(json.dumps(dead_guard), encoding="utf-8")

    with pytest.raises(LockContentionError, match=r"remove .*manually"):
        ControllerLock(paths).acquire()
    assert json.loads(guard.read_text(encoding="utf-8")) == dead_guard
    assert json.loads(paths.lock_path.read_text(encoding="utf-8")) == stale

    guard.unlink()
    journal = Journal(paths.journal_path)
    lock = ControllerLock(paths, journal)
    lock.acquire()
    try:
        assert lock.token != "dead-token"
        assert not guard.exists()
        assert any(event.type == "lock-takeover" for event in journal.read_events())
    finally:
        lock.release()


def test_leftover_takeover_guard_blocks_fresh_acquisition_and_remains_intact(
    tmp_path: Path,
) -> None:
    paths = RunPaths(tmp_path, "run-lock")
    paths.ensure()
    guard = guard_path(paths)
    dead_guard = guard_record(99999999)
    guard.write_text(json.dumps(dead_guard), encoding="utf-8")

    with pytest.raises(LockContentionError, match=r"remove .*manually"):
        ControllerLock(paths).acquire()
    assert json.loads(guard.read_text(encoding="utf-8")) == dead_guard
    assert not paths.lock_path.exists()

    guard.unlink()
    lock = ControllerLock(paths)
    lock.acquire()
    try:
        assert lock.token
        assert not guard.exists()
    finally:
        lock.release()
