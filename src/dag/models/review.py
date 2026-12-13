"""Review report models and anti-cheating validation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self

from pydantic import Field, StrictBool, model_validator

from dag.models.base import CamelModel, utcnow

ReviewSeverity = Literal["high", "medium", "low"]
ReviewRole = Literal["spec-order", "spec-coverage", "task-ordering-testability", "diff"]


class ReviewIssue(CamelModel):
    severity: ReviewSeverity
    target_id: str
    summary: str
    suggested_fix: str


class AntiCheating(CamelModel):
    weakened_tests: StrictBool
    skipped_tests: StrictBool
    type_or_lint_bypass: StrictBool
    mocked_code_under_test: StrictBool

    def any_flag(self) -> bool:
        return any(
            (
                self.weakened_tests,
                self.skipped_tests,
                self.type_or_lint_bypass,
                self.mocked_code_under_test,
            )
        )


class ReviewReport(CamelModel):
    schema_version: Literal[1] = 1
    review_id: str
    review_type: Literal["plan", "diff"]
    reviewer_role: ReviewRole
    subject_id: str
    plan_revision: int | None = None
    approved: bool
    issues: list[ReviewIssue] = Field(default_factory=list)
    summary: str | None = None
    input_digest: str
    diff_digest: str | None = None
    anti_cheating: AntiCheating | None = None
    created_at: datetime = Field(default_factory=utcnow)
    evidence_path: str = ""

    @model_validator(mode="after")
    def _conditional_fields(self) -> Self:
        if self.review_type == "plan":
            if self.plan_revision is None:
                raise ValueError("plan review requires planRevision")
            if self.reviewer_role == "diff":
                raise ValueError("plan review cannot use the diff role")
        if self.review_type == "diff":
            if self.reviewer_role != "diff":
                raise ValueError("diff review must use the diff role")
            if self.diff_digest is None or self.anti_cheating is None:
                raise ValueError("diff review requires diffDigest and antiCheating")
        if self.approved and any(issue.severity == "high" for issue in self.issues):
            raise ValueError("approved review may not contain high-severity issues")
        if self.approved and self.review_type == "diff":
            assert self.anti_cheating is not None
            if self.anti_cheating.any_flag():
                raise ValueError("approved diff review requires all anti-cheating flags false")
        return self


DiffReview = ReviewReport
