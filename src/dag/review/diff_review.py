"""Diff review with anti-cheating validation."""

from __future__ import annotations

import uuid

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import GitError, ProviderError
from dag.git.repo import GitRepo
from dag.models.base import digest_json, digest_text, utcnow
from dag.models.review import ReviewReport
from dag.models.run_state import RunState, SpecNode
from dag.providers.base import DiffReviewResponse, Provider, ProviderRequest, validate_response
from dag.review.plan_review import save_review
from dag.state.journal import Journal


def checked_spec(repo: GitRepo, spec: SpecNode) -> str:
    path = repo.root / spec.spec_dir / "spec.md"
    try:
        markdown = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise GitError(f"cannot read selected {path}: {exc}") from exc
    if digest_text(markdown) != spec.spec_digest:
        raise GitError(f"selected {path} changed since planning")
    return markdown


def check_selected_specs(repo: GitRepo, state: RunState) -> None:
    for spec in state.specs:
        checked_spec(repo, spec)


def run_diff_review(
    *,
    repo: GitRepo,
    paths: RunPaths,
    provider: Provider,
    config: Config,
    run_id: str,
    spec: SpecNode,
    conventions: str,
    integration_head: str,
    journal: Journal,
    merged_specs: list[SpecNode] | None = None,
) -> ReviewReport:
    markdown = (
        checked_spec(repo, spec)
        if merged_specs is None
        else "\n\n".join(f"## {item.id}\n{checked_spec(repo, item)}" for item in merged_specs)
    )
    diff = repo.diff_range(integration_head)
    changed_files = repo.changed_files(integration_head)
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="diff-reviewer",
        run_id=run_id,
        spec_id=spec.id,
        prompt=(
            "Review the full diff for spec coverage. Explicitly reject weakened or deleted "
            "assertions, skipped/xfailed tests used to hide failures, type or lint suppressions, "
            "and mocks of the code under test. Return DiffReviewResponse JSON with approved, "
            "summary, issues, and antiCheating flags."
        ),
        inputs={
            "spec": {"id": spec.id, "markdown": markdown},
            "conventions": conventions,
            "diff": diff,
            "changedFiles": changed_files,
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise GitError("diff reviewer modified the repository")
    validated = validate_response("diff-reviewer", result.payload)
    assert isinstance(validated, DiffReviewResponse)
    if validated.approved and validated.anti_cheating.any_flag():
        raise ProviderError(
            "diff reviewer approved while an anti-cheating flag is set", outcome="invalid-output"
        )
    report = ReviewReport(
        review_id=str(uuid.uuid4()),
        review_type="diff",
        reviewer_role="diff",
        subject_id=spec.id,
        approved=validated.approved,
        issues=list(validated.issues),
        summary=validated.summary,
        input_digest=digest_json(request.inputs),
        diff_digest=digest_text(diff),
        anti_cheating=validated.anti_cheating,
        created_at=utcnow(),
        evidence_path="pending",
    )
    report = save_review(paths, report)
    journal.append(
        "review-recorded",
        {
            "reviewId": report.review_id,
            "role": "diff",
            "approved": report.approved,
            "diffDigest": report.diff_digest,
        },
        spec_id=spec.id,
    )
    return report
