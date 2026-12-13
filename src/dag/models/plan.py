"""Spec graph and just-in-time task plan models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self

from pydantic import Field, model_validator

from dag.models.base import ID_RE, CamelModel, utcnow

TaskType = Literal["build", "verify"]
TaskStatus = Literal["pending", "running", "passed", "failed"]


class SpecGraphNode(CamelModel):
    id: str
    spec_dir: str
    spec_digest: str
    depends_on: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _id_valid(self) -> Self:
        if not ID_RE.match(self.id):
            raise ValueError(f"invalid spec id: {self.id}")
        return self


class SpecGraph(CamelModel):
    schema_version: Literal[1] = 1
    specs: list[SpecGraphNode]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [node.id for node in self.specs]
        if len(ids) != len(set(ids)):
            raise ValueError("spec graph IDs must be unique")
        known = set(ids)
        for node in self.specs:
            if node.id in node.depends_on:
                raise ValueError(f"spec {node.id} depends on itself")
            missing = [dep for dep in node.depends_on if dep not in known]
            if missing:
                raise ValueError(f"spec {node.id} has unknown dependencies: {missing}")
        return self


class TaskNode(CamelModel):
    id: str
    type: TaskType
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    depends_on: list[str] = Field(default_factory=list)
    local_check_cmd: list[str] | None = None
    acceptance_criteria: list[str] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def _task_invariants(self) -> Self:
        if not ID_RE.match(self.id):
            raise ValueError(f"invalid task id: {self.id}")
        if self.id in self.depends_on:
            raise ValueError(f"task {self.id} depends on itself")
        if self.local_check_cmd is not None and (
            not self.local_check_cmd or not all(self.local_check_cmd)
        ):
            raise ValueError(f"task {self.id} has an empty localCheckCmd element")
        if self.type == "build" and not self.local_check_cmd:
            raise ValueError(f"build task {self.id} requires a localCheckCmd")
        return self


class TaskExecutionState(CamelModel):
    status: TaskStatus = "pending"
    attempts_used: int = Field(default=0, ge=0, le=3)
    last_passing_head: str | None = None
    current_attempt_id: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class SpecTaskPlan(CamelModel):
    schema_version: Literal[1] = 1
    spec_id: str
    revision: int = Field(ge=1)
    plan_digest: str
    created_at: datetime = Field(default_factory=utcnow)
    tasks: list[TaskNode] = Field(min_length=1, max_length=60)
    execution: dict[str, TaskExecutionState] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _plan_invariants(self) -> Self:
        ids = [task.id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("task IDs must be unique")
        known = set(ids)
        for task in self.tasks:
            missing = [dep for dep in task.depends_on if dep not in known]
            if missing:
                raise ValueError(f"task {task.id} has unknown dependencies: {missing}")
        if _has_cycle({task.id: list(task.depends_on) for task in self.tasks}):
            raise ValueError("task graph contains a cycle")
        unknown_exec = [key for key in self.execution if key not in known]
        if unknown_exec:
            raise ValueError(f"execution state for unknown tasks: {unknown_exec}")
        for task in self.tasks:
            self.execution.setdefault(task.id, TaskExecutionState())
        return self

    def task(self, task_id: str) -> TaskNode:
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise KeyError(task_id)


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
