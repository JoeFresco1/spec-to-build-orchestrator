from __future__ import annotations

from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import InputError, PlanningError
from dag.planning.spec_plan import plan_spec_graph, select_specs
from dag.providers.base import ProviderRequest
from dag.providers.fake import FakeProvider
from tests.fixtures.fake_provider import review
from tests.fixtures.repos import make_repo, spec_markdown


def config(root: Path):
    return build_config(
        checks={
            "global_build": ["python", "-c", "pass"],
            "typecheck": ["python", "-c", "pass"],
            "spec_tests": ["python", "-c", "pass"],
            "prior_spec_tests": ["python", "-c", "pass"],
        },
        repo_root=root,
    )


def test_empty_selection_rejected(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="at least one"):
        select_specs(tmp_path, [])


def test_missing_spec_file_and_duplicates_rejected(tmp_path: Path) -> None:
    (tmp_path / "specs" / "001").mkdir(parents=True)
    with pytest.raises(InputError, match=r"spec\.md not found"):
        select_specs(tmp_path, ["specs/001"])
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    with pytest.raises(InputError, match="duplicate"):
        select_specs(fixture.root, ["specs/001", "specs/001"])


def test_valid_plan_records_two_independent_reviews(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    selected = select_specs(fixture.root, ["specs/001"])
    roles: list[str] = []

    def handler(request: ProviderRequest) -> dict[str, object]:
        if request.role == "spec-planner":
            return {
                "schemaVersion": 1,
                "specs": [{"id": "001", "specDir": "specs/001", "dependsOn": []}],
                "conventionsMarkdown": "# Shared conventions\n",
            }
        if request.role == "spec-reviewer":
            role = str(request.inputs["reviewerRole"])
            roles.append(role)
            return review(role)
        raise AssertionError(request.role)

    paths = RunPaths(fixture.root, "run-plan")
    outcome = plan_spec_graph(
        repo=fixture.git,
        paths=paths,
        selected=selected,
        provider=FakeProvider(handler=handler),
        config=config(fixture.root),
        run_id="run-plan",
    )
    assert [spec.id for spec in outcome.graph.specs] == ["001"]
    assert roles == ["spec-order", "spec-coverage"]
    assert len(outcome.reviews) == 2
    assert all(review.evidence_path.endswith(".json") for review in outcome.reviews)


def test_still_invalid_graph_stops_after_one_targeted_correction(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    selected = select_specs(fixture.root, ["specs/001"])
    planner_calls = 0

    def handler(request: ProviderRequest) -> dict[str, object]:
        nonlocal planner_calls
        if request.role == "spec-planner":
            planner_calls += 1
            return {
                "schemaVersion": 1,
                "specs": [{"id": "001", "specDir": "specs/001", "dependsOn": ["999"]}],
                "conventionsMarkdown": "# Shared conventions\n",
            }
        if request.role == "spec-reviewer":
            return review(str(request.inputs["reviewerRole"]))
        raise AssertionError(request.role)

    paths = RunPaths(fixture.root, "run-plan")
    with pytest.raises(PlanningError, match="invalid after one targeted correction"):
        plan_spec_graph(
            repo=fixture.git,
            paths=paths,
            selected=selected,
            provider=FakeProvider(handler=handler),
            config=config(fixture.root),
            run_id="run-plan",
        )
    assert planner_calls == 3


def test_reviewer_cannot_modify_repository(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    selected = select_specs(fixture.root, ["specs/001"])

    def handler(request: ProviderRequest) -> dict[str, object]:
        if request.role == "spec-planner":
            return {
                "schemaVersion": 1,
                "specs": [{"id": "001", "specDir": "specs/001", "dependsOn": []}],
                "conventionsMarkdown": "# Shared conventions\n",
            }
        if request.role == "spec-reviewer":
            (fixture.root / "mutated.txt").write_text("bad", encoding="utf-8")
            return review(str(request.inputs["reviewerRole"]))
        raise AssertionError(request.role)

    with pytest.raises(Exception, match="modified the repository"):
        plan_spec_graph(
            repo=fixture.git,
            paths=RunPaths(fixture.root, "run-plan"),
            selected=selected,
            provider=FakeProvider(handler=handler),
            config=config(fixture.root),
            run_id="run-plan",
        )
