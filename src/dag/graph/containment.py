"""Transitive dependent blocking and cause propagation."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence

from dag.models.base import utcnow
from dag.models.run_state import RunState


def direct_dependents(graph: Mapping[str, Sequence[str]], source: str) -> list[str]:
    return sorted(node for node, deps in graph.items() if source in deps)


def transitive_dependents(graph: Mapping[str, Sequence[str]], source: str) -> list[str]:
    reverse: dict[str, list[str]] = {node: [] for node in graph}
    for node, deps in graph.items():
        for dep in deps:
            reverse.setdefault(dep, []).append(node)
    seen: set[str] = set()
    queue: deque[str] = deque(reverse.get(source, []))
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        queue.extend(reverse.get(node, []))
    seen.discard(source)
    return sorted(seen)


def block_dependents(state: RunState, source: str, cause: str) -> list[str]:
    """Mark transitive dependents of ``source`` blocked, preserving completed work."""
    graph = {spec.id: list(spec.depends_on) for spec in state.specs}
    blocked = transitive_dependents(graph, source)
    changed: list[str] = []
    for spec_id in blocked:
        spec = state.spec(spec_id)
        if spec.status == "done":
            continue
        if spec.status != "blocked":
            spec.status = "blocked"
            changed.append(spec_id)
        if source not in spec.blocked_by:
            spec.blocked_by.append(source)
        spec.blocking_cause = cause
        spec.updated_at = utcnow()
    state.touch()
    return changed
