"""Independent plan review record construction and persistence."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.errors import ProviderError
from dag.models.base import digest_json, utcnow
from dag.models.review import ReviewIssue, ReviewReport
from dag.state.store import write_json_atomic


def validate_review_role(response: Any, expected_role: str) -> None:
    actual = getattr(response, "reviewer_role", None)
    if actual != expected_role:
        raise ProviderError(
            f"reviewer returned role {actual!r}; expected {expected_role!r}",
            outcome="invalid-output",
        )
    issues = getattr(response, "issues", None)
    if not isinstance(issues, list):
        raise ProviderError("reviewer response has no issues list", outcome="invalid-output")


def make_plan_review(
    *,
    reviewer_role: str,
    subject_id: str,
    plan_revision: int,
    approved: bool,
    issues: list[ReviewIssue],
    summary: str | None,
    input_digest: str,
) -> ReviewReport:
    return ReviewReport(
        review_id=str(uuid.uuid4()),
        review_type="plan",
        reviewer_role=reviewer_role,  # type: ignore[arg-type]
        subject_id=subject_id,
        plan_revision=plan_revision,
        approved=approved,
        issues=issues,
        summary=summary,
        input_digest=input_digest,
        created_at=utcnow(),
        evidence_path="pending",
    )


def save_review(
    paths: RunPaths,
    report: ReviewReport,
    *,
    spec_id: str | None = None,
    task_review: bool = False,
) -> ReviewReport:
    if task_review:
        if spec_id is None:
            raise ValueError("task review requires spec_id")
        target_dir = paths.spec_paths(spec_id).reviews_dir
        relative_dir = paths.rel(target_dir)
    else:
        target_dir = paths.evidence_dir / "reviews"
        relative_dir = paths.rel(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{report.review_id}.json"
    relative = f"{relative_dir}/{report.review_id}.json"
    updated = report.model_copy(update={"evidence_path": relative})
    write_json_atomic(path, updated.model_dump(by_alias=True, mode="json"))
    return updated


def review_prompt(role: str, subject: str) -> str:
    return (
        f"You are an independent {role} reviewer for the {subject}. Return strict JSON: "
        '{schemaVersion:1, reviewerRole:"'
        f"{role}"
        '", approved:boolean, issues:[{severity:"high"|"medium"|"low", targetId, summary, '
        "suggestedFix}], summary:string}. Report only actionable issues. "
        "Every issue must include all four keys severity, targetId, summary and suggestedFix. "
        "Give a concrete remedy in suggestedFix for each issue, including medium and low. "
        "Use an empty issues array when there are no findings."
    )


def review_input_digest(payload: dict[str, Any]) -> str:
    return digest_json(payload)


def reviews_dir(paths: RunPaths) -> Path:
    return paths.evidence_dir / "reviews"
