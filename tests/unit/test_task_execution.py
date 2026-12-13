from __future__ import annotations

from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import ProviderError
from dag.execution.tasks import TaskExhausted, execute_task_plan
from dag.models.plan import SpecTaskPlan, TaskExecutionState, TaskNode
from dag.models.run_state import RunState, SpecNode
from dag.providers.base import ProviderRequest
from dag.providers.fake import FakeProvider
from dag.state.journal import Journal
from tests.fixtures.fake_provider import CHECK
from tests.fixtures.repos import make_repo, spec_markdown

SHA = "a" * 40


def config(root: Path):
    return build_config(
        checks={
            "global_build": CHECK,
            "typecheck": CHECK,
            "spec_tests": CHECK,
            "prior_spec_tests": CHECK,
        },
        repo_root=root,
    )


def setup(tmp_path: Path, *, files: dict[str, str] | None = None):
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")}, files=files)
    repo = fixture.git
    base = repo.head()
    repo.create_branch("integration/run-task", base)
    repo.create_branch("spec/001", base)
    state = RunState(
        run_id="run-task",
        run_status="running",
        base_commit_sha=base,
        base_branch="main",
        integration_branch="integration/run-task",
        integration_head=base,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(
                id="001",
                spec_dir="specs/001",
                spec_digest="e" * 64,
                status="running",
                last_passing_commit_sha=base,
            )
        ],
    )
    paths = RunPaths(fixture.root, "run-task")
    paths.ensure()
    task = TaskNode(
        id="T001",
        type="build",
        title="build",
        description="write a file",
        depends_on=[],
        local_check_cmd=CHECK,
        acceptance_criteria=["file exists"],
    )
    plan = SpecTaskPlan(
        spec_id="001",
        revision=1,
        plan_digest="0" * 64,
        tasks=[task],
        execution={"T001": TaskExecutionState()},
    )
    return fixture, repo, state, paths, plan


def coder_handler(writes_per_call: list[bool]):
    calls = {"n": 0}

    def handler(request: ProviderRequest) -> dict[str, object]:
        if request.role != "coder":
            raise AssertionError(request.role)
        index = min(calls["n"], len(writes_per_call) - 1)
        should_write = writes_per_call[index]
        calls["n"] += 1
        if should_write:
            workdir = Path(str(request.inputs["workdir"]))
            target = workdir / "src" / "feature.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("VALUE = 1\n", encoding="utf-8")
        return {
            "schemaVersion": 1,
            "summary": "implemented" if should_write else "",
            "changedFiles": ["src/feature.py"] if should_write else [],
            "testsRun": [],
            "blockedReason": None,
        }

    return handler


def test_pass_commits_once_and_records_attempt(tmp_path: Path) -> None:
    fixture, repo, state, paths, plan = setup(tmp_path)
    result = execute_task_plan(
        repo=repo,
        paths=paths,
        state=state,
        spec=state.spec("001"),
        plan=plan,
        provider=FakeProvider(handler=coder_handler([True])),
        config=config(fixture.root),
        run_id="run-task",
        journal=Journal(paths.journal_path),
        conventions="# conventions",
        handoff="# handoff",
    )
    assert len(result.commits) == 1
    assert state.spec("001").commit_sha == repo.head()
    assert plan.execution["T001"].status == "passed"
    lines = paths.spec_paths("001").attempts_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert '"passed"' in lines[-1]


def test_verify_task_without_diff_passes_without_commit(tmp_path: Path) -> None:
    fixture, repo, state, paths, plan = setup(tmp_path)
    build_task = plan.task("T001")
    verify_task = TaskNode(
        id="T002",
        type="verify",
        title="verify",
        description="run checks without changing files",
        depends_on=["T001"],
        local_check_cmd=CHECK,
        acceptance_criteria=["checks pass"],
    )
    plan = SpecTaskPlan(
        spec_id="001",
        revision=1,
        plan_digest="1" * 64,
        tasks=[build_task, verify_task],
        execution={"T001": TaskExecutionState(), "T002": TaskExecutionState()},
    )
    calls = {"n": 0}

    def handler(request: ProviderRequest) -> dict[str, object]:
        assert request.role == "coder"
        calls["n"] += 1
        if calls["n"] == 1:
            workdir = Path(str(request.inputs["workdir"]))
            target = workdir / "src" / "feature.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("VALUE = 1\n", encoding="utf-8")
            return {
                "schemaVersion": 1,
                "summary": "implemented",
                "changedFiles": ["src/feature.py"],
                "testsRun": [],
                "blockedReason": None,
            }
        return {
            "schemaVersion": 1,
            "summary": "verified with no changes",
            "changedFiles": [],
            "testsRun": [],
            "blockedReason": None,
        }

    result = execute_task_plan(
        repo=repo,
        paths=paths,
        state=state,
        spec=state.spec("001"),
        plan=plan,
        provider=FakeProvider(handler=handler),
        config=config(fixture.root),
        run_id="run-task",
        journal=Journal(paths.journal_path),
        conventions="# conventions",
        handoff="# handoff",
    )

    assert calls["n"] == 2
    assert len(result.commits) == 1
    assert plan.execution["T001"].status == "passed"
    assert plan.execution["T002"].status == "passed"
    assert repo.head() == result.commits[0]
    assert plan.execution["T002"].last_passing_head == result.commits[0]
    assert state.spec("001").commit_sha == result.commits[0]
    assert state.spec("001").last_passing_commit_sha == result.commits[0]


def test_no_change_retries_then_passes(tmp_path: Path) -> None:
    fixture, repo, state, paths, plan = setup(tmp_path)
    result = execute_task_plan(
        repo=repo,
        paths=paths,
        state=state,
        spec=state.spec("001"),
        plan=plan,
        provider=FakeProvider(handler=coder_handler([False, False, True])),
        config=config(fixture.root),
        run_id="run-task",
        journal=Journal(paths.journal_path),
        conventions="# conventions",
        handoff="# handoff",
    )
    assert plan.execution["T001"].attempts_used == 3
    assert plan.execution["T001"].status == "passed"
    assert len(result.commits) == 1


def test_exhausted_attempts_restore_last_passing_head(tmp_path: Path) -> None:
    fixture, repo, state, paths, plan = setup(tmp_path)
    with pytest.raises(TaskExhausted) as excinfo:
        execute_task_plan(
            repo=repo,
            paths=paths,
            state=state,
            spec=state.spec("001"),
            plan=plan,
            provider=FakeProvider(handler=coder_handler([False])),
            config=config(fixture.root),
            run_id="run-task",
            journal=Journal(paths.journal_path),
            conventions="# conventions",
            handoff="# handoff",
        )
    assert "exhausted" in str(excinfo.value)
    assert repo.head() == state.integration_head
    assert plan.execution["T001"].attempts_used == 3
    assert excinfo.value.failure.prior_diffs


def test_worker_provider_error_consumes_attempts(tmp_path: Path) -> None:
    fixture, repo, state, paths, plan = setup(tmp_path)

    def handler(request: ProviderRequest) -> dict[str, object]:
        raise ProviderError("provider failed", outcome="launch-error")

    with pytest.raises(TaskExhausted):
        execute_task_plan(
            repo=repo,
            paths=paths,
            state=state,
            spec=state.spec("001"),
            plan=plan,
            provider=FakeProvider(handler=handler),
            config=config(fixture.root),
            run_id="run-task",
            journal=Journal(paths.journal_path),
            conventions="# conventions",
            handoff="# handoff",
        )
    assert plan.execution["T001"].attempts_used == 3


@pytest.mark.parametrize("passing", [True, False])
def test_gate_verify_runs_without_provider_and_keeps_retry_evidence(
    tmp_path: Path, passing: bool
) -> None:
    import sys

    test = f"""import unittest
class Sample(unittest.TestCase):
    def test_result(self):
        self.assertTrue({passing})
"""
    fixture, repo, state, paths, plan = setup(tmp_path, files={"test_sample.py": test})
    cmd = [sys.executable, "-m", "unittest"]
    cfg = build_config(
        checks={
            "spec_tests": cmd,
            "global_build": CHECK,
            "typecheck": CHECK,
            "prior_spec_tests": CHECK,
        },
        repo_root=fixture.root,
        run={"max_task_retries": 1},
    )
    node = plan.task("T001")
    node.type = "verify"
    node.local_check_cmd = cmd
    provider = FakeProvider()

    def run():
        return execute_task_plan(
            repo=repo,
            paths=paths,
            state=state,
            spec=state.spec("001"),
            plan=plan,
            provider=provider,
            config=cfg,
            run_id="run-task",
            journal=Journal(paths.journal_path),
            conventions="",
            handoff="",
        )

    if passing:
        result = run()
        assert result.commits == []
        assert result.checks[0].outcome == "passed"
    else:
        with pytest.raises(TaskExhausted):
            run()
    assert not provider.calls
    assert len(list(paths.spec_paths("001").checks_dir.glob("*/result.json"))) == (
        1 if passing else 2
    )
    assert repo.head() == state.integration_head
