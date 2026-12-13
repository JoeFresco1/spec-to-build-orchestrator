"""Durable run state models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from dag.models.base import SHA_RE, CamelModel, utcnow

SpecStatus = Literal["pending", "running", "done", "blocked", "failed"]
RunStatus = Literal["planned", "running", "halted", "completed", "failed"]


class SpecNode(CamelModel):
    id: str
    spec_dir: str
    spec_digest: str
    depends_on: list[str] = Field(default_factory=list)
    status: SpecStatus = "pending"
    commit_sha: str | None = None
    merge_commit_sha: str | None = None
    parked_branch: str | None = None
    blocked_by: list[str] = Field(default_factory=list)
    blocking_cause: str | None = None
    tier1_fixes_used: int = Field(default=0, ge=0, le=2)
    tier2_rebuilds_used: int = Field(default=0, ge=0, le=1)
    task_plan_revision: int = Field(default=0, ge=0)
    last_passing_commit_sha: str | None = None
    post_mortem_path: str | None = None
    regression_tests: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _status_invariants(self) -> Self:
        if self.status == "done":
            if not self.commit_sha or not self.merge_commit_sha:
                raise ValueError("done spec requires commitSha and mergeCommitSha")
            if self.parked_branch is not None:
                raise ValueError("done spec must not have a parkedBranch")
        if self.status == "failed":
            if not self.parked_branch:
                raise ValueError("failed spec requires parkedBranch")
            if not self.blocking_cause:
                raise ValueError("failed spec requires blockingCause")
        if self.status == "blocked" and (not self.blocked_by or not self.blocking_cause):
            raise ValueError("blocked spec requires blockedBy and blockingCause")
        for sha in (self.commit_sha, self.merge_commit_sha, self.last_passing_commit_sha):
            if sha is not None and not SHA_RE.match(sha):
                raise ValueError(f"invalid commit sha: {sha}")
        return self


class RunState(CamelModel):
    schema_version: Literal[1] = 1
    run_id: str
    run_status: RunStatus = "planned"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    base_commit_sha: str
    base_branch: str
    integration_branch: str
    integration_head: str
    graph_digest: str
    config_digest: str
    specs: list[SpecNode]
    final_e2e_fix_used: int = Field(default=0, ge=0, le=1)
    final_fix_branch: str | None = None
    halt_reason: str | None = None
    unresolved_operation_id: str | None = None
    last_event_seq: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        if not self.run_id.startswith("run-"):
            raise ValueError("runId must start with 'run-'")
        ids = [spec.id for spec in self.specs]
        if len(ids) != len(set(ids)):
            raise ValueError("spec IDs must be unique")
        known = set(ids)
        for spec in self.specs:
            if spec.id in spec.depends_on:
                raise ValueError(f"spec {spec.id} depends on itself")
            missing = [dep for dep in spec.depends_on if dep not in known]
            if missing:
                raise ValueError(f"spec {spec.id} has unknown dependencies: {missing}")
        if _has_cycle({spec.id: list(spec.depends_on) for spec in self.specs}):
            raise ValueError("spec graph contains a cycle")
        if self.run_status == "halted" and not self.halt_reason:
            raise ValueError("halted run requires haltReason")
        return self

    def spec(self, spec_id: str) -> SpecNode:
        for spec in self.specs:
            if spec.id == spec_id:
                return spec
        raise KeyError(spec_id)

    def touch(self, at: datetime | None = None) -> None:
        self.updated_at = at or utcnow()


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> bool:
        if node in done:
            return False
        if node in visiting:
            return True
        visiting.add(node)
        for dep in graph.get(node, []):
            if visit(dep):
                return True
        visiting.remove(node)
        done.add(node)
        return False

    return any(visit(node) for node in graph)


def run_state_from_dict(payload: dict[str, Any]) -> RunState:
    return RunState.model_validate(payload)
