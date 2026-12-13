"""Append-only event journal with sequence and torn-tail handling."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from dag.artifacts import RunPaths
from dag.errors import StateError
from dag.models.base import CamelModel, utcnow

EventType = Literal[
    "run-created",
    "plan-locked",
    "state-transition",
    "review-recorded",
    "check-recorded",
    "attempt-recorded",
    "operation",
    "budget-reserved",
    "handoff-appended",
    "task-plan-discarded",
    "halted",
    "report-written",
    "lock-takeover",
]


class JournalEvent(CamelModel):
    seq: int = Field(ge=1)
    event_id: str
    at: datetime
    type: EventType
    op_id: str | None = None
    spec_id: str | None = None
    task_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    state_digest: str | None = None


class Journal:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._last_seq = 0
        self._loaded = False

    def _load_seq(self) -> None:
        if self._loaded:
            return
        events = self.read_events()
        self._last_seq = events[-1].seq if events else 0
        self._loaded = True

    def _repair_tail(self) -> bool:
        """Drop an incomplete final record or terminate a complete one missing its newline."""
        if not self.path.exists():
            return False
        raw = self.path.read_bytes()
        if not raw or raw.endswith(b"\n"):
            return False
        last_newline = raw.rfind(b"\n")
        tail = raw[last_newline + 1 :]
        try:
            payload = json.loads(tail.decode("utf-8"))
            JournalEvent.model_validate(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            with self.path.open("r+b") as handle:
                handle.truncate(last_newline + 1)
                handle.flush()
                os.fsync(handle.fileno())
            return True
        with self.path.open("ab") as handle:
            handle.write(b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        return True

    def read_events(self) -> list[JournalEvent]:
        if not self.path.exists():
            return []
        raw = self.path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            last_newline = raw.rfind(b"\n")
            if exc.start < last_newline + 1:
                raise StateError(f"journal is not valid UTF-8 at byte {exc.start}") from exc
            text = raw[: last_newline + 1].decode("utf-8")
        lines = text.splitlines(keepends=True)
        events: list[JournalEvent] = []
        expected = 1
        for index, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
                event = JournalEvent.model_validate(payload)
            except (json.JSONDecodeError, ValueError) as exc:
                is_last = index == len(lines) - 1
                torn = is_last and not line.endswith(("\n", "\r"))
                if torn:
                    break
                raise StateError(f"malformed journal line {index + 1}: {exc}") from exc
            if event.seq != expected:
                raise StateError(
                    f"journal sequence gap at line {index + 1}: expected {expected}, got {event.seq}"
                )
            expected += 1
            events.append(event)
        return events

    def append(
        self,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
        *,
        op_id: str | None = None,
        spec_id: str | None = None,
        task_id: str | None = None,
        state_digest: str | None = None,
    ) -> JournalEvent:
        if self._repair_tail():
            self._loaded = False
        self._load_seq()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        seq = self._last_seq + 1
        event = JournalEvent(
            seq=seq,
            event_id=str(uuid.uuid4()),
            at=utcnow(),
            type=event_type,
            op_id=op_id,
            spec_id=spec_id,
            task_id=task_id,
            payload=payload or {},
            state_digest=state_digest,
        )
        line = json.dumps(event.model_dump(by_alias=True, mode="json"), ensure_ascii=False)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._last_seq = seq
        return event

    @property
    def last_seq(self) -> int:
        self._load_seq()
        return self._last_seq


def read_journal(paths: RunPaths) -> list[JournalEvent]:
    return Journal(paths.journal_path).read_events()
