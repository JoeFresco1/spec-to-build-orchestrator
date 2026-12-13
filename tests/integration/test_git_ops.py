from __future__ import annotations

from pathlib import Path

import pytest

from dag.errors import GitError
from dag.git.branches import (
    create_or_reuse_integration,
    park_spec_branch,
    prepare_spec_branch,
    reset_spec_to_integration,
)
from dag.git.merge import merge_spec
from dag.git.repo import MergeConflict
from tests.fixtures.repos import make_repo, spec_markdown


def test_integration_and_spec_branch_creation(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    head = create_or_reuse_integration(
        repo,
        base_commit=base,
        integration_branch="integration/run-git",
        base_branch="main",
    )
    assert head == base
    spec_head = prepare_spec_branch(
        repo,
        spec_branch="spec/001",
        integration_branch="integration/run-git",
        integration_head=head,
        owned=False,
    )
    assert spec_head == base
    assert repo.current_branch() == "spec/001"
    assert park_spec_branch(repo, "spec/001") == "spec/001"


def test_unowned_existing_spec_branch_is_refused(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-git", base)
    repo.create_branch("spec/001", base)
    repo.checkout("integration/run-git")
    with pytest.raises(GitError, match="not owned by this run"):
        prepare_spec_branch(
            repo,
            spec_branch="spec/001",
            integration_branch="integration/run-git",
            integration_head=base,
            owned=False,
        )


def test_reset_refuses_wrong_integration_head(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-git", base)
    repo.create_branch("spec/001", base)
    target = fixture.root / "feature.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    repo.stage_all()
    repo.commit_all("spec work")
    spec_head = repo.head()
    with pytest.raises(GitError, match="integration head moved"):
        reset_spec_to_integration(
            repo,
            spec_branch="spec/001",
            integration_branch="integration/run-git",
            integration_head="b" * 40,
        )
    assert repo.current_branch() == "spec/001"
    assert repo.head() == spec_head


def test_existing_integration_with_foreign_commit_is_refused(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-git", base)
    (fixture.root / "foreign.txt").write_text("foreign\n", encoding="utf-8")
    repo.stage_all()
    repo.commit_all("foreign work")
    with pytest.raises(GitError, match="base commit"):
        create_or_reuse_integration(
            repo,
            base_commit=base,
            integration_branch="integration/run-git",
            base_branch="main",
        )


def test_run_artifacts_are_not_staged_or_cleaned(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    (fixture.root / ".gitignore").unlink()
    repo.stage_all()
    repo.commit_all("remove ignore rules")
    run_file = fixture.root / ".dag" / "runs" / "run-x" / "run-state.json"
    run_file.parent.mkdir(parents=True)
    run_file.write_text("{}\n", encoding="utf-8")
    repo.stage_all()
    assert repo.run(["diff", "--cached", "--name-only"]).stdout == ""
    repo.clean_untracked()
    assert run_file.exists()


def test_force_added_ignored_run_artifact_is_not_staged_or_cleaned(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    run_file = fixture.root / ".dag" / "runs" / "run-x" / "run-state.json"
    run_file.parent.mkdir(parents=True)
    run_file.write_text('{"tier2RebuildsUsed": 0}\n', encoding="utf-8")
    repo.run(["add", "-f", "--", ".dag/runs/run-x/run-state.json"])
    repo.run(["commit", "-m", "force add ignored run artifact"])

    run_file.write_text('{"tier2RebuildsUsed": 1}\n', encoding="utf-8")
    sibling = run_file.parent / "events.jsonl"
    sibling.write_text("event\n", encoding="utf-8")
    repo.stage_all()
    assert repo.run(["diff", "--cached", "--name-only"]).stdout == ""

    repo.clean_untracked()
    assert run_file.exists()
    assert sibling.exists()


def test_merge_conflict_aborts_and_retains_branches(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        files={"shared.txt": "base\n"},
        specs={"001": spec_markdown("One")},
    )
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-git", base)
    repo.create_branch("spec/001", base)
    (fixture.root / "shared.txt").write_text("spec side\n", encoding="utf-8")
    repo.stage_all()
    repo.commit_all("spec edit")
    spec_head = repo.head()
    repo.checkout("integration/run-git")
    (fixture.root / "shared.txt").write_text("integration side\n", encoding="utf-8")
    repo.stage_all()
    integration_head = repo.commit_all("integration edit")
    with pytest.raises(MergeConflict) as excinfo:
        merge_spec(
            repo,
            spec_branch="spec/001",
            integration_branch="integration/run-git",
            integration_head=integration_head,
            message="merge spec",
        )
    assert excinfo.value.paths == ["shared.txt"]
    assert repo.head() == integration_head
    assert repo.branch_head("spec/001") == spec_head
    assert repo.run(["status", "--porcelain"]).stdout == ""
