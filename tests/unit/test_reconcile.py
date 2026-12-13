from __future__ import annotations

import json
from pathlib import Path

from dag.artifacts import RunPaths
from dag.models.run_state import RunState, SpecNode
from dag.state.journal import Journal
from dag.state.reconcile import reconcile
from tests.fixtures.repos import make_repo, spec_markdown

SHA = "a" * 40


def make_state(integration_head: str, spec_status: str = "running", commit: str | None = None) -> RunState:
    return RunState(
        run_id="run-reconcile",
        run_status="running",
        base_commit_sha=integration_head,
        base_branch="main",
        integration_branch="integration/run-reconcile",
        integration_head=integration_head,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(
                id="001",
                spec_dir="specs/001",
                spec_digest="e" * 64,
                status=spec_status,  # type: ignore[arg-type]
                commit_sha=commit,
                last_passing_commit_sha=commit,
            )
        ],
    )


def test_merge_after_crash_is_recorded_once_and_handoff_is_appended(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    repo.create_branch("spec/001", base)
    target = fixture.root / "feature.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    repo.stage_all()
    spec_head = repo.commit_all("task")
    repo.checkout("integration/run-reconcile")
    merge_sha = repo.merge_no_ff("spec/001", "merge spec 001")
    state = make_state(base, commit=spec_head)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    journal.append(
        "operation",
        {
            "operationType": "merge-spec",
            "state": "intent",
            "branch": "spec/001",
            "expectedIntegrationHead": base,
            "handoffBullets": ["a", "b", "c", "d"],
            "preHead": spec_head,
        },
        op_id="op-merge",
        spec_id="001",
    )
    result = reconcile(paths, state, repo, journal)
    assert not result.halted
    assert state.spec("001").status == "done"
    assert state.spec("001").merge_commit_sha == merge_sha
    assert state.integration_head == merge_sha
    assert f"<!-- spec: 001 merge: {merge_sha} -->" in paths.handoff_path.read_text(encoding="utf-8")


def test_ambiguous_attempt_halts_without_and_with_acknowledgement(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    repo.create_branch("spec/001", base)
    state = make_state(base, commit=base)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    attempts = paths.spec_paths("001").attempts_path
    attempts.parent.mkdir(parents=True, exist_ok=True)
    attempts.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "attemptId": "a1",
                "specId": "001",
                "taskId": "T001",
                "kind": "initial",
                "attemptNumber": 1,
                "startedAt": "2026-01-01T00:00:00Z",
                "startHead": base,
                "evidenceDir": "evidence",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    journal = Journal(paths.journal_path)
    first = reconcile(paths, state, repo, journal)
    assert first.halted
    assert state.run_status == "halted"
    second = reconcile(paths, state, repo, journal, acknowledge_worker_stopped=True)
    assert second.halted
    assert "cannot be proven terminal" in (second.reason or "")


def test_unexpected_integration_movement_halts(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    state = make_state("b" * 40)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    result = reconcile(paths, state, repo, journal)
    assert result.halted
    assert "moved unexpectedly" in (result.reason or "")


def test_reset_intent_is_reconciled_when_head_matches(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    repo.create_branch("spec/001", base)
    state = make_state(base)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    journal.append(
        "operation",
        {
            "operationType": "reset-spec",
            "state": "intent",
            "branch": "spec/001",
            "expectedIntegrationHead": base,
            "postHead": base,
        },
        op_id="op-reset",
        spec_id="001",
    )
    result = reconcile(paths, state, repo, journal)
    assert not result.halted
    assert "reconciled:reset-spec" in result.actions


def test_reset_intent_repairs_stale_commit_and_plan(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    repo.create_branch("spec/001", base)
    state = make_state(base, commit="b" * 40)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    plan_path = paths.spec_paths("001").task_plan_path
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text("{}\n", encoding="utf-8")
    journal = Journal(paths.journal_path)
    journal.append(
        "operation",
        {
            "operationType": "reset-spec",
            "state": "intent",
            "branch": "spec/001",
            "expectedIntegrationHead": base,
            "postHead": base,
        },
        op_id="op-reset",
        spec_id="001",
    )
    result = reconcile(paths, state, repo, journal)
    assert not result.halted
    assert "reconciled:reset-spec" in result.actions
    assert state.spec("001").last_passing_commit_sha == base
    assert state.spec("001").commit_sha == base
    assert not plan_path.exists()


def test_reset_intent_recorded_before_reset_halts_without_alignment(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    repo.create_branch("spec/001", base)
    (fixture.root / "feature.py").write_text("VALUE = 1\n", encoding="utf-8")
    repo.stage_all()
    spec_head = repo.commit_all("spec work ahead of integration")
    state = make_state(base)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    journal.append(
        "operation",
        {
            "operationType": "reset-spec",
            "state": "intent",
            "branch": "spec/001",
            "expectedIntegrationHead": base,
            "postHead": base,
        },
        op_id="op-reset",
        spec_id="001",
    )
    result = reconcile(paths, state, repo, journal)
    assert result.halted
    assert "cannot resolve open operation" in (result.reason or "")
    assert repo.branch_head("spec/001") == spec_head
    assert state.spec("001").last_passing_commit_sha is None
    assert state.spec("001").commit_sha is None


def test_unjournaled_integration_descendant_halts(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    (fixture.root / "foreign.txt").write_text("foreign\n", encoding="utf-8")
    repo.stage_all()
    repo.commit_all("foreign integration work")
    state = make_state(base)
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    result = reconcile(paths, state, repo, journal)
    assert result.halted
    assert "moved unexpectedly" in (result.reason or "")


def test_completed_spec_budget_is_not_changed_by_late_journal_events(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-reconcile", base)
    state = make_state(base, spec_status="running", commit=base)
    state.spec("001").status = "done"
    state.spec("001").merge_commit_sha = base
    paths = RunPaths(fixture.root, "run-reconcile")
    paths.ensure()
    journal = Journal(paths.journal_path)
    journal.append(
        "budget-reserved",
        {"tier1FixesUsed": 2, "tier2RebuildsUsed": 1},
        spec_id="001",
    )
    result = reconcile(paths, state, repo, journal)
    assert not result.halted
    assert state.spec("001").tier1_fixes_used == 0
    assert state.spec("001").tier2_rebuilds_used == 0
