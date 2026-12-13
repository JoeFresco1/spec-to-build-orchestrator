from __future__ import annotations

import time
from pathlib import Path

from dag.artifacts import RunPaths
from dag.graph.topo import topological_sort
from dag.graph.validate import validate_task_plan
from dag.models.plan import SpecTaskPlan, TaskExecutionState, TaskNode
from dag.models.run_state import RunState, SpecNode
from dag.state.store import read_state, save_state

SHA = "a" * 40


def test_sixty_specs_and_two_thousand_tasks_control_plane_is_fast(tmp_path: Path) -> None:
    start = time.perf_counter()
    specs = [
        SpecNode(
            id=f"{index:03d}-spec",
            spec_dir=f"specs/{index:03d}-spec",
            spec_digest="e" * 64,
            depends_on=[] if index == 0 else [f"{index - 1:03d}-spec"],
        )
        for index in range(60)
    ]
    state = RunState(
        run_id="run-performance",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-performance",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=specs,
    )
    paths = RunPaths(tmp_path, "run-performance")
    save_state(paths, state)
    assert len(read_state(paths).specs) == 60
    total = 0
    for plan_index in range(60):
        tasks: list[TaskNode] = []
        for task_index in range(34):
            deps = [f"T{task_index - 1}" if task_index else "T0"]
            if task_index == 0:
                deps = []
            tasks.append(
                TaskNode(
                    id=f"T{task_index}",
                    type="build",
                    title=f"task {task_index}",
                    description="work",
                    depends_on=deps,
                    local_check_cmd=["python", "-c", "pass"],
                    acceptance_criteria=["observable"],
                )
            )
        plan = SpecTaskPlan(
            spec_id=f"{plan_index:03d}-spec",
            revision=1,
            plan_digest="0" * 64,
            tasks=tasks,
            execution={task.id: TaskExecutionState() for task in tasks},
        )
        assert not validate_task_plan(plan)
        order = topological_sort(
            [task.id for task in tasks], {task.id: list(task.depends_on) for task in tasks}
        )
        assert len(order) == 34
        total += len(tasks)
    elapsed = time.perf_counter() - start
    assert total == 2040
    assert elapsed < 2.0, f"control-plane operations took {elapsed:.3f}s"
