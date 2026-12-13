"""Atomic snapshot persistence with backup and validation."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.errors import StateError
from dag.models.base import digest_json
from dag.models.run_state import RunState


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        _fsync_dir(path.parent)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        _fsync_dir(path.parent)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def save_state(paths: RunPaths, state: RunState) -> None:
    paths.ensure()
    payload = state.model_dump(by_alias=True, mode="json")
    if paths.state_path.exists():
        try:
            json.loads(paths.state_path.read_text(encoding="utf-8"))
            shutil.copy2(paths.state_path, paths.backup_state_path)
        except (OSError, json.JSONDecodeError):
            pass
    write_json_atomic(paths.state_path, payload)


class _UnreadableState(StateError):
    pass


def _read_state_file(path: Path) -> RunState:
    if not path.exists():
        raise _UnreadableState(f"run state not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _UnreadableState(f"run state is unreadable: {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise _UnreadableState("run state must be a JSON object")
    if raw.get("schemaVersion") != 1:
        raise StateError(
            f"unsupported run-state schemaVersion {raw.get('schemaVersion')!r}; expected 1"
        )
    try:
        return RunState.model_validate(raw)
    except ValueError as exc:
        raise StateError(f"run state failed validation: {exc}") from exc


def read_state(paths: RunPaths) -> RunState:
    """Read the durable snapshot, failing closed when it cannot be trusted.

    ``run-state.bak.json`` is the previous snapshot, so loading it automatically
    could roll a persisted repair budget or completed work backwards. A backup is
    therefore never used as a silent fallback; it is left for manual recovery.
    """
    try:
        return _read_state_file(paths.state_path)
    except _UnreadableState as primary_error:
        backup = paths.backup_state_path
        if backup.exists():
            raise _UnreadableState(
                f"{primary_error}; refusing to load backup {backup} automatically because it "
                "may predate durable budget reservations or completed work; inspect the journal "
                "and recover the state manually"
            ) from primary_error
        raise


def state_digest(state: RunState) -> str:
    return digest_json(state.model_dump(by_alias=True, mode="json"))
