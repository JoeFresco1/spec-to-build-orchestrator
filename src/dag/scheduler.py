"""Deterministic ready-spec selection with locked-order stability."""

from __future__ import annotations

from dag.models.base import utcnow
from dag.models.run_state import RunState, SpecNode


def next_ready_spec(state: RunState) -> SpecNode | None:
    """Return the first pending spec whose dependencies are all done."""
    for spec in state.specs:
        if spec.status != "pending":
            continue
        if all(state.spec(dep).status == "done" for dep in spec.depends_on):
            return spec
    return None


def ready_specs(state: RunState) -> list[SpecNode]:
    return [
        spec
        for spec in state.specs
        if spec.status == "pending"
        and all(state.spec(dep).status == "done" for dep in spec.depends_on)
    ]


def propagate_pending_containment(state: RunState) -> list[str]:
    """Block pending specs whose dependency already failed or is blocked, to closure."""
    changed: list[str] = []
    progress = True
    while progress:
        progress = False
        for spec in state.specs:
            if spec.status != "pending":
                continue
            for dep_id in spec.depends_on:
                dep = state.spec(dep_id)
                if dep.status in {"failed", "blocked"}:
                    spec.status = "blocked"
                    spec.blocked_by = [dep_id]
                    spec.blocking_cause = dep.blocking_cause or f"dependency {dep_id} is {dep.status}"
                    spec.updated_at = utcnow()
                    changed.append(spec.id)
                    progress = True
                    break
    if changed:
        state.touch()
    return changed


def all_terminal(state: RunState) -> bool:
    return all(spec.status in {"done", "failed", "blocked"} for spec in state.specs)
