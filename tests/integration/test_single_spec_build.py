from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import HaltError
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state
from tests.fixtures.fake_provider import make_happy_handler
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


def test_single_spec_build_merges_and_reports(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    original_head = fixture.git.head()
    original_branch = fixture.git.current_branch()
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}),
        repo_root=fixture.root,
    )
    result = Runner(repo_root=fixture.root, config=config(fixture.root), provider=provider).build(
        ["specs/001-alpha"], run_id="run-single"
    )
    assert result.exit_code == 0
    state = read_state(result.paths)
    assert state.run_status == "completed"
    spec = state.spec("001-alpha")
    assert spec.status == "done"
    assert spec.commit_sha and spec.merge_commit_sha
    assert spec.tier1_fixes_used == 0
    assert spec.tier2_rebuilds_used == 0
    assert fixture.git.branch_exists("integration/run-single")
    assert fixture.git.branch_exists("spec/001-alpha")
    assert fixture.git.current_branch() == "integration/run-single"
    assert fixture.git.is_ancestor(spec.commit_sha, spec.merge_commit_sha)
    assert fixture.git.head() == state.integration_head
    handoff = result.paths.handoff_path.read_text(encoding="utf-8")
    assert f"<!-- spec: 001-alpha merge: {spec.merge_commit_sha} -->" in handoff
    bullets = [line for line in handoff.splitlines() if line.startswith("- ")]
    assert 4 <= len(bullets) <= 6
    assert handoff.count(f"<!-- spec: 001-alpha merge: {spec.merge_commit_sha} -->") == 1
    assert not result.paths.spec_paths("001-alpha").task_plan_path.exists()
    assert result.paths.report_json_path.exists()
    assert result.paths.report_md_path.exists()
    assert result.report is not None
    assert result.report.final_gate.status == "omitted"
    assert fixture.git.run(["rev-parse", original_branch]).stdout == original_head
    assert fixture.git.head() == state.integration_head


def test_existing_foreign_spec_branch_halts_without_modifying_it(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    base = fixture.git.head()
    fixture.git.create_branch("spec/001-alpha", base)
    (fixture.root / "foreign.txt").write_text("foreign\n", encoding="utf-8")
    fixture.git.stage_all()
    foreign_head = fixture.git.commit_all("foreign work")
    fixture.git.checkout("main")
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}),
        repo_root=fixture.root,
    )
    with pytest.raises(HaltError, match="not owned"):
        Runner(
            repo_root=fixture.root,
            config=config(fixture.root),
            provider=provider,
        ).build(["specs/001-alpha"], run_id="run-foreign")
    state = read_state(RunPaths(fixture.root, "run-foreign"))
    assert state.run_status == "halted"
    assert state.spec("001-alpha").status == "pending"
    assert fixture.git.branch_head("spec/001-alpha") == foreign_head
    assert not any(
        line.startswith("merge spec") for line in fixture.git.run(["log", "--format=%s"]).stdout.splitlines()
    )


def test_gate_failure_then_deterministic_rerun_succeeds(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    check = passing_check()
    gate_once = [
        sys.executable,
        "-c",
        (
            "from pathlib import Path;"
            "p=Path('.dag/runs/spec_gate_once');"
            "p.parent.mkdir(parents=True,exist_ok=True);"
            "n=int(p.read_text())+1 if p.exists() else 1;"
            "p.write_text(str(n));"
            "raise SystemExit(0 if n > 1 else 1)"
        ),
    ]
    config = build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": gate_once,
            "prior_spec_tests": check,
        },
        repo_root=fixture.root,
    )
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}),
        repo_root=fixture.root,
    )
    result = Runner(repo_root=fixture.root, config=config, provider=provider).build(
        ["specs/001-alpha"], run_id="run-gate-rerun"
    )
    state = read_state(result.paths)
    assert result.exit_code == 0
    assert state.spec("001-alpha").status == "done"
    checks = result.report.checks if result.report else []
    spec_gate = [check for check in checks if check.kind == "spec-tests"]
    assert {check.gate_run for check in spec_gate} == {1, 2}
    assert any(check.outcome == "failed" for check in spec_gate)
    assert any(check.outcome == "passed" for check in spec_gate)


def test_diff_rejection_never_merges_and_is_contained(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    check = passing_check()
    config = build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        repo_root=fixture.root,
    )
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}, diff_approved=False),
        repo_root=fixture.root,
    )
    result = Runner(repo_root=fixture.root, config=config, provider=provider).build(
        ["specs/001-alpha"], run_id="run-diff-reject"
    )
    state = read_state(result.paths)
    spec = state.spec("001-alpha")
    assert result.exit_code == 4
    assert spec.status == "failed"
    assert spec.merge_commit_sha is None
    assert spec.parked_branch == "spec/001-alpha"
    assert spec.tier1_fixes_used == 2
    assert spec.tier2_rebuilds_used == 1
    assert spec.commit_sha is not None
    assert not fixture.git.is_ancestor(spec.commit_sha, state.integration_head)
    reviews = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (result.paths.evidence_dir / "reviews").glob("*.json")
    ]
    rejected = [review for review in reviews if review["reviewType"] == "diff" and not review["approved"]]
    assert rejected
    assert any("Assertion removed" in issue["summary"] for review in rejected for issue in review["issues"])
