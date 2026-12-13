from __future__ import annotations

from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import PlanningError
from dag.providers.base import ProviderRequest
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state
from tests.fixtures.fake_provider import review
from tests.fixtures.repos import make_repo, passing_check, spec_markdown


def config(root: Path):
    check = passing_check()
    return build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        repo_root=root,
    )


def graph_handler(graph: dict[str, list[str]], *, invalid: bool = False):
    def handler(request: ProviderRequest) -> dict[str, object]:
        if request.role == "spec-planner":
            specs = [
                {
                    "id": spec_id,
                    "specDir": f"specs/{spec_id}",
                    "dependsOn": ["999"] if invalid else deps,
                }
                for spec_id, deps in graph.items()
            ]
            return {
                "schemaVersion": 1,
                "specs": specs,
                "conventionsMarkdown": "# Shared conventions\n\n- typed.\n",
            }
        if request.role == "spec-reviewer":
            return review(str(request.inputs["reviewerRole"]))
        raise AssertionError(request.role)

    return handler


def test_plan_only_locks_graph_and_creates_no_branches(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={
            "001-alpha": spec_markdown("Alpha"),
            "002-beta": spec_markdown("Beta"),
            "003-gamma": spec_markdown("Gamma"),
        },
    )
    provider = FakeProvider(handler=graph_handler({"001-alpha": [], "002-beta": ["001-alpha"], "003-gamma": []}))
    runner = Runner(repo_root=fixture.root, config=config(fixture.root), provider=provider)
    result = runner.build(
        ["specs/001-alpha", "specs/002-beta", "specs/003-gamma"],
        run_id="run-plan-only",
        plan_only=True,
    )
    assert result.exit_code == 0
    assert result.state.run_status == "planned"
    assert len(result.state.specs) == 3
    assert not fixture.git.branch_exists("integration/run-plan-only")
    assert not fixture.git.branch_exists("spec/001-alpha")
    state = read_state(result.paths)
    assert state.graph_digest == result.state.graph_digest
    assert result.paths.conventions_path.exists()
    reviews = list((result.paths.evidence_dir / "reviews").glob("*.json"))
    assert len(reviews) == 2
    import json

    roles = {json.loads(path.read_text(encoding="utf-8"))["reviewerRole"] for path in reviews}
    assert roles == {"spec-order", "spec-coverage"}
    assert [call.role for call in provider.calls] == [
        "spec-planner",
        "spec-reviewer",
        "spec-reviewer",
        "spec-planner",
    ]


def test_invalid_graph_stops_without_execution(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    provider = FakeProvider(handler=graph_handler({"001-alpha": []}, invalid=True))
    runner = Runner(repo_root=fixture.root, config=config(fixture.root), provider=provider)
    with pytest.raises(PlanningError, match="invalid after one targeted correction"):
        runner.build(["specs/001-alpha"], run_id="run-invalid-plan")
    assert not fixture.git.branch_exists("integration/run-invalid-plan")
    assert (RunPaths(fixture.root, "run-invalid-plan").planning_dir / "planning-error.md").exists()
    assert all(call.role in {"spec-planner", "spec-reviewer"} for call in provider.calls)
