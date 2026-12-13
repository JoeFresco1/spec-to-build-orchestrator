"""Attempt and operation evidence models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from dag.models.base import SHA_RE, CamelModel

AttemptKind = Literal["initial", "local-retry", "tier1-fix", "tier2-rebuild", "final-fix"]
AttemptOutcome = Literal[
    "passed",
    "failed",
    "timeout",
    "launch-error",
    "invalid-output",
    "unverified-no-change",
    "ambiguous",
    "commit-failed",
    "commit-unknown",
]
OperationState = Literal["intent", "applied", "failed", "reconciled"]
OperationType = Literal[
    "create-integration",
    "create-spec-branch",
    "checkout-spec",
    "reset-spec",
    "merge-spec",
    "append-handoff",
    "discard-task-plan",
    "budget-reserve",
    "final-fix-branch",
    "merge-final-fix",
    "write-report",
    "lock-takeover",
]


class AttemptRecord(CamelModel):
    schema_version: Literal[1] = 1
    attempt_id: str
    spec_id: str
    task_id: str | None = None
    kind: AttemptKind
    attempt_number: int = Field(ge=1, le=99)
    started_at: datetime
    ended_at: datetime | None = None
    start_head: str
    end_head: str | None = None
    diff_digest: str | None = None
    exit_code: int | None = None
    outcome: AttemptOutcome | None = None
    check_result_id: str | None = None
    evidence_dir: str
    summary: str = ""
    prior_attempt_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        if not SHA_RE.match(self.start_head):
            raise ValueError("invalid startHead")
        if self.end_head is not None and not SHA_RE.match(self.end_head):
            raise ValueError("invalid endHead")
        if self.task_id is not None and self.attempt_number > 3:
            raise ValueError("task attempts may not exceed 3")
        if (
            self.outcome == "passed"
            and self.task_id is not None
            and not all(
                (
                    self.ended_at is not None,
                    self.end_head is not None,
                    self.diff_digest is not None,
                    self.exit_code is not None,
                    self.check_result_id is not None,
                )
            )
        ):
            raise ValueError("passed task attempt requires terminal evidence")
        return self


class OperationRecord(CamelModel):
    schema_version: Literal[1] = 1
    op_id: str
    operation_type: OperationType
    state: OperationState
    at: datetime
    pre_head: str | None = None
    expected_integration_head: str | None = None
    post_head: str | None = None
    branch: str | None = None
    idempotency_key: str | None = None
    paths: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
