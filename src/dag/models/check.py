"""Check execution models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from dag.models.base import CamelModel

CheckOutcome = Literal["passed", "failed", "missing", "unlaunchable", "timeout"]
CheckKind = Literal[
    "task-local",
    "spec-tests",
    "global-build",
    "typecheck",
    "prior-spec-tests",
    "e2e",
]


class CommandSpec(CamelModel):
    argv: list[str] = Field(min_length=1)
    cwd: str


class CheckResult(CamelModel):
    schema_version: Literal[1] = 1
    check_id: str
    kind: CheckKind
    spec_id: str | None = None
    task_id: str | None = None
    argv: list[str] = Field(min_length=1)
    cwd: str
    started_at: datetime
    ended_at: datetime
    exit_code: int | None = None
    outcome: CheckOutcome
    timed_out: bool = False
    duration_ms: int = Field(ge=0)
    stdout_path: str
    stderr_path: str
    gate_run: int | None = Field(default=None, ge=1, le=2)
