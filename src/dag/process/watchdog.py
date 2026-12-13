"""Deterministic process supervision: idle/wall timeouts and tree termination."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import psutil
except ImportError:  # pragma: no cover - declared dependency
    psutil = None


@dataclass
class ProcessOutcome:
    argv: list[str]
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    idle_timed_out: bool
    stop_confirmed: bool
    duration_ms: int
    launch_error: str | None = None
    stop_evidence: dict[str, Any] = field(default_factory=dict)


def _reader(
    pipe: Any,
    sink: list[str],
    activity: list[float],
    stream: str,
    on_activity: Callable[[str, str], None] | None,
) -> None:
    try:
        while True:
            chunk = pipe.readline()
            if not chunk:
                break
            sink.append(chunk)
            activity[0] = time.monotonic()
            if on_activity is not None:
                # Diagnostics must never stop pipe draining or lose captured output.
                with suppress(Exception):
                    on_activity(stream, chunk)
    finally:
        with suppress(Exception):
            pipe.close()


def _process_tree(pid: int) -> list[Any]:
    if psutil is None:
        return []
    try:
        root = psutil.Process(pid)
        return [root, *root.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return []


def terminate_tree(pid: int, *, grace_seconds: float, confirm_seconds: float) -> tuple[bool, dict[str, Any]]:
    processes = _process_tree(pid)
    pids = [proc.pid for proc in processes]
    evidence: dict[str, Any] = {"pids": pids}
    for proc in reversed(processes):
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            proc.terminate()
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        alive = [proc for proc in processes if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE]
        if not alive:
            break
        time.sleep(0.05)
    survivors = []
    for proc in processes:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                survivors.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    for proc in reversed(survivors):
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            proc.kill()
    confirm_deadline = time.monotonic() + confirm_seconds
    while time.monotonic() < confirm_deadline:
        alive = []
        for proc in processes:
            try:
                if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                    alive.append(proc.pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if not alive:
            evidence["remainingPids"] = []
            return True, evidence
        time.sleep(0.05)
    remaining = []
    for proc in processes:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                remaining.append(proc.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    evidence["remainingPids"] = remaining
    return not remaining, evidence


def run_process(
    argv: list[str],
    *,
    cwd: str | Path,
    idle_timeout: float,
    wall_timeout: float,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
    grace_seconds: float = 15.0,
    confirm_seconds: float = 5.0,
    on_activity: Callable[[str, str], None] | None = None,
) -> ProcessOutcome:
    start = time.monotonic()
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    activity = [start]
    creationflags = 0
    start_new_session = False
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        start_new_session = True
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=env,
            creationflags=creationflags,
            start_new_session=start_new_session,
        )
    except FileNotFoundError as exc:
        return ProcessOutcome(
            argv=argv,
            exit_code=None,
            stdout="",
            stderr="",
            timed_out=False,
            idle_timed_out=False,
            stop_confirmed=True,
            duration_ms=int((time.monotonic() - start) * 1000),
            launch_error=f"executable not found: {exc}",
        )
    except OSError as exc:
        return ProcessOutcome(
            argv=argv,
            exit_code=None,
            stdout="",
            stderr="",
            timed_out=False,
            idle_timed_out=False,
            stop_confirmed=True,
            duration_ms=int((time.monotonic() - start) * 1000),
            launch_error=f"could not launch: {exc}",
        )
    assert proc.stdout is not None and proc.stderr is not None
    out_thread = threading.Thread(
        target=_reader,
        args=(proc.stdout, stdout_parts, activity, "stdout", on_activity),
        daemon=True,
    )
    err_thread = threading.Thread(
        target=_reader,
        args=(proc.stderr, stderr_parts, activity, "stderr", on_activity),
        daemon=True,
    )
    out_thread.start()
    err_thread.start()
    if input_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(input_text)
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    timed_out = False
    idle_timed_out = False
    stop_confirmed = True
    stop_evidence: dict[str, Any] = {}
    while proc.poll() is None:
        now = time.monotonic()
        if now - start > wall_timeout:
            timed_out = True
        elif now - activity[0] > idle_timeout:
            timed_out = True
            idle_timed_out = True
        if timed_out:
            stop_confirmed, stop_evidence = terminate_tree(
                proc.pid, grace_seconds=grace_seconds, confirm_seconds=confirm_seconds
            )
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=max(1.0, confirm_seconds))
            break
        time.sleep(0.02)
    with suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=1.0)
    out_thread.join(timeout=2.0)
    err_thread.join(timeout=2.0)
    return ProcessOutcome(
        argv=argv,
        exit_code=proc.returncode,
        stdout="".join(stdout_parts),
        stderr="".join(stderr_parts),
        timed_out=timed_out,
        idle_timed_out=idle_timed_out,
        stop_confirmed=stop_confirmed,
        duration_ms=int((time.monotonic() - start) * 1000),
        stop_evidence=stop_evidence,
    )
