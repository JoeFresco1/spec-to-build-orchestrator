"""Atomic controller lock with safe stale takeover policy."""

from __future__ import annotations

import json
import os
import socket
import uuid
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from dag.artifacts import RunPaths
from dag.errors import LockContentionError
from dag.models.base import CamelModel, utcnow
from dag.state.journal import Journal

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is a declared dependency
    psutil = None


class LockInfo(CamelModel):
    pid: int
    host: str
    token: str
    created_at: datetime
    process_start_time: float | None = None


TAKEOVER_GUARD_SUFFIX = ".takeover"


def _guard_path(path: Path) -> Path:
    return path.with_name(path.name + TAKEOVER_GUARD_SUFFIX)


def _read_lock(path: Path) -> LockInfo | None:
    try:
        return LockInfo.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _live(pid: int, expected_start: float | None) -> bool | None:
    """Return True/False, or None when liveness cannot be established."""
    if psutil is None:
        return None
    try:
        process = psutil.Process(pid)
        if not process.is_running():
            return False
        actual = process.create_time()
        return not (expected_start is not None and abs(actual - expected_start) > 1.0)
    except psutil.NoSuchProcess:
        return False
    except (psutil.AccessDenied, OSError):
        return None


def _existing_guard_error(guard: Path, lock_path: Path) -> LockContentionError:
    info = _read_lock(guard)
    owner = f"pid {info.pid} on host {info.host}" if info is not None else "an unreadable owner"
    return LockContentionError(
        f"takeover guard {guard} already exists ({owner}); inspect the guard owner and the "
        f"controller lock at {lock_path}, then remove {guard} manually if no controller is "
        "running"
    )


class ControllerLock:
    def __init__(self, paths: RunPaths, journal: Journal | None = None) -> None:
        self.paths = paths
        self.journal = journal
        self.token: str | None = None

    def acquire(self) -> LockInfo:
        self.paths.ensure()
        path = self.paths.lock_path
        info = LockInfo(
            pid=os.getpid(),
            host=socket.gethostname(),
            token=str(uuid.uuid4()),
            created_at=utcnow(),
            process_start_time=_process_start_time(os.getpid()),
        )
        for _ in range(3):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                existing = _read_lock(path)
                if existing is None:
                    raise LockContentionError(
                        f"controller lock is unreadable at {path}; verify the owner and remove it"
                    ) from None
                if existing.host != socket.gethostname():
                    raise LockContentionError(
                        f"run is locked by pid {existing.pid} on host {existing.host}; "
                        "refusing to steal a cross-host lock"
                    ) from None
                live = _live(existing.pid, existing.process_start_time)
                if live is True:
                    raise LockContentionError(
                        f"run is locked by pid {existing.pid} on host {existing.host}; "
                        "stop that controller or wait for it to exit"
                    ) from None
                if live is None:
                    raise LockContentionError(
                        f"cannot prove pid {existing.pid} is dead; verify and remove {path}"
                    ) from None
                self._take_over_stale(path, existing)
                continue
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(info.model_dump(by_alias=True, mode="json"), handle)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            guard = _guard_path(path)
            if guard.exists():
                # Never remove another controller's takeover guard. Release only the
                # lock we just created, then fail closed for manual recovery.
                current = _read_lock(path)
                if current is not None and current.token == info.token:
                    path.unlink(missing_ok=True)
                raise _existing_guard_error(guard, path) from None
            self.token = info.token
            return info
        raise LockContentionError(f"could not acquire controller lock at {path}")

    def _take_over_stale(self, path: Path, existing: LockInfo) -> None:
        guard = _guard_path(path)
        guard_token = self._claim_takeover_guard(guard)
        try:
            current = _read_lock(path)
            if current is None:
                return
            if current.token != existing.token:
                raise LockContentionError(
                    f"another controller replaced the stale lock at {path}; "
                    "refusing to unlink it"
                ) from None
            if _live(current.pid, current.process_start_time) is not False:
                raise LockContentionError(
                    f"cannot prove the lock owner pid {current.pid} is dead; "
                    f"verify the owner and remove {path} manually"
                ) from None
            if self.journal is not None:
                self.journal.append(
                    "lock-takeover",
                    {"previousPid": current.pid, "previousHost": current.host},
                )
            path.unlink(missing_ok=True)
        finally:
            # Only the controller that created the guard may remove it, and only when
            # the guard still carries this takeover's token.
            current_guard = _read_lock(guard)
            if current_guard is not None and current_guard.token == guard_token:
                guard.unlink(missing_ok=True)

    def _claim_takeover_guard(self, guard: Path) -> str:
        info = LockInfo(
            pid=os.getpid(),
            host=socket.gethostname(),
            token=str(uuid.uuid4()),
            created_at=utcnow(),
            process_start_time=_process_start_time(os.getpid()),
        )
        try:
            fd = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise _existing_guard_error(guard, self.paths.lock_path) from None
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(info.model_dump(by_alias=True, mode="json"), handle)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            guard.unlink(missing_ok=True)
            raise
        return info.token

    def release(self) -> None:
        if self.token is None:
            return
        existing = _read_lock(self.paths.lock_path)
        if existing is not None and existing.token == self.token:
            self.paths.lock_path.unlink(missing_ok=True)
        self.token = None

    def hold(self) -> _LockContext:
        return _LockContext(self)

    def __enter__(self) -> ControllerLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


class _LockContext:
    def __init__(self, lock: ControllerLock) -> None:
        self.lock = lock

    def __enter__(self) -> ControllerLock:
        self.lock.acquire()
        return self.lock

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.lock.release()


def _process_start_time(pid: int) -> float | None:
    if psutil is None:
        return None
    try:
        return float(psutil.Process(pid).create_time())
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return None


def lock_status(paths: RunPaths) -> dict[str, Any] | None:
    path = paths.lock_path
    info = _read_lock(path)
    if info is None:
        return None
    return info.model_dump(by_alias=True, mode="json")
