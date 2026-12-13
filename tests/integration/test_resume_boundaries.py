from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest

import dag.runner as runner_module
from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import HaltError, ProviderError, WorkerStopUnconfirmedError
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state, save_state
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
    return build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        repo_root=root,
    )


def make(tmp_path: Path, *, run_id: str = "run-resume", handler=None, checks=None):
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    if handler is None:
        handler = make_happy_handler(spec_graph={"001-alpha": []})
    provider = FakeProvider(handler=handler, repo_root=fixture.root)
    cfg = config(fixture.root) if checks is None else checks
    return fixture, provider, cfg, run_id


def test_resume_after_task_commit_finishes_without_duplicate_commit(tmp_path: Path) -> None:
    fixture, provider, cfg, run_id = make(tmp_path)
    runner = Runner(repo_root=fixture.root, config=cfg, provider=provider, failpoint=failpoint("after-task-commit"))
    with pytest.raises(Injected):
        runner.build(["specs/001-alpha"], run_id=run_id)
    state = read_state(RunPaths(fixture.root, run_id))
    assert state.spec("001-alpha").status == "running"
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    final = read_state(resumed.paths)
    assert final.spec("001-alpha").status == "done"
    assert resumed.exit_code == 0
    log = fixture.git.run(["log", "--oneline", "spec/001-alpha"]).stdout.splitlines()
    task_commits = [line for line in log if line.split(" ", 1)[1].startswith("task ")]
    assert len(task_commits) == 2


def test_resume_with_custom_branch_prefix_does_not_recall_tasks(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    check = passing_check()
    cfg = build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        repo_root=fixture.root,
        run={"spec_branch_prefix": "specbranch"},
    )
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}), repo_root=fixture.root
    )
    runner = Runner(
        repo_root=fixture.root,
        config=cfg,
        provider=provider,
        failpoint=failpoint("after-task-commit"),
    )
    with pytest.raises(Injected):
        runner.build(["specs/001-alpha"], run_id="run-prefix")
    before = Counter(call.task_id for call in provider.calls if call.role == "coder")
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume("run-prefix")
    after = Counter(call.task_id for call in provider.calls if call.role == "coder")
    assert resumed.exit_code == 0
    assert read_state(resumed.paths).spec("001-alpha").status == "done"
    assert after["T001"] == before["T001"] == 1
    assert after["T002"] == 1
    log = fixture.git.run(["log", "--format=%s", "specbranch/001-alpha"]).stdout.splitlines()
    assert len([line for line in log if line.startswith("task ")]) == 2


def test_resume_reads_state_after_acquiring_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture, provider, cfg, run_id = make(tmp_path, run_id="run-race")
    runner = Runner(
        repo_root=fixture.root,
        config=cfg,
        provider=provider,
        failpoint=failpoint("after-task-commit"),
    )
    with pytest.raises(Injected):
        runner.build(["specs/001-alpha"], run_id=run_id)
    paths = RunPaths(fixture.root, run_id)
    provider_calls = len(provider.calls)
    real_lock = runner_module.ControllerLock

    class RacingLock:
        def __init__(self, lock_paths: RunPaths, journal=None) -> None:
            self.inner = real_lock(lock_paths, journal)

        def acquire(self):
            raced = read_state(paths)
            spec = raced.spec("001-alpha")
            spec.status = "done"
            spec.commit_sha = fixture.git.branch_head("spec/001-alpha")
            spec.merge_commit_sha = fixture.git.branch_head("integration/" + run_id)
            spec.parked_branch = None
            raced.run_status = "completed"
            raced.touch()
            save_state(paths, raced)
            return self.inner.acquire()

        def release(self) -> None:
            self.inner.release()

    monkeypatch.setattr(runner_module, "ControllerLock", RacingLock)
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    assert resumed.state.run_status == "completed"
    assert len(provider.calls) == provider_calls


def test_resume_after_merge_before_state_records_once(tmp_path: Path) -> None:
    fixture, provider, cfg, run_id = make(tmp_path)
    runner = Runner(repo_root=fixture.root, config=cfg, provider=provider, failpoint=failpoint("after-merge-before-state"))
    with pytest.raises(Injected):
        runner.build(["specs/001-alpha"], run_id=run_id)
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    state = read_state(resumed.paths)
    spec = state.spec("001-alpha")
    assert spec.status == "done"
    handoff = resumed.paths.handoff_path.read_text(encoding="utf-8")
    assert handoff.count(f"<!-- spec: 001-alpha merge: {spec.merge_commit_sha} -->") == 1
    merges = fixture.git.run(["log", "--merges", "--oneline", "integration/" + run_id]).stdout.splitlines()
    assert len(merges) == 1


def test_resume_after_state_before_handoff_appends_once(tmp_path: Path) -> None:
    fixture, provider, cfg, run_id = make(tmp_path)
    runner = Runner(repo_root=fixture.root, config=cfg, provider=provider, failpoint=failpoint("after-state-before-handoff"))
    with pytest.raises(Injected):
        runner.build(["specs/001-alpha"], run_id=run_id)
    state_before = read_state(RunPaths(fixture.root, run_id))
    assert state_before.spec("001-alpha").status == "done"
    paths_before = RunPaths(fixture.root, run_id)
    marker = f"<!-- spec: 001-alpha merge: {state_before.spec('001-alpha').merge_commit_sha} -->"
    assert marker not in paths_before.handoff_path.read_text(encoding="utf-8")
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    handoff = resumed.paths.handoff_path.read_text(encoding="utf-8")
    assert handoff.count(
        f"<!-- spec: 001-alpha merge: {state_before.spec('001-alpha').merge_commit_sha} -->"
    ) == 1


def test_resume_preserves_budget_reserved_before_fixer(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo2", specs={"bad": spec_markdown("Bad")})
    fail_bad = [
        sys.executable,
        "-c",
        "raise SystemExit(1)",
    ]
    cfg = build_config(
        checks={
            "global_build": passing_check(),
            "typecheck": passing_check(),
            "spec_tests": fail_bad,
            "prior_spec_tests": passing_check(),
        },
        repo_root=fixture.root,
    )
    plans = {"bad": [default_tasks(), default_tasks(), default_tasks(), default_tasks()]}
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"bad": []}, task_plans=plans),
        repo_root=fixture.root,
    )
    runner = Runner(repo_root=fixture.root, config=cfg, provider=provider, failpoint=failpoint("after-budget-reserve"))
    with pytest.raises(Injected):
        runner.build(["specs/bad"], run_id="run-budget-resume")
    paths = RunPaths(fixture.root, "run-budget-resume")
    state = read_state(paths)
    assert state.spec("bad").tier1_fixes_used == 1
    resumed = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume("run-budget-resume")
    final = read_state(paths)
    assert final.spec("bad").tier1_fixes_used == 2
    assert final.spec("bad").tier2_rebuilds_used == 1
    assert final.spec("bad").status == "failed"
    assert resumed.exit_code == 4


def test_done_spec_is_not_rerun_on_resume(tmp_path: Path) -> None:
    fixture, provider, cfg, run_id = make(tmp_path)
    Runner(repo_root=fixture.root, config=cfg, provider=provider).build(
        ["specs/001-alpha"], run_id=run_id
    )
    count = len(provider.calls)
    second = Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    assert second.state.spec("001-alpha").status == "done"
    assert len(provider.calls) == count


def test_resume_refuses_changed_effective_config_except_logging(tmp_path: Path) -> None:
    fixture, provider, cfg, run_id = make(tmp_path)
    Runner(repo_root=fixture.root, config=cfg, provider=provider).build(
        ["specs/001-alpha"], run_id=run_id
    )
    changed = build_config(
        checks={
            "global_build": [sys.executable, "-c", "print('changed')"],
            "typecheck": passing_check(),
            "spec_tests": passing_check(),
            "prior_spec_tests": passing_check(),
        },
        repo_root=fixture.root,
    )
    with pytest.raises(HaltError, match="effective configuration changed"):
        Runner(repo_root=fixture.root, config=changed, provider=provider).resume(run_id)
    logging_only = build_config(
        checks={
            "global_build": passing_check(),
            "typecheck": passing_check(),
            "spec_tests": passing_check(),
            "prior_spec_tests": passing_check(),
        },
        repo_root=fixture.root,
        logging={"level": "debug"},
    )
    resumed = Runner(repo_root=fixture.root, config=logging_only, provider=provider).resume(run_id)
    assert resumed.exit_code == 0


def test_unconfirmed_worker_stop_halts_and_requires_acknowledgement(tmp_path: Path) -> None:
    happy = make_happy_handler(spec_graph={"001-alpha": []})

    def ambiguous(request):
        if request.role == "coder":
            raise ProviderError("worker could not be proven stopped", outcome="ambiguous")
        return happy(request)

    fixture, provider, cfg, run_id = make(tmp_path, handler=ambiguous)
    with pytest.raises(WorkerStopUnconfirmedError):
        Runner(repo_root=fixture.root, config=cfg, provider=provider).build(
            ["specs/001-alpha"], run_id=run_id
        )
    state = read_state(RunPaths(fixture.root, run_id))
    assert state.run_status == "halted"
    assert "proven stopped" in (state.halt_reason or "")
    assert RunPaths(fixture.root, run_id).report_json_path.exists()
    with pytest.raises(HaltError, match="acknowledge-worker-stopped"):
        Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(run_id)
    with pytest.raises(HaltError, match="cannot be proven terminal"):
        Runner(repo_root=fixture.root, config=cfg, provider=provider).resume(
            run_id, acknowledge_worker_stopped=True
        )
