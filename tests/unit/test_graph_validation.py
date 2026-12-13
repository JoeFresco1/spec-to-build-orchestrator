from __future__ import annotations

import pytest

from dag.graph.topo import CycleError, ready_nodes, topological_sort
from dag.graph.validate import find_cycle, validate_structure, validate_task_plan
from dag.models.plan import SpecTaskPlan, TaskExecutionState, TaskNode
from dag.models.review import ReviewIssue


def node(task_id: str, deps: list[str] | None = None, kind: str = "build") -> TaskNode:
    return TaskNode(
        id=task_id,
        type=kind,  # type: ignore[arg-type]
        title=task_id,
        description="do work",
        depends_on=deps or [],
        local_check_cmd=["python", "-c", "pass"],
        acceptance_criteria=["observable"],
    )


def plan(tasks: list[TaskNode]) -> SpecTaskPlan:
    return SpecTaskPlan(
        spec_id="001",
        revision=1,
        plan_digest="0" * 64,
        tasks=tasks,
        execution={task.id: TaskExecutionState() for task in tasks},
    )


def test_duplicate_ids_rejected() -> None:
    errors = validate_structure(["T1", "T1"], {})
    assert any("duplicate" in error for error in errors)


def test_unknown_and_self_dependencies_rejected() -> None:
    errors = validate_structure(["T1", "T2"], {"T1": ["T9"], "T2": ["T2"]})
    assert any("unknown dependency" in error for error in errors)
    assert any("depends on itself" in error for error in errors)


def test_cycle_detection() -> None:
    cycle = find_cycle(["T1", "T2", "T3"], {"T1": ["T2"], "T2": ["T3"], "T3": ["T1"]})
    assert cycle is not None
    assert cycle[0] == cycle[-1]


def test_plan_rejects_high_reviewer_issue() -> None:
    issue = ReviewIssue(
        severity="high",
        target_id="T1",
        summary="forward reference",
        suggested_fix="reorder",
    )
    errors = validate_task_plan(plan([node("T1")]), [issue])
    assert any("unresolved high review issue" in error for error in errors)


def test_build_task_requires_local_check() -> None:
    with pytest.raises(ValueError, match="requires a localCheckCmd"):
        TaskNode(
            id="T1",
            type="build",
            title="build",
            description="build",
            depends_on=[],
            local_check_cmd=None,
            acceptance_criteria=["done"],
        )


def test_topological_sort_is_stable_and_handles_multiple_roots() -> None:
    order = topological_sort(
        ["T3", "T1", "T2", "T4"],
        {"T1": [], "T2": [], "T3": ["T1"], "T4": ["T1", "T2"]},
        order=["T1", "T2", "T3", "T4"],
    )
    assert order == ["T1", "T2", "T3", "T4"]
    assert ready_nodes(["T1", "T2", "T3"], {"T3": ["T1"]}, {"T1"}) == ["T2", "T3"]


def test_topological_sort_cycle() -> None:
    with pytest.raises(CycleError):
        topological_sort(["T1", "T2"], {"T1": ["T2"], "T2": ["T1"]})
