from __future__ import annotations

from dag.graph.containment import block_dependents, transitive_dependents
from dag.models.run_state import RunState, SpecNode

SHA = "a" * 40


def state() -> RunState:
    specs = [
        SpecNode(id="bad", spec_dir="specs/bad", spec_digest="d" * 64, depends_on=[]),
        SpecNode(id="dependent", spec_dir="specs/dep", spec_digest="d" * 64, depends_on=["bad"]),
        SpecNode(id="peer", spec_dir="specs/peer", spec_digest="d" * 64, depends_on=[]),
        SpecNode(
            id="transitive",
            spec_dir="specs/trans",
            spec_digest="d" * 64,
            depends_on=["dependent"],
        ),
    ]
    return RunState(
        run_id="run-test",
        run_status="running",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-test",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=specs,
    )


def test_transitive_dependents_are_found_but_peer_is_not() -> None:
    graph = {spec.id: list(spec.depends_on) for spec in state().specs}
    assert transitive_dependents(graph, "bad") == ["dependent", "transitive"]
    assert "peer" not in transitive_dependents(graph, "bad")


def test_block_dependents_blocks_only_transitive_dependents() -> None:
    run = state()
    changed = block_dependents(run, "bad", "bad failed")
    assert changed == ["dependent", "transitive"]
    assert run.spec("dependent").status == "blocked"
    assert run.spec("dependent").blocked_by == ["bad"]
    assert run.spec("transitive").status == "blocked"
    assert run.spec("peer").status == "pending"


def test_done_dependent_is_not_retroactively_blocked() -> None:
    run = state()
    dependent = run.spec("dependent")
    dependent.status = "done"
    dependent.commit_sha = SHA
    dependent.merge_commit_sha = SHA
    block_dependents(run, "bad", "bad failed")
    assert dependent.status == "done"
