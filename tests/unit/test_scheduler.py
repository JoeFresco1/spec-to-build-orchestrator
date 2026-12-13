from __future__ import annotations

from dag.models.run_state import RunState, SpecNode
from dag.scheduler import next_ready_spec, propagate_pending_containment, ready_specs

SHA = "a" * 40


def state() -> RunState:
    return RunState(
        run_id="run-scheduler",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-scheduler",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(id="a", spec_dir="specs/a", spec_digest="e" * 64, depends_on=[]),
            SpecNode(id="b", spec_dir="specs/b", spec_digest="e" * 64, depends_on=["a"]),
            SpecNode(id="c", spec_dir="specs/c", spec_digest="e" * 64, depends_on=[]),
        ],
    )


def test_single_and_multi_spec_ready_order_is_locked_order() -> None:
    run = state()
    assert [spec.id for spec in ready_specs(run)] == ["a", "c"]
    assert next_ready_spec(run).id == "a"


def test_blocked_dependency_prevents_selection() -> None:
    run = state()
    run.spec("a").status = "failed"
    run.spec("a").parked_branch = "spec/a"
    run.spec("a").blocking_cause = "failed"
    assert [spec.id for spec in ready_specs(run)] == ["c"]
    changed = propagate_pending_containment(run)
    assert changed == ["b"]
    assert run.spec("b").status == "blocked"
    assert run.spec("b").blocked_by == ["a"]


def test_completed_dependency_allows_selection() -> None:
    run = state()
    run.spec("a").status = "done"
    run.spec("a").commit_sha = SHA
    run.spec("a").merge_commit_sha = SHA
    assert [spec.id for spec in ready_specs(run)] == ["b", "c"]


def test_reverse_ordered_resume_blocks_all_transitive_dependents() -> None:
    run = RunState(
        run_id="run-scheduler",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-scheduler",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(id="c", spec_dir="specs/c", spec_digest="e" * 64, depends_on=["b"]),
            SpecNode(id="b", spec_dir="specs/b", spec_digest="e" * 64, depends_on=["a"]),
            SpecNode(id="a", spec_dir="specs/a", spec_digest="e" * 64, depends_on=[]),
        ],
    )
    run.spec("a").status = "failed"
    run.spec("a").parked_branch = "spec/a"
    run.spec("a").blocking_cause = "failed"
    changed = propagate_pending_containment(run)
    assert changed == ["b", "c"]
    assert run.spec("b").status == "blocked"
    assert run.spec("c").status == "blocked"
    assert run.spec("c").blocked_by == ["b"]
