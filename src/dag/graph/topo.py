"""Stable Kahn topological sort."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


class CycleError(ValueError):
    pass


def topological_sort(
    nodes: Sequence[str], edges: Mapping[str, Sequence[str]], *, order: Sequence[str] | None = None
) -> list[str]:
    """Topologically sort, breaking ties by the supplied locked order.

    ``edges[node]`` lists prerequisites of ``node``.
    """
    rank = {node: index for index, node in enumerate(order if order is not None else nodes)}
    unknown = [node for node in nodes if node not in rank]
    if unknown:
        raise ValueError(f"nodes missing from order: {unknown}")
    indegree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {node: [] for node in nodes}
    for node in nodes:
        deps = list(edges.get(node, []))
        indegree[node] = len(deps)
        for dep in deps:
            if dep not in dependents:
                raise ValueError(f"{node} references unknown node {dep}")
            dependents[dep].append(node)
    ready = sorted((node for node, degree in indegree.items() if degree == 0), key=rank.__getitem__)
    result: list[str] = []
    while ready:
        node = ready.pop(0)
        result.append(node)
        newly_ready: list[str] = []
        for child in dependents[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                newly_ready.append(child)
        if newly_ready:
            ready.extend(newly_ready)
            ready.sort(key=rank.__getitem__)
    if len(result) != len(nodes):
        remaining = [node for node in nodes if node not in set(result)]
        raise CycleError(f"cycle among: {', '.join(remaining)}")
    return result


def ready_nodes(
    nodes: Sequence[str],
    edges: Mapping[str, Sequence[str]],
    completed: set[str],
    order: Sequence[str] | None = None,
) -> list[str]:
    rank = {node: index for index, node in enumerate(order if order is not None else nodes)}
    ready = [
        node
        for node in nodes
        if node not in completed and all(dep in completed for dep in edges.get(node, []))
    ]
    return sorted(ready, key=rank.__getitem__)
