"""Upfront spec DAG planning, review, one revision, correction, and lock."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import InputError, PlanningError, ProviderError
from dag.git.repo import GitRepo
from dag.models.base import ID_RE, digest_json, digest_text, utcnow
from dag.models.plan import SpecGraph, SpecGraphNode
from dag.models.review import ReviewReport
from dag.models.run_state import RunState, SpecNode
from dag.providers.base import (
    Provider,
    ProviderRequest,
    ReviewResponse,
    SpecPlanResponse,
    validate_response,
)
from dag.review.plan_review import (
    make_plan_review,
    save_review,
    validate_review_role,
)
from dag.state.journal import Journal
from dag.state.store import save_state, write_json_atomic, write_text_atomic

CONVENTIONS_LIMIT = 12000


@dataclass(frozen=True)
class SelectedSpec:
    id: str
    spec_dir: str
    path: Path
    markdown: str
    digest: str


@dataclass
class SpecPlanOutcome:
    graph: SpecGraph
    conventions: str
    reviews: list[ReviewReport]
    digest: str


def select_specs(repo_root: str | Path, spec_paths: list[str | Path]) -> list[SelectedSpec]:
    root = Path(repo_root).resolve()
    if not spec_paths:
        raise InputError("at least one --spec feature directory is required")
    selected: list[SelectedSpec] = []
    seen: set[str] = set()
    for supplied in spec_paths:
        path = Path(supplied)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        if not path.is_dir():
            raise InputError(f"spec directory not found: {supplied}")
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError as exc:
            raise InputError(f"spec directory is outside the repository: {supplied}") from exc
        spec_id = path.name
        if not ID_RE.match(spec_id):
            raise InputError(f"spec directory name is not a safe ID: {spec_id!r}")
        if spec_id in seen:
            raise InputError(f"duplicate spec ID: {spec_id}")
        seen.add(spec_id)
        spec_file = path / "spec.md"
        try:
            markdown = spec_file.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise InputError(f"spec.md not found in {relative}") from exc
        except OSError as exc:
            raise InputError(f"cannot read spec.md in {relative}: {exc}") from exc
        if not markdown.strip():
            raise InputError(f"spec.md is empty in {relative}")
        selected.append(
            SelectedSpec(
                id=spec_id,
                spec_dir=relative,
                path=path,
                markdown=markdown,
                digest=digest_text(markdown),
            )
        )
    return selected


def _selected_payload(selected: list[SelectedSpec]) -> list[dict[str, Any]]:
    return [
        {
            "id": spec.id,
            "specDir": spec.spec_dir,
            "markdown": spec.markdown,
            "digest": spec.digest,
        }
        for spec in selected
    ]


def _planner_prompt(selected: list[SelectedSpec], revision_context: str = "") -> str:
    ids = ", ".join(spec.id for spec in selected)
    prompt = (
        "You are the Spec Planner. Produce a coarse spec dependency DAG for every selected "
        f"Spec Kit feature exactly once ({ids}) and a shared-conventions.md of approximately "
        "one page. Foundations must come first. Return JSON matching SpecPlanResponse: "
        '{"schemaVersion":1,"specs":[{"id":"...","specDir":"...","dependsOn":[...]}],'
        '"conventionsMarkdown":"# ..."}. Do not invent specs. Do not self-depend. '
        "Dependencies must form an acyclic graph."
    )
    if revision_context:
        prompt += "\n\nRevision input:\n" + revision_context
    return prompt


def _review_roles() -> list[str]:
    return ["spec-order", "spec-coverage"]


def _review_prompt(role: str) -> str:
    focus = {
        "spec-order": "dependency ordering, foundations first, and cycle risks",
        "spec-coverage": "hard cross-spec contradictions, missing specs, and conflicting ownership",
    }[role]
    return (
        f"You are the independent spec reviewer focused on {focus}. Assess the proposed spec DAG "
        "and conventions. Return JSON: {schemaVersion:1, reviewerRole:'"
        f"{role}"
        "', approved: bool, issues:[{severity,targetId,summary,suggestedFix}], summary}."
        " Do not review single-spec nitpicks; only ordering and hard cross-spec conflicts."
    )


def _to_graph(response: SpecPlanResponse, selected: list[SelectedSpec]) -> SpecGraph:
    selected_by_id = {spec.id: spec for spec in selected}
    errors: list[str] = []
    ids = [item.id for item in response.specs]
    if sorted(ids) != sorted(selected_by_id):
        errors.append(
            f"planner IDs must exactly match selection: expected {sorted(selected_by_id)}, "
            f"got {sorted(ids)}"
        )
    for item in response.specs:
        expected = selected_by_id.get(item.id)
        if expected is None:
            continue
        if item.spec_dir != expected.spec_dir:
            errors.append(
                f"specDir for {item.id} must be {expected.spec_dir!r}, got {item.spec_dir!r}"
            )
        if item.id in item.depends_on:
            errors.append(f"spec {item.id} depends on itself")
        missing = [dep for dep in item.depends_on if dep not in selected_by_id]
        if missing:
            errors.append(f"spec {item.id} references unknown dependencies: {missing}")
    if errors:
        raise _ValidationFailure(errors)
    try:
        graph = SpecGraph(
            specs=[
                SpecGraphNode(
                    id=item.id,
                    spec_dir=item.spec_dir,
                    spec_digest=selected_by_id[item.id].digest,
                    depends_on=list(item.depends_on),
                )
                for item in response.specs
            ]
        )
    except ValueError as exc:
        raise _ValidationFailure([str(exc)]) from exc
    from dag.graph.validate import find_cycle

    cycle = find_cycle(
        [node.id for node in graph.specs],
        {node.id: list(node.depends_on) for node in graph.specs},
    )
    if cycle is not None:
        raise _ValidationFailure(["cycle detected: " + " -> ".join(cycle)])
    return graph


class _ValidationFailure(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


def _invoke_planner(
    provider: Provider,
    *,
    run_id: str,
    selected: list[SelectedSpec],
    repo: GitRepo,
    revision_context: str,
    previous: SpecPlanResponse | None = None,
) -> SpecPlanResponse:
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="spec-planner",
        run_id=run_id,
        prompt=_planner_prompt(selected, revision_context),
        inputs={
            **({"previousPlan": previous.model_dump(by_alias=True, mode="json")} if previous else {}),
            "specs": _selected_payload(selected),
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise ProviderError("spec planner modified the repository", outcome="invalid-output")
    validated = validate_response("spec-planner", result.payload)
    assert isinstance(validated, SpecPlanResponse)
    return validated


def _review_spec_plan(
    provider: Provider,
    *,
    run_id: str,
    selected: list[SelectedSpec],
    response: SpecPlanResponse,
    role: str,
    repo: GitRepo,
) -> ReviewReport:
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="spec-reviewer",
        run_id=run_id,
        prompt=_review_prompt(role),
        inputs={
            "specs": _selected_payload(selected),
            "proposedSpecs": [
                item.model_dump(by_alias=True, mode="json") for item in response.specs
            ],
            "conventions": response.conventions_markdown,
            "reviewerRole": role,
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise ProviderError("spec reviewer modified the repository", outcome="invalid-output")
    validated = validate_response("spec-reviewer", result.payload)
    assert isinstance(validated, ReviewResponse)
    validate_review_role(validated, role)
    issues = list(validated.issues)
    approved = bool(validated.approved)
    summary = validated.summary
    return make_plan_review(
        reviewer_role=role,
        subject_id="spec-dag",
        plan_revision=1,
        approved=approved,
        issues=issues,
        summary=summary,
        input_digest=digest_json(request.inputs),
    )


def plan_spec_graph(
    *,
    repo: GitRepo,
    paths: RunPaths,
    selected: list[SelectedSpec],
    provider: Provider,
    config: Config,
    run_id: str,
) -> SpecPlanOutcome:
    initial = _invoke_planner(
        provider, run_id=run_id, selected=selected, repo=repo, revision_context=""
    )
    if len(initial.conventions_markdown) > CONVENTIONS_LIMIT:
        raise PlanningError("shared conventions exceed the one-page limit")

    reviews: list[ReviewReport] = []
    for role in _review_roles():
        review = _review_spec_plan(
            provider, run_id=run_id, selected=selected, response=initial, role=role, repo=repo
        )
        review = save_review(paths, review)
        reviews.append(review)

    reports_text = "\n\n".join(
        f"Reviewer {review.reviewer_role} approved={review.approved}\n"
        + "\n".join(
            f"- [{issue.severity}] {issue.target_id}: {issue.summary} -> {issue.suggested_fix}"
            for issue in review.issues
        )
        for review in reviews
    )
    revised = _invoke_planner(
        provider,
        run_id=run_id,
        selected=selected,
        repo=repo,
        previous=initial,
        revision_context=(
            "Address both reviewer reports with a complete replacement DAG and conventions. "
            "Do not change the selected spec set.\n" + reports_text
        ),
    )
    try:
        graph = _to_graph(revised, selected)
    except _ValidationFailure as failure:
        corrected = _invoke_planner(
            provider,
            run_id=run_id,
            selected=selected,
            repo=repo,
            previous=revised,
            revision_context=(
                "The revised DAG is still invalid. Perform the single allowed targeted correction "
                "and return a complete replacement graph.\nValidation errors:\n"
                + "\n".join(f"- {error}" for error in failure.errors)
            ),
        )
        try:
            graph = _to_graph(corrected, selected)
        except _ValidationFailure as second:
            raise PlanningError(
                "spec DAG is invalid after one targeted correction: " + "; ".join(second.errors)
            ) from second
        revised = corrected
    conventions = revised.conventions_markdown
    if not conventions.strip():
        raise PlanningError("shared conventions are empty")
    if len(conventions) > CONVENTIONS_LIMIT:
        raise PlanningError("shared conventions exceed the one-page limit")
    digest = digest_json(
        {
            "specs": [node.model_dump(by_alias=True, mode="json") for node in graph.specs],
            "conventions": conventions,
        }
    )
    return SpecPlanOutcome(graph=graph, conventions=conventions, reviews=reviews, digest=digest)


def persist_spec_plan(
    *,
    repo: GitRepo,
    paths: RunPaths,
    outcome: SpecPlanOutcome,
    selected: list[SelectedSpec],
    config: Config,
    run_id: str,
    base_branch: str,
    base_commit: str,
) -> RunState:
    paths.ensure()
    now = utcnow()
    specs = [
        SpecNode(
            id=node.id,
            spec_dir=node.spec_dir,
            spec_digest=node.spec_digest,
            depends_on=list(node.depends_on),
            status="pending",
            created_at=now,
            updated_at=now,
        )
        for node in outcome.graph.specs
    ]
    integration_branch = f"{config.run.integration_branch_prefix}/{run_id}"
    state = RunState(
        run_id=run_id,
        run_status="planned",
        base_commit_sha=base_commit,
        base_branch=base_branch,
        integration_branch=integration_branch,
        integration_head=base_commit,
        graph_digest=outcome.digest,
        config_digest=config.digest(),
        specs=specs,
        last_event_seq=0,
    )
    write_json_atomic(paths.spec_dag_path, outcome.graph.model_dump(by_alias=True, mode="json"))
    write_text_atomic(paths.conventions_path, outcome.conventions)
    write_json_atomic(
        paths.effective_config_path,
        {
            "configDigest": config.digest(),
            "config": config.effective_dict(),
        },
    )
    journal = Journal(paths.journal_path)
    if not paths.handoff_path.exists():
        write_text_atomic(paths.handoff_path, "# Handoff\n\n")
    journal.append(
        "run-created",
        {
            "baseCommitSha": base_commit,
            "baseBranch": base_branch,
            "integrationBranch": integration_branch,
            "runDir": paths.rel(paths.run_dir),
        },
        state_digest=digest_json(state.model_dump(by_alias=True, mode="json")),
    )
    for review in outcome.reviews:
        journal.append(
            "review-recorded",
            {"reviewId": review.review_id, "role": review.reviewer_role},
            spec_id=None,
        )
    state.last_event_seq = journal.last_seq
    save_state(paths, state)
    journal.append(
        "plan-locked",
        {"graphDigest": outcome.digest, "specs": [spec.id for spec in specs]},
        state_digest=digest_json(state.model_dump(by_alias=True, mode="json")),
    )
    state.last_event_seq = journal.last_seq
    save_state(paths, state)
    return state


__all__ = [
    "SelectedSpec",
    "SpecPlanOutcome",
    "persist_spec_plan",
    "plan_spec_graph",
    "select_specs",
]
