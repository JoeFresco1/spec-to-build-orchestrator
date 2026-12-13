"""Deterministic graph validation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from dag.models.base import ID_RE
from dag.models.plan import SpecTaskPlan
from dag.models.review import ReviewIssue


class GraphValidationError(ValueError):
    pass


def find_duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return sorted(duplicates)


def find_cycle(nodes: Sequence[str], edges: Mapping[str, Sequence[str]]) -> list[str] | None:
    """Return one cycle as a node list, or None."""
    visiting: list[str] = []
    visiting_set: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> list[str] | None:
        if node in done:
            return None
        if node in visiting_set:
            index = visiting.index(node)
            return [*visiting[index:], node]
        visiting.append(node)
        visiting_set.add(node)
        for dep in edges.get(node, []):
            cycle = visit(dep)
            if cycle is not None:
                return cycle
        visiting.pop()
        visiting_set.remove(node)
        done.add(node)
        return None

    for node in nodes:
        cycle = visit(node)
        if cycle is not None:
            return cycle
    return None


def validate_structure(nodes: Sequence[str], edges: Mapping[str, Sequence[str]]) -> list[str]:
    errors: list[str] = []
    duplicates = find_duplicates(nodes)
    if duplicates:
        errors.append(f"duplicate IDs: {', '.join(duplicates)}")
    known = set(nodes)
    for node, deps in edges.items():
        for dep in deps:
            if dep == node:
                errors.append(f"{node} depends on itself")
            elif dep not in known:
                errors.append(f"{node} references unknown dependency {dep}")
    cycle = find_cycle(nodes, edges)
    if cycle is not None:
        errors.append("cycle detected: " + " -> ".join(cycle))
    return errors


def validate_spec_graph_ids(ids: Sequence[str]) -> list[str]:
    errors: list[str] = []
    for spec_id in ids:
        if not ID_RE.match(spec_id):
            errors.append(f"invalid spec ID: {spec_id!r}")
    return errors


def validate_task_plan(plan: SpecTaskPlan, reviewer_issues: Sequence[ReviewIssue] = ()) -> list[str]:
    errors: list[str] = []
    ids = [task.id for task in plan.tasks]
    edges = {task.id: list(task.depends_on) for task in plan.tasks}
    errors.extend(validate_structure(ids, edges))
    if not plan.tasks:
        errors.append("task plan must contain at least one task")
    for task in plan.tasks:
        if not ID_RE.match(task.id):
            errors.append(f"invalid task ID: {task.id!r}")
        if not task.acceptance_criteria:
            errors.append(f"task {task.id} has no acceptance criteria")
        if task.type == "build" and not task.local_check_cmd:
            errors.append(f"build task {task.id} has no local check")
        if task.type == "verify" and not task.local_check_cmd:
            errors.append(f"verify task {task.id} has no check or evidence command")
    for issue in reviewer_issues:
        if issue.severity == "high":
            errors.append(f"unresolved high review issue on {issue.target_id}: {issue.summary}")
    return errors


def assert_valid(plan: SpecTaskPlan, reviewer_issues: Sequence[ReviewIssue] = ()) -> None:
    errors = validate_task_plan(plan, reviewer_issues)
    if errors:
        raise GraphValidationError("\n".join(errors))
