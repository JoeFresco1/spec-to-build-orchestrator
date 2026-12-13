"""Deterministic provider handlers for integration tests."""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dag.providers.base import ProviderRequest

CHECK = [sys.executable, "-c", "pass"]


def task(
    task_id: str,
    *,
    kind: str = "build",
    depends_on: list[str] | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    return {
        "id": task_id,
        "type": kind,
        "title": title or f"Task {task_id}",
        "description": f"Implement {task_id}.",
        "dependsOn": depends_on or [],
        "localCheckCmd": CHECK,
        "acceptanceCriteria": [f"{task_id} has an observable outcome"],
    }


def default_tasks() -> list[dict[str, Any]]:
    return [
        task("T001", title="Build the feature"),
        task("T002", kind="verify", depends_on=["T001"], title="Verify the feature"),
    ]


def review(role: str, *, approved: bool = True) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "reviewerRole": role,
        "approved": approved,
        "issues": [],
        "summary": "reviewed",
    }


def make_happy_handler(
    *,
    spec_graph: dict[str, list[str]] | None = None,
    task_plans: dict[str, list[list[dict[str, Any]]]] | None = None,
    default_plan: list[dict[str, Any]] | None = None,
    diff_approved: bool = True,
    write_files: bool = True,
) -> Callable[[ProviderRequest], dict[str, Any]]:
    graph = spec_graph or {}
    plans = task_plans or {}
    plan_cursor: dict[str, int] = defaultdict(int)
    fallback = default_plan or default_tasks()

    def handler(request: ProviderRequest) -> dict[str, Any]:
        role = request.role
        if role == "spec-planner":
            return {
                "schemaVersion": 1,
                "specs": [
                    {"id": spec_id, "specDir": f"specs/{spec_id}", "dependsOn": deps}
                    for spec_id, deps in graph.items()
                ],
                "conventionsMarkdown": "# Shared conventions\n\n- Keep modules typed.\n",
            }
        if role in {"spec-reviewer", "task-reviewer"}:
            return review(str(request.inputs.get("reviewerRole", "spec-order")))
        if role == "task-planner":
            spec_id = request.spec_id or ""
            queue = plans.get(spec_id)
            if queue:
                index = min(plan_cursor[spec_id], len(queue) - 1)
                plan_cursor[spec_id] += 1
                return {"schemaVersion": 1, "tasks": queue[index]}
            return {"schemaVersion": 1, "tasks": fallback}
        if role == "coder":
            workdir = Path(str(request.inputs["workdir"]))
            task_id = request.task_id or "task"
            spec_id = request.spec_id or "spec"
            if write_files:
                target = workdir / "src" / f"{spec_id}_{task_id}.py"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"VALUE = {task_id!r}\n", encoding="utf-8")
            return {
                "schemaVersion": 1,
                "summary": f"{spec_id}/{task_id} implemented",
                "changedFiles": [f"src/{spec_id}_{task_id}.py"] if write_files else [],
                "testsRun": [{"argv": CHECK, "exitCode": 0}],
                "blockedReason": None,
            }
        if role == "tier1-fixer":
            workdir = Path(str(request.inputs["workdir"]))
            target = workdir / "src" / "tier1_fix.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write("# tactical fix\n")
            return {
                "schemaVersion": 1,
                "summary": "applied a tactical fix",
                "rootCause": "root cause addressed",
                "changedFiles": ["src/tier1_fix.py"],
            }
        if role == "postmortem":
            return {
                "schemaVersion": 1,
                "rootCause": "The plan repeated an invalid assumption.",
                "constraints": ["Do not repeat the failed sequencing."],
                "markdown": "# Post-mortem\n\nThe plan repeated an invalid assumption.\n",
            }
        if role == "diff-reviewer":
            return {
                "schemaVersion": 1,
                "approved": diff_approved,
                "summary": "diff reviewed",
                "issues": []
                if diff_approved
                else [
                    {
                        "severity": "high",
                        "targetId": "tests/test_feature.py",
                        "summary": "Assertion removed",
                        "suggestedFix": "Restore the assertion",
                    }
                ],
                "antiCheating": {
                    "weakenedTests": not diff_approved,
                    "skippedTests": False,
                    "typeOrLintBypass": False,
                    "mockedCodeUnderTest": False,
                },
            }
        if role == "final-fixer":
            workdir = Path(str(request.inputs["workdir"]))
            target = workdir / "fixed.txt"
            target.write_text("fixed\n", encoding="utf-8")
            return {
                "schemaVersion": 1,
                "summary": "fixed the final E2E failure",
                "rootCause": "missing generated file",
                "changedFiles": ["fixed.txt"],
            }
        raise AssertionError(f"unscripted role: {role}")

    return handler
