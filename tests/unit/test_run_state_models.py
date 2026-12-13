from __future__ import annotations

from dag.models.run_state import RunState, SpecNode

SHA = "a" * 40


def spec(spec_id: str = "001", status: str = "pending", **kwargs: object) -> SpecNode:
    return SpecNode(
        id=spec_id,
        spec_dir=f"specs/{spec_id}",
        spec_digest="d" * 64,
        status=status,  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


def state(specs: list[SpecNode]) -> RunState:
    return RunState(
        run_id="run-model-test",
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-model-test",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=specs,
    )


def test_run_state_serializes_camel_case_and_round_trips() -> None:
    run = state([spec("001"), spec("002", depends_on=["001"])])
    payload = run.model_dump(by_alias=True, mode="json")
    assert payload["runId"] == "run-model-test"
    assert payload["specs"][1]["dependsOn"] == ["001"]
    assert RunState.model_validate(payload).spec("002").depends_on == ["001"]


def test_done_requires_commit_and_merge() -> None:
    try:
        state([spec("001", status="done")])
    except ValueError as exc:
        assert "done spec requires" in str(exc)
    else:
        raise AssertionError("done spec without commits must fail")


def test_failed_requires_parked_branch_and_cause() -> None:
    try:
        state([spec("001", status="failed")])
    except ValueError as exc:
        assert "parkedBranch" in str(exc)
    else:
        raise AssertionError("failed spec without parked branch must fail")


def test_duplicate_and_unknown_dependencies_rejected() -> None:
    try:
        state([spec("001"), spec("001")])
    except ValueError as exc:
        assert "unique" in str(exc)
    else:
        raise AssertionError("duplicate IDs must fail")
    try:
        state([spec("001", depends_on=["999"])])
    except ValueError as exc:
        assert "unknown dependencies" in str(exc)
    else:
        raise AssertionError("unknown dependency must fail")


def test_budgets_are_bounded() -> None:
    try:
        spec("001", tier1_fixes_used=3)
    except ValueError:
        pass
    else:
        raise AssertionError("tier1 budget must be bounded")
