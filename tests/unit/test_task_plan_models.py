from __future__ import annotations

import pytest

from dag.models.plan import SpecTaskPlan, TaskExecutionState, TaskNode


def task(task_id: str, deps: list[str] | None = None, kind: str = "build") -> TaskNode:
    return TaskNode(
        id=task_id,
        type=kind,  # type: ignore[arg-type]
        title=task_id,
        description="do work",
        depends_on=deps or [],
        local_check_cmd=["python", "-c", "pass"],
        acceptance_criteria=["observable"],
    )


def test_no_self_reference() -> None:
    with pytest.raises(ValueError, match="depends on itself"):
        task("T1", ["T1"])


def test_attempt_budget_is_bounded() -> None:
    with pytest.raises(ValueError):
        TaskExecutionState(attempts_used=4)


def test_plan_rejects_unknown_dependency_and_cycle() -> None:
    with pytest.raises(ValueError, match="unknown dependencies"):
        SpecTaskPlan(
            spec_id="001",
            revision=1,
            plan_digest="0" * 64,
            tasks=[task("T1", ["T9"])],
        )
    with pytest.raises(ValueError, match="cycle"):
        SpecTaskPlan(
            spec_id="001",
            revision=1,
            plan_digest="0" * 64,
            tasks=[task("T1", ["T2"]), task("T2", ["T1"])],
        )


def test_execution_map_is_initialized_for_every_task() -> None:
    plan = SpecTaskPlan(
        spec_id="001",
        revision=1,
        plan_digest="0" * 64,
        tasks=[task("T1")],
    )
    assert plan.execution["T1"].status == "pending"
    with pytest.raises(ValueError, match="unknown tasks"):
        SpecTaskPlan(
            spec_id="001",
            revision=1,
            plan_digest="0" * 64,
            tasks=[task("T1")],
            execution={"T9": TaskExecutionState()},
        )
