"""Just-in-time task planning, specialized review, revision, and correction."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import ProviderError
from dag.git.repo import GitRepo
from dag.graph.validate import validate_task_plan
from dag.models.base import digest_json
from dag.models.plan import SpecTaskPlan, TaskExecutionState, TaskNode
from dag.models.review import ReviewIssue, ReviewReport
from dag.models.run_state import SpecNode
from dag.providers.base import Provider, ProviderRequest, TaskPlanResponse, validate_response
from dag.review.plan_review import (
    make_plan_review,
    review_prompt,
    save_review,
    validate_review_role,
)
from dag.state.store import write_json_atomic


class TaskPlanInvalid(Exception):
    def __init__(self, errors: list[str], plan_payload: dict[str, Any] | None = None) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors
        self.plan_payload = plan_payload


@dataclass
class TaskPlanResult:
    plan: SpecTaskPlan
    reviews: list[ReviewReport]


def _repo_summary(repo: GitRepo) -> str:
    try:
        files = repo.run(["ls-files"]).stdout.splitlines()
    except Exception:
        files = []
    return "\n".join(files[:500])


def _read_spec(repo: GitRepo, spec: SpecNode) -> str:
    path = repo.root / spec.spec_dir / "spec.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProviderError(f"cannot read spec for planning: {path}: {exc}") from exc


_CHECK_CONTEXT = (
    "The runner stages current edits before each local check and commits successful changes "
    "before starting the next task. Earlier tasks are already in HEAD, so git status cannot "
    "prove their changes. Git hygiene belongs to the runner. Prefer simple behavior checks "
    "and named test commands. Do not invent source layout, syntax tree, test name or exact "
    "test count requirements. Avoid separate tasks that only repeat existing checks."
)

_FIELD_LIMITS = (
    "Enforced validation limits: 1-60 tasks; id matches ^[A-Za-z0-9][A-Za-z0-9._-]*$; "
    "title 1-200 characters; description 1-4000 characters; acceptanceCriteria 1-10 "
    "non-empty items; localCheckCmd is a non-empty argv of non-empty strings; IDs are "
    "unique; dependsOn only names known tasks without self-reference or cycles."
)


def _planner_prompt(spec: SpecNode, postmortem: str | None, revision_context: str) -> str:
    prompt = (
        "You are the JIT Task Planner. Read exactly one spec and the live repository context and "
        "produce a vertical task DAG. Return JSON: {schemaVersion:1, tasks:[{id,type,title,"
        "description,dependsOn,localCheckCmd,acceptanceCriteria}]}. Use the fewest independently testable "
        "vertical slices. For a small change use one build task including its tests. Split only "
        "for distinct outcomes or dependencies. Larger specs may warrant 10-30 slices. "
        "Every build or verify task requires an executable argv localCheckCmd using only its "
        "work and its declared predecessors. Reserve separate verify tasks for distinct "
        "cross-task behavior that local checks do not already prove. "
        + _CHECK_CONTEXT
        + " "
        + _FIELD_LIMITS
    )
    if postmortem:
        prompt += (
            "\n\nThe previous attempt was reset after failure. This post-mortem is a hard "
            "constraint; do not repeat the architecture or sequencing error:\n" + postmortem
        )
    if revision_context:
        prompt += "\n\nRevision input:\n" + revision_context
    return prompt


def _review_prompt(role: str, spec_id: str) -> str:
    if role == "spec-coverage":
        focus = (
            "coverage: every spec requirement is mapped to a task and acceptance criteria are "
            "observable. Flag missing requirements and coverage gaps as high"
        )
    else:
        focus = (
            "ordering and testability: for every task, its check must be executable using only "
            "that task and its dependsOn. Flag forward references and unverifiable acceptance as high"
        )
    return (
        review_prompt(role, f"task plan for {spec_id} ({focus})")
        + " "
        + _CHECK_CONTEXT
        + " "
        + _FIELD_LIMITS
    )


def _invoke_planner(
    provider: Provider,
    *,
    run_id: str,
    spec: SpecNode,
    repo: GitRepo,
    conventions: str,
    handoff: str,
    postmortem: str | None,
    revision_context: str,
    previous: TaskPlanResponse | None = None,
) -> TaskPlanResponse:
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="task-planner",
        run_id=run_id,
        spec_id=spec.id,
        prompt=_planner_prompt(spec, postmortem, revision_context),
        inputs={
            **({"previousPlan": previous.model_dump(by_alias=True, mode="json")} if previous else {}),
            "spec": {
                "id": spec.id,
                "specDir": spec.spec_dir,
                "markdown": _read_spec(repo, spec),
            },
            "conventions": conventions,
            "handoff": handoff,
            "postmortem": postmortem,
            "repoSummary": _repo_summary(repo),
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise ProviderError("task planner modified the repository", outcome="invalid-output")
    validated = validate_response("task-planner", result.payload)
    assert isinstance(validated, TaskPlanResponse)
    return validated


def _to_plan(
    response: TaskPlanResponse,
    *,
    spec_id: str,
    revision: int,
) -> SpecTaskPlan:
    tasks: list[TaskNode] = []
    errors: list[str] = []
    for index, raw in enumerate(response.tasks):
        try:
            tasks.append(TaskNode.model_validate(raw))
        except ValueError as exc:
            task_id = raw.get("id", f"index-{index}") if isinstance(raw, dict) else f"index-{index}"
            errors.append(f"task {task_id} is invalid: {exc}")
    if errors:
        raise TaskPlanInvalid(errors, response.model_dump(by_alias=True, mode="json"))
    digest = digest_json(
        {
            "specId": spec_id,
            "revision": revision,
            "tasks": [task.model_dump(by_alias=True, mode="json") for task in tasks],
        }
    )
    try:
        return SpecTaskPlan(
            spec_id=spec_id,
            revision=revision,
            plan_digest=digest,
            tasks=tasks,
            execution={task.id: TaskExecutionState() for task in tasks},
        )
    except ValueError as exc:
        raise TaskPlanInvalid([str(exc)], response.model_dump(by_alias=True, mode="json")) from exc


def _review_task_plan(
    provider: Provider,
    *,
    run_id: str,
    spec: SpecNode,
    repo: GitRepo,
    payload_tasks: list[dict[str, Any]],
    revision: int,
    conventions: str,
    role: str,
) -> ReviewReport:
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="task-reviewer",
        run_id=run_id,
        spec_id=spec.id,
        prompt=_review_prompt(role, spec.id),
        inputs={
            "spec": {
                "id": spec.id,
                "specDir": spec.spec_dir,
                "markdown": _read_spec(repo, spec),
            },
            "tasks": payload_tasks,
            "conventions": conventions,
            "reviewerRole": role,
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise ProviderError("task reviewer modified the repository", outcome="invalid-output")
    validated = validate_response("task-reviewer", result.payload)
    validate_review_role(validated, role)
    issues = list(validated.issues)  # type: ignore[attr-defined]
    approved = bool(validated.approved)  # type: ignore[attr-defined]
    summary = validated.summary  # type: ignore[attr-defined]
    return make_plan_review(
        reviewer_role=role,
        subject_id=spec.id,
        plan_revision=revision,
        approved=approved,
        issues=issues,
        summary=summary,
        input_digest=digest_json(request.inputs),
    )


def _review_roles() -> list[str]:
    return ["spec-coverage", "task-ordering-testability"]


def _reports_text(reviews: list[ReviewReport]) -> str:
    return "\n\n".join(
        f"Reviewer {review.reviewer_role} approved={review.approved}\n"
        + "\n".join(
            f"- [{issue.severity}] {issue.target_id}: {issue.summary} -> {issue.suggested_fix}"
            for issue in review.issues
        )
        for review in reviews
    )


def _validate_or_raise(plan: SpecTaskPlan, issues: list[ReviewIssue]) -> None:
    errors = validate_task_plan(plan, issues)
    if errors:
        raise TaskPlanInvalid(errors, plan.model_dump(by_alias=True, mode="json"))


def plan_task_graph(
    *,
    repo: GitRepo,
    paths: RunPaths,
    spec: SpecNode,
    provider: Provider,
    config: Config,
    run_id: str,
    conventions: str,
    handoff: str,
    postmortem: str | None = None,
    start_revision: int = 1,
) -> TaskPlanResult:
    base_revision = max(1, start_revision)
    response = _invoke_planner(
        provider,
        run_id=run_id,
        spec=spec,
        repo=repo,
        conventions=conventions,
        handoff=handoff,
        postmortem=postmortem,
        revision_context="",
    )
    reviews: list[ReviewReport] = []
    for role in _review_roles():
        review = _review_task_plan(
            provider,
            run_id=run_id,
            spec=spec,
            repo=repo,
            payload_tasks=response.tasks,
            revision=base_revision,
            conventions=conventions,
            role=role,
        )
        reviews.append(save_review(paths, review, spec_id=spec.id, task_review=True))

    revision_context = (
        "Revise the task DAG once. Address both reviewer reports with a complete replacement "
        "task list. Keep the same spec.\n" + _reports_text(reviews)
    )
    revised_response = _invoke_planner(
        provider,
        run_id=run_id,
        spec=spec,
        repo=repo,
        conventions=conventions,
        handoff=handoff,
        postmortem=postmortem,
        previous=response,
        revision_context=revision_context,
    )
    try:
        plan = _to_plan(revised_response, spec_id=spec.id, revision=base_revision + 1)
        _validate_or_raise(plan, [])
    except TaskPlanInvalid as failure:
        corrected_response = _invoke_planner(
            provider,
            run_id=run_id,
            spec=spec,
            repo=repo,
            conventions=conventions,
            handoff=handoff,
            postmortem=postmortem,
            previous=revised_response,
            revision_context=(
                "The revised task DAG is still invalid. Perform the single allowed targeted "
                "correction and return a complete replacement task list.\nValidation errors:\n"
                + "\n".join(f"- {error}" for error in failure.errors)
            ),
        )
        try:
            plan = _to_plan(corrected_response, spec_id=spec.id, revision=base_revision + 2)
            _validate_or_raise(plan, [])
        except TaskPlanInvalid as second:
            raise TaskPlanInvalid(
                second.errors,
                corrected_response.model_dump(by_alias=True, mode="json"),
            ) from second
        revised_response = corrected_response
    paths.spec_paths(spec.id).ensure()
    write_json_atomic(
        paths.spec_paths(spec.id).task_plan_path,
        plan.model_dump(by_alias=True, mode="json"),
    )
    return TaskPlanResult(plan=plan, reviews=reviews)


def load_task_plan(paths: RunPaths, spec_id: str) -> SpecTaskPlan:
    path = paths.spec_paths(spec_id).task_plan_path
    if not path.exists():
        raise ProviderError(f"task plan missing for {spec_id}")
    try:
        return SpecTaskPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ProviderError(f"task plan for {spec_id} is invalid: {exc}") from exc


def save_task_plan(paths: RunPaths, plan: SpecTaskPlan) -> None:
    paths.spec_paths(plan.spec_id).ensure()
    write_json_atomic(
        paths.spec_paths(plan.spec_id).task_plan_path,
        plan.model_dump(by_alias=True, mode="json"),
    )
