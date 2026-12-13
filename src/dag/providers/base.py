"""Provider protocol, request envelope, and role response validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import Field, StrictBool

from dag.errors import ProviderError
from dag.models.base import CamelModel, digest_json
from dag.models.review import AntiCheating, ReviewIssue

Role = Literal[
    "spec-planner",
    "spec-reviewer",
    "task-planner",
    "task-reviewer",
    "coder",
    "tier1-fixer",
    "postmortem",
    "diff-reviewer",
    "final-fixer",
]

MUTATING_ROLES: frozenset[str] = frozenset({"coder", "tier1-fixer", "final-fixer"})


class ProviderRequest(CamelModel):
    schema_version: Literal[1] = 1
    request_id: str
    role: Role
    run_id: str
    spec_id: str | None = None
    task_id: str | None = None
    attempt: int | None = None
    prompt: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(
        default_factory=lambda: {
            "noShell": True,
            "maxOutputBytes": 1048576,
        }
    )


@dataclass
class ProviderResult:
    payload: dict[str, Any]
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = 0
    timed_out: bool = False


class Provider(Protocol):
    def invoke(self, request: ProviderRequest) -> ProviderResult: ...


class SpecPlanItem(CamelModel):
    id: str
    spec_dir: str
    depends_on: list[str] = Field(default_factory=list)


class SpecPlanResponse(CamelModel):
    schema_version: Literal[1] = 1
    specs: list[SpecPlanItem] = Field(min_length=1, max_length=60)
    conventions_markdown: str = Field(min_length=1, max_length=12000)


class TaskPlanResponse(CamelModel):
    schema_version: Literal[1] = 1
    tasks: list[dict[str, Any]] = Field(min_length=1, max_length=60)


class ReviewResponse(CamelModel):
    schema_version: Literal[1] = 1
    reviewer_role: str
    approved: StrictBool
    issues: list[ReviewIssue] = Field(default_factory=list)
    summary: str | None = None


class WorkerResponse(CamelModel):
    schema_version: Literal[1] = 1
    summary: str = ""
    changed_files: list[str] = Field(default_factory=list)
    tests_run: list[dict[str, Any]] = Field(default_factory=list)
    blocked_reason: str | None = None


class FixerResponse(CamelModel):
    schema_version: Literal[1] = 1
    summary: str = ""
    root_cause: str = ""
    changed_files: list[str] = Field(default_factory=list)


class PostMortemResponse(CamelModel):
    schema_version: Literal[1] = 1
    root_cause: str = ""
    constraints: list[str] = Field(default_factory=list)
    markdown: str = Field(min_length=1, max_length=8000)


class DiffReviewResponse(CamelModel):
    schema_version: Literal[1] = 1
    approved: StrictBool
    summary: str | None = None
    issues: list[ReviewIssue] = Field(default_factory=list)
    anti_cheating: AntiCheating


_RESPONSE_MODELS: dict[str, type[CamelModel]] = {
    "spec-planner": SpecPlanResponse,
    "spec-reviewer": ReviewResponse,
    "task-planner": TaskPlanResponse,
    "task-reviewer": ReviewResponse,
    "coder": WorkerResponse,
    "tier1-fixer": FixerResponse,
    "postmortem": PostMortemResponse,
    "diff-reviewer": DiffReviewResponse,
    "final-fixer": FixerResponse,
}


def validate_response(role: str, payload: dict[str, Any]) -> CamelModel:
    model = _RESPONSE_MODELS.get(role)
    if model is None:
        raise ProviderError(f"unknown provider role: {role}")
    try:
        response = model.model_validate(payload)
        if (
            isinstance(response, (ReviewResponse, DiffReviewResponse))
            and response.approved
            and any(issue.severity == "high" for issue in response.issues)
        ):
            raise ValueError("approval contradicts high-severity findings")
        return response
    except ValueError as exc:
        raise ProviderError(f"invalid {role} response: {exc}") from exc


def response_digest(payload: dict[str, Any]) -> str:
    return digest_json(payload)


@dataclass
class Invocation:
    request: ProviderRequest
    payload: dict[str, Any] = field(default_factory=dict)
    response: CamelModel | None = None
