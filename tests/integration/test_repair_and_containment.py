from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state
from tests.fixtures.fake_provider import default_tasks, make_happy_handler
from tests.fixtures.repos import make_repo, passing_check, spec_markdown


class Injected(Exception):
    pass


def failpoint(target: str):
    def hook(name: str) -> None:
        if name == target:
            raise Injected(name)

    return hook


def config(root: Path):
    check = passing_check()
    fail_bad = [
        sys.executable,
        "-c",
        "import sys; raise SystemExit(0 if sys.argv[1] != 'bad' else 1)",
        "{spec_id}",
    ]
    return build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": fail_bad,
            "prior_spec_tests": check,
        },
        repo_root=root,
        timeouts={"check_seconds": 30},
    )


def test_repair_ladder_parks_bad_blocks_dependent_and_completes_peer(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={
            "bad": spec_markdown("Bad", "This spec never passes its gate."),
            "dependent": spec_markdown("Dependent", "Depends on bad."),
            "good": spec_markdown("Good", "Independent peer."),
        },
    )
    plans = {
        "bad": [default_tasks(), default_tasks(), default_tasks(), default_tasks()],
        "good": [default_tasks(), default_tasks()],
        "dependent": [default_tasks()],
    }
    provider = FakeProvider(
        handler=make_happy_handler(
            spec_graph={"bad": [], "dependent": ["bad"], "good": []},
            task_plans=plans,
        ),
        repo_root=fixture.root,
    )
    result = Runner(
        repo_root=fixture.root,
        config=config(fixture.root),
        provider=provider,
    ).build(["specs/bad", "specs/dependent", "specs/good"], run_id="run-repair")
    state = read_state(result.paths)
    bad = state.spec("bad")
    dependent = state.spec("dependent")
    good = state.spec("good")
    assert result.exit_code == 4
    assert state.run_status == "failed"
    assert bad.status == "failed"
    assert bad.parked_branch == "spec/bad"
    assert bad.blocking_cause
    assert bad.tier1_fixes_used == 2
    assert bad.tier2_rebuilds_used == 1
    assert dependent.status == "blocked"
    assert dependent.blocked_by == ["bad"]
    assert dependent.blocking_cause
    assert good.status == "done"
    assert good.merge_commit_sha
    assert result.paths.spec_paths("bad").postmortem_path.exists()
    assert "spec/bad" in (result.report.parked_branches if result.report else [])
    calls = Counter(call.role for call in provider.calls)
    assert calls["tier1-fixer"] == 2
    assert calls["postmortem"] == 1
    assert calls["coder"] >= 4
    assert result.paths.spec_paths("bad").task_plan_path.exists()
    assert not result.paths.spec_paths("good").task_plan_path.exists()


def test_resume_after_tier2_reset_replans_cleanly(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={"bad": spec_markdown("Bad", "This spec never passes its gate.")},
    )
    plans = {"bad": [default_tasks(), default_tasks(), default_tasks(), default_tasks()]}
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"bad": []}, task_plans=plans),
        repo_root=fixture.root,
    )
    cfg = config(fixture.root)
    runner = Runner(
        repo_root=fixture.root,
        config=cfg,
        provider=provider,
        failpoint=failpoint("after-tier2-reset"),
    )
    with pytest.raises(Injected):
        runner.build(["specs/bad"], run_id="run-tier2-reset")
    run_paths = RunPaths(runner.repo_root, "run-tier2-reset")
    crashed = read_state(run_paths)
    bad = crashed.spec("bad")
    integration_head = fixture.git.branch_head(crashed.integration_branch)
    assert fixture.git.branch_head("spec/bad") == integration_head
    assert bad.last_passing_commit_sha == integration_head
    assert bad.tier2_rebuilds_used == 1
    assert not run_paths.spec_paths("bad").task_plan_path.exists()
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(
        "run-tier2-reset"
    )
    final = read_state(run_paths)
    assert final.spec("bad").status == "failed"
    assert final.spec("bad").tier2_rebuilds_used == 1
    assert final.spec("bad").tier1_fixes_used == 2
    assert resumed.exit_code == 4
    assert "lost its last passing commit" not in (final.halt_reason or "")


def test_still_invalid_task_plan_is_contained_without_tier2(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={
            "bad": spec_markdown("Bad", "The planner keeps returning an invalid graph."),
            "dependent": spec_markdown("Dependent", "Depends on bad."),
        },
    )
    invalid_tasks = [
        {
            "id": "T001",
            "type": "build",
            "title": "Broken",
            "description": "References a missing task.",
            "dependsOn": ["T999"],
            "localCheckCmd": [sys.executable, "-c", "pass"],
            "acceptanceCriteria": ["broken"],
        }
    ]
    provider = FakeProvider(
        handler=make_happy_handler(
            spec_graph={"bad": [], "dependent": ["bad"]},
            task_plans={"bad": [invalid_tasks, invalid_tasks, invalid_tasks]},
        ),
        repo_root=fixture.root,
    )
    result = Runner(
        repo_root=fixture.root,
        config=config(fixture.root),
        provider=provider,
    ).build(["specs/bad", "specs/dependent"], run_id="run-invalid-task")
    state = read_state(result.paths)
    bad = state.spec("bad")
    dependent = state.spec("dependent")
    assert result.exit_code == 4
    assert bad.status == "failed"
    assert bad.tier1_fixes_used == 0
    assert bad.tier2_rebuilds_used == 0
    assert dependent.status == "blocked"
    assert dependent.blocked_by == ["bad"]
    postmortem = result.paths.spec_paths("bad").postmortem_path.read_text(encoding="utf-8")
    assert "Invalid task plan" in postmortem
    calls = Counter(call.role for call in provider.calls)
    assert calls["task-planner"] == 3
    assert calls["tier1-fixer"] == 0
    assert calls["postmortem"] == 0
    assert calls["coder"] == 0


def test_ten_spec_run_uses_the_same_pipeline(tmp_path: Path) -> None:
    spec_ids = [f"{index:03d}-spec" for index in range(10)]
    fixture = make_repo(
        tmp_path / "repo",
        specs={spec_id: spec_markdown(spec_id, f"Implement {spec_id}.") for spec_id in spec_ids},
    )
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={spec_id: [] for spec_id in spec_ids}),
        repo_root=fixture.root,
    )
    result = Runner(
        repo_root=fixture.root,
        config=config(fixture.root),
        provider=provider,
    ).build([f"specs/{spec_id}" for spec_id in spec_ids], run_id="run-ten-specs")
    state = read_state(result.paths)
    assert result.exit_code == 0
    assert state.run_status == "completed"
    assert all(state.spec(spec_id).status == "done" for spec_id in spec_ids)
    assert len({state.spec(spec_id).merge_commit_sha for spec_id in spec_ids}) == 10
    assert result.report is not None
    assert len(result.report.specs) == 10
    assert result.paths.handoff_path.read_text(encoding="utf-8").count("<!-- spec:") == 10
