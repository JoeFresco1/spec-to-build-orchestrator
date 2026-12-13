"""Real temporary-repository regressions for durable Git commit failure recovery."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from dag.artifacts import RunPaths
from dag.cli import main
from dag.config import build_config
from dag.errors import GitCommitError, GitError
from dag.git.repo import DEFAULT_GIT_TIMEOUT, GitRepo, GitResult
from dag.models.base import digest_text
from dag.providers.fake import FakeProvider
from dag.report import load_report
from dag.runner import Runner
from dag.state.reconcile import read_attempts
from dag.state.store import read_state
from tests.fixtures.fake_provider import make_happy_handler
from tests.fixtures.repos import RepoFixture, make_repo, passing_check, spec_markdown

RUN_ID = "run-commit-failure"
SPEC_ID = "001-alpha"
TASK_ID = "T001"
RETAINED_FILE = f"src/{SPEC_ID}_{TASK_ID}.py"


def _config(root: Path):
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


def _remove_identity(monkeypatch: pytest.MonkeyPatch, root: Path, fixture: RepoFixture) -> None:
    """Make commits fail exactly like the preserved run: no usable identity anywhere."""
    empty_global = root / "empty-global.gitconfig"
    empty_system = root / "empty-system.gitconfig"
    empty_global.write_text("", encoding="utf-8")
    empty_system.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty_global))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(empty_system))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "EMAIL",
    ):
        monkeypatch.delenv(name, raising=False)
    fixture.git.run(["config", "--local", "user.useConfigOnly", "true"])
    for key in ("user.name", "user.email"):
        fixture.git.run(["config", "--local", "--unset", key], check=False)


def _restore_identity(fixture: RepoFixture) -> None:
    fixture.git.run(["config", "--local", "--unset", "user.useConfigOnly"])
    fixture.git.run(["config", "--local", "user.name", "Recovered Identity"])
    fixture.git.run(["config", "--local", "user.email", "recovered@example.invalid"])


def _prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fixture = make_repo(tmp_path / "repo", specs={SPEC_ID: spec_markdown("Alpha")})
    _remove_identity(monkeypatch, tmp_path, fixture)
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={SPEC_ID: []}), repo_root=fixture.root
    )
    return fixture, provider, _config(fixture.root)


def _fail_build(fixture: RepoFixture, provider: FakeProvider, config) -> GitCommitError:
    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).build(
            [f"specs/{SPEC_ID}"], run_id=RUN_ID
        )
    return excinfo.value


def _task_attempts(paths: RunPaths) -> list[dict]:
    return [
        record
        for record in read_attempts(paths.spec_paths(SPEC_ID).attempts_path)
        if record.get("taskId") == TASK_ID
    ]


def _tier1_attempts(paths: RunPaths) -> list[dict]:
    return [
        record
        for record in read_attempts(paths.spec_paths(SPEC_ID).attempts_path)
        if record.get("kind") == "tier1-fix"
    ]


def _journal_events(paths: RunPaths) -> list[dict]:
    return [
        json.loads(line)
        for line in paths.journal_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _tier1_reservations(paths: RunPaths) -> list[dict]:
    return [
        event
        for event in _journal_events(paths)
        if event["type"] == "budget-reserved"
        and event["payload"].get("reservation") == "tier1"
    ]


def _log_subjects(fixture: RepoFixture) -> list[str]:
    return fixture.git.run(["log", "--format=%s", f"spec/{SPEC_ID}"]).stdout.splitlines()


def _patch_commit(
    fixture: RepoFixture,
    handler: Callable[[Callable[..., GitResult]], None],
) -> None:
    """Intercept the next ``git commit`` and run ``handler`` instead.

    ``handler`` receives the real ``run`` method so it can manipulate the repository,
    then the intercepted commit reports a simulated failure.
    """
    original = fixture.git.run

    def fake_run(
        args, *, check: bool = True, timeout: int = DEFAULT_GIT_TIMEOUT
    ) -> GitResult:
        if list(args[:2]) == ["commit", "-m"]:
            handler(original)
            return GitResult(
                args=list(args),
                returncode=1,
                stdout="",
                stderr="simulated commit process failure",
            )
        return original(args, check=check, timeout=timeout)

    fixture.git.run = fake_run  # type: ignore[method-assign]


def _tier1_provider(fixture: RepoFixture) -> FakeProvider:
    """Reject the first diff review so a Tier 1 fixer runs, then approve."""
    base = make_happy_handler(spec_graph={SPEC_ID: []})
    reviews = {"count": 0}

    def handler(request):
        payload = base(request)
        if request.role == "diff-reviewer":
            reviews["count"] += 1
            if reviews["count"] == 1:
                payload = {
                    **payload,
                    "approved": False,
                    "issues": [
                        {
                            "severity": "high",
                            "targetId": "src/tier1_fix.py",
                            "summary": "tactical gap remains",
                            "suggestedFix": "apply the tactical fix",
                        }
                    ],
                }
        return payload

    return FakeProvider(handler=handler, repo_root=fixture.root)


def _fail_tier1_commits(monkeypatch: pytest.MonkeyPatch, *, timeout_mode: bool = False):
    """Intercept only ``tier1 fix`` commits; return the original method for restoration."""
    original = GitRepo.run

    def fake_run(self, args, *, check=True, timeout=DEFAULT_GIT_TIMEOUT):
        command = list(args)
        if command[:2] == ["commit", "-m"] and str(command[2]).startswith("tier1 fix"):
            if timeout_mode:
                raise GitError("git command timed out: git commit -m tier1 fix")
            return GitResult(
                args=command,
                returncode=1,
                stdout="",
                stderr="simulated tier1 commit failure",
            )
        return original(self, args, check=check, timeout=timeout)

    monkeypatch.setattr(GitRepo, "run", fake_run)
    return original


def test_missing_identity_halts_truthfully_and_resumes_without_new_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    fixture, provider, config = _prepare(tmp_path, monkeypatch)

    error = _fail_build(fixture, provider, config)
    assert error.known is True
    assert error.code == "COMMIT_FAILED"
    assert error.exit_code == 6
    assert "Author identity unknown" in str(error) or "no email was given" in str(error)

    paths = RunPaths(fixture.root, RUN_ID)
    state = read_state(paths)
    assert state.run_status == "halted"
    assert "commit" in (state.halt_reason or "").lower()
    assert state.spec(SPEC_ID).status == "running"
    assert state.spec(SPEC_ID).commit_sha is None
    assert state.spec(SPEC_ID).tier1_fixes_used == 0
    assert state.spec(SPEC_ID).tier2_rebuilds_used == 0

    assert paths.report_json_path.exists()
    assert paths.report_md_path.exists()
    report = load_report(paths)
    assert report.run_status == "halted"
    assert any("commit" in item.lower() for item in report.unresolved_errors)

    attempts = _task_attempts(paths)
    assert [record.get("outcome") for record in attempts] == [None, "commit-failed"]
    terminal = attempts[-1]
    assert terminal["endedAt"]
    assert terminal["endHead"] == terminal["startHead"]
    assert terminal["diffDigest"]
    assert terminal["checkResultId"]

    plan = json.loads(paths.spec_paths(SPEC_ID).task_plan_path.read_text(encoding="utf-8"))
    assert plan["execution"][TASK_ID]["status"] == "failed"
    assert plan["execution"][TASK_ID]["attemptsUsed"] == 1

    staged = fixture.git.run(["diff", "--cached", "--name-only"]).stdout.splitlines()
    assert RETAINED_FILE in staged
    assert (fixture.root / RETAINED_FILE).exists()

    monkeypatch.chdir(fixture.root)
    assert main(["status", "--run-id", RUN_ID, "--json"]) == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["runStatus"] == "halted"
    assert "commit" in (status_payload["haltReason"] or "").lower()

    assert main(["report", "--run-id", RUN_ID, "--json"]) == 0
    report_payload = json.loads(capsys.readouterr().out)
    assert report_payload["runStatus"] == "halted"
    assert any("commit" in item.lower() for item in report_payload["unresolvedErrors"])

    # A retry while the identity is still missing must halt again, change no counter,
    # and refuse to call the model for the already-checked task.
    calls_before_retry = len(provider.calls)
    with pytest.raises(GitCommitError) as retry:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert retry.value.known is True
    assert retry.value.code == "COMMIT_FAILED"
    assert len(provider.calls) == calls_before_retry
    retried_state = read_state(paths)
    assert retried_state.run_status == "halted"
    assert retried_state.spec(SPEC_ID).tier1_fixes_used == 0
    assert [record.get("outcome") for record in _task_attempts(paths)] == [None, "commit-failed"]
    assert RETAINED_FILE in fixture.git.run(["diff", "--cached", "--name-only"]).stdout.splitlines()

    # Configure identity and resume: the retained tree is committed without a new model call.
    _restore_identity(fixture)
    calls_before_resume = len(provider.calls)
    resumed = Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert resumed.exit_code == 0

    new_calls = provider.calls[calls_before_resume:]
    assert [request.task_id for request in new_calls if request.role == "coder"] == ["T002"]

    final = read_state(paths)
    spec = final.spec(SPEC_ID)
    assert final.run_status == "completed"
    assert spec.status == "done"
    assert spec.tier1_fixes_used == 0
    assert spec.tier2_rebuilds_used == 0
    assert [record.get("outcome") for record in _task_attempts(paths)] == [None, "commit-failed"]

    subjects = _log_subjects(fixture)
    assert subjects.count("task T001: Build the feature") == 1
    assert subjects.count("task T002: Verify the feature") == 1
    log = fixture.git.run(["log", "--format=%H%x09%s", f"spec/{SPEC_ID}"]).stdout.splitlines()
    recovered_sha = next(
        line.split("\t", 1)[0]
        for line in log
        if line.endswith("task T001: Build the feature")
    )
    recovered_files = fixture.git.run(
        ["show", "--name-only", "--format=", recovered_sha]
    ).stdout.splitlines()
    assert RETAINED_FILE in recovered_files

    final_report = load_report(paths)
    assert final_report.run_status == "completed"
    assert any(
        check.kind == "task-local" and check.spec_id == SPEC_ID
        for check in final_report.checks
    )
    assert fixture.git.dirty_entries() == []


def test_manually_committed_retained_tree_resumes_without_duplicate_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture, provider, config = _prepare(tmp_path, monkeypatch)
    _fail_build(fixture, provider, config)

    paths = RunPaths(fixture.root, RUN_ID)
    _restore_identity(fixture)
    fixture.git.run(["commit", "-m", "manual commit of retained T001"])
    manual_head = fixture.git.head()

    calls_before = len(provider.calls)
    resumed = Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert resumed.exit_code == 0
    assert [request.task_id for request in provider.calls[calls_before:] if request.role == "coder"] == [
        "T002"
    ]

    final = read_state(paths)
    assert final.run_status == "completed"
    assert final.spec(SPEC_ID).status == "done"
    assert final.spec(SPEC_ID).tier1_fixes_used == 0
    assert final.spec(SPEC_ID).tier2_rebuilds_used == 0
    assert [record.get("outcome") for record in _task_attempts(paths)] == [None, "commit-failed"]
    subjects = _log_subjects(fixture)
    assert subjects.count("manual commit of retained T001") == 1
    assert subjects.count("task T001: Build the feature") == 0
    events = [
        json.loads(line)
        for line in paths.journal_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    recovered = [event for event in events if event["payload"].get("action") == "task-commit-recovered-external"]
    assert len(recovered) == 1
    assert recovered[0]["payload"]["commit"] == manual_head


def test_changed_retained_tree_halts_as_ambiguous_and_preserves_operator_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture, provider, config = _prepare(tmp_path, monkeypatch)
    _fail_build(fixture, provider, config)

    paths = RunPaths(fixture.root, RUN_ID)
    head_before = fixture.git.head()
    retained = fixture.root / RETAINED_FILE
    retained.write_text("VALUE = 'operator edit'\n", encoding="utf-8", newline="\n")

    _restore_identity(fixture)
    calls_before = len(provider.calls)
    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)

    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert error.exit_code == 6
    assert "unstaged changes" in str(error)

    state = read_state(paths)
    assert state.run_status == "halted"
    assert "unknown" in (state.halt_reason or "")
    report = load_report(paths)
    assert report.run_status == "halted"
    assert any("unknown" in item for item in report.unresolved_errors)

    assert fixture.git.head() == head_before
    assert _log_subjects(fixture) == ["initial fixture"]
    assert retained.read_text(encoding="utf-8") == "VALUE = 'operator edit'\n"
    assert len(provider.calls) == calls_before


def test_failed_commit_is_ambiguous_when_head_moved_to_unrelated_commit(
    tmp_path: Path,
) -> None:
    """A moved HEAD with a clean index is not proof that the intended commit exists."""
    fixture = make_repo(tmp_path / "repo")
    repo = fixture.git
    start_head = repo.head()
    retained = fixture.root / RETAINED_FILE
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_text("VALUE = 1\n", encoding="utf-8", newline="\n")

    def race(real_run: Callable[..., GitResult]) -> None:
        # Another process replaces the branch with unrelated work and leaves both the
        # index and the worktree clean relative to it.
        real_run(["read-tree", "--empty"])
        (fixture.root / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
        real_run(["add", "unrelated.txt"])
        real_run(["commit", "-m", "unrelated work"])
        real_run(["read-tree", "HEAD"])

    _patch_commit(fixture, race)
    with pytest.raises(GitCommitError) as excinfo:
        repo.commit_all("task T001: Build the feature")

    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert error.head != start_head
    assert "tree" in str(error)
    assert fixture.git.head() == error.head
    assert fixture.git.run(["diff", "--cached", "--name-only"]).stdout == ""
    # Nothing was reset: both the unrelated commit and the retained work survive.
    assert retained.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert (fixture.root / "unrelated.txt").read_text(encoding="utf-8") == "unrelated\n"


def test_failed_commit_is_accepted_when_all_proofs_match(tmp_path: Path) -> None:
    """A commit that actually applied is accepted only by the full proof."""
    fixture = make_repo(tmp_path / "repo")
    repo = fixture.git
    start_head = repo.head()
    retained = fixture.root / RETAINED_FILE
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_text("VALUE = 1\n", encoding="utf-8", newline="\n")

    def apply_then_fail(real_run: Callable[..., GitResult]) -> None:
        real_run(["add", "-A"])
        real_run(["commit", "-m", "applied though reported failure"])

    _patch_commit(fixture, apply_then_fail)
    commit_sha = repo.commit_all("task T001: Build the feature")

    assert commit_sha != start_head
    assert commit_sha == fixture.git.head()
    assert fixture.git.parents(commit_sha) == [start_head]
    assert fixture.git.run(["log", "-1", "--format=%s"]).stdout == (
        "applied though reported failure"
    )
    assert fixture.git.dirty_entries() == []


def test_timed_out_commit_is_ambiguous_even_when_head_moved(tmp_path: Path) -> None:
    """A timeout proves nothing: even a moved HEAD must halt as ambiguous, untouched."""
    fixture = make_repo(tmp_path / "repo")
    repo = fixture.git
    start_head = repo.head()
    retained = fixture.root / RETAINED_FILE
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_text("VALUE = 1\n", encoding="utf-8", newline="\n")

    def race_then_timeout(real_run: Callable[..., GitResult]) -> None:
        real_run(["add", "-A"])
        real_run(["commit", "-m", "raced commit"])
        raise GitError("git command timed out: git commit -m task T001")

    _patch_commit(fixture, race_then_timeout)
    with pytest.raises(GitCommitError) as excinfo:
        repo.commit_all("task T001: Build the feature")

    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert error.head == start_head
    raced_head = fixture.git.head()
    assert raced_head != start_head
    assert "timed out" in str(error)
    # No reset: the raced commit and its tree are preserved for inspection.
    assert fixture.git.run(["show", "--name-only", "--format=", raced_head]).stdout.strip()
    assert retained.exists()


def test_timed_out_commit_with_unchanged_head_is_ambiguous(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo")
    repo = fixture.git
    start_head = repo.head()
    retained = fixture.root / RETAINED_FILE
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_text("VALUE = 1\n", encoding="utf-8", newline="\n")

    def timeout(real_run: Callable[..., GitResult]) -> None:
        raise GitError("git command timed out: git commit -m task T001")

    _patch_commit(fixture, timeout)
    with pytest.raises(GitCommitError) as excinfo:
        repo.commit_all("task T001: Build the feature")

    assert excinfo.value.known is False
    assert excinfo.value.code == "COMMIT_AMBIGUOUS"
    assert fixture.git.head() == start_head
    assert retained.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert fixture.git.run(["diff", "--cached", "--name-only"]).stdout.splitlines() == [
        RETAINED_FILE
    ]


def test_failed_commit_with_unchanged_head_is_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real non-zero commit with an unchanged HEAD is a proven known failure."""
    fixture = make_repo(tmp_path / "repo")
    _remove_identity(monkeypatch, tmp_path, fixture)
    start_head = fixture.git.head()
    retained = fixture.root / RETAINED_FILE
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_text("VALUE = 1\n", encoding="utf-8", newline="\n")

    with pytest.raises(GitCommitError) as excinfo:
        fixture.git.commit_all("task T001: Build the feature")

    error = excinfo.value
    assert error.known is True
    assert error.code == "COMMIT_FAILED"
    assert error.head == start_head
    assert fixture.git.head() == start_head
    assert RETAINED_FILE in fixture.git.run(
        ["diff", "--cached", "--name-only"]
    ).stdout.splitlines()


def test_staged_binary_change_is_captured_in_diff_digest(tmp_path: Path) -> None:
    """The recorded digest must distinguish binary contents, not just 'files differ'."""
    fixture = make_repo(tmp_path / "repo")
    repo = fixture.git
    binary = fixture.root / "asset.bin"
    binary.write_bytes(b"\x00first\x00payload\xff\x01")
    repo.stage_all()
    first = repo.staged_diff("HEAD")
    assert "GIT binary patch" in first

    binary.write_bytes(b"\x00second\x00payload\xff\x01")
    repo.stage_all()
    second = repo.staged_diff("HEAD")

    assert digest_text(first) != digest_text(second)


def test_resume_refuses_committed_retained_tree_with_different_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unrelated history with a clean index must never be accepted as the task commit."""
    fixture, provider, config = _prepare(tmp_path, monkeypatch)
    _fail_build(fixture, provider, config)

    paths = RunPaths(fixture.root, RUN_ID)
    retained = fixture.root / RETAINED_FILE
    _restore_identity(fixture)
    retained.write_text("VALUE = 'tampered'\n", encoding="utf-8", newline="\n")
    fixture.git.run(["add", "-A"])
    fixture.git.run(["commit", "-m", "manual unrelated commit"])
    manual_head = fixture.git.head()

    calls_before = len(provider.calls)
    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)

    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert "does not match the recorded evidence" in str(error)

    assert fixture.git.head() == manual_head
    assert _log_subjects(fixture) == ["manual unrelated commit", "initial fixture"]
    assert retained.read_text(encoding="utf-8") == "VALUE = 'tampered'\n"
    assert len(provider.calls) == calls_before

    state = read_state(paths)
    assert state.run_status == "halted"
    assert state.spec(SPEC_ID).tier1_fixes_used == 0
    assert state.spec(SPEC_ID).tier2_rebuilds_used == 0
    plan = json.loads(paths.spec_paths(SPEC_ID).task_plan_path.read_text(encoding="utf-8"))
    assert plan["execution"][TASK_ID]["status"] == "failed"
    assert [record.get("outcome") for record in _task_attempts(paths)] == [None, "commit-failed"]


def test_tier1_fixer_commit_failure_halts_and_resumes_without_new_fixer_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A reserved Tier 1 fix must survive its failed commit and recover without a retry."""
    fixture = make_repo(tmp_path / "repo", specs={SPEC_ID: spec_markdown("Alpha")})
    provider = _tier1_provider(fixture)
    config = _config(fixture.root)
    original_run = _fail_tier1_commits(monkeypatch)

    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).build(
            [f"specs/{SPEC_ID}"], run_id=RUN_ID
        )
    error = excinfo.value
    assert error.known is True
    assert error.code == "COMMIT_FAILED"

    paths = RunPaths(fixture.root, RUN_ID)
    state = read_state(paths)
    assert state.run_status == "halted"
    assert state.spec(SPEC_ID).tier1_fixes_used == 1
    assert state.spec(SPEC_ID).tier2_rebuilds_used == 0
    assert paths.report_json_path.exists()
    assert paths.report_md_path.exists()
    report = load_report(paths)
    assert report.run_status == "halted"
    assert any("commit" in item.lower() for item in report.unresolved_errors)

    monkeypatch.chdir(fixture.root)
    assert main(["status", "--run-id", RUN_ID, "--json"]) == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["runStatus"] == "halted"
    assert "commit" in (status_payload["haltReason"] or "").lower()
    assert main(["report", "--run-id", RUN_ID, "--json"]) == 0
    report_payload = json.loads(capsys.readouterr().out)
    assert report_payload["runStatus"] == "halted"
    assert any("commit" in item.lower() for item in report_payload["unresolvedErrors"])

    attempts = _tier1_attempts(paths)
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "commit-failed"
    assert attempts[0]["attemptNumber"] == 1
    assert attempts[0]["endHead"] == attempts[0]["startHead"]
    assert attempts[0]["diffDigest"]
    assert "simulated tier1 commit failure" in attempts[0]["summary"]

    passed_tasks = [
        record
        for record in read_attempts(paths.spec_paths(SPEC_ID).attempts_path)
        if record.get("taskId") in {TASK_ID, "T002"} and record.get("outcome") == "passed"
    ]
    assert len(passed_tasks) == 2

    fixed = fixture.root / "src" / "tier1_fix.py"
    assert fixed.exists()
    assert "src/tier1_fix.py" in fixture.git.run(
        ["diff", "--cached", "--name-only"]
    ).stdout.splitlines()
    spec_head = fixture.git.branch_head(f"spec/{SPEC_ID}")
    assert attempts[0]["startHead"] == spec_head
    assert [call.role for call in provider.calls].count("tier1-fixer") == 1
    assert len(_tier1_reservations(paths)) == 1

    # Still unwritable: halt again with no provider call, no extra record, no budget change.
    calls_before_retry = len(provider.calls)
    with pytest.raises(GitCommitError) as retry:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert retry.value.known is True
    assert retry.value.code == "COMMIT_FAILED"
    assert len(provider.calls) == calls_before_retry
    retried = read_state(paths)
    assert retried.run_status == "halted"
    assert retried.spec(SPEC_ID).tier1_fixes_used == 1
    assert retried.spec(SPEC_ID).tier2_rebuilds_used == 0
    assert [record["outcome"] for record in _tier1_attempts(paths)] == ["commit-failed"]
    assert fixture.git.branch_head(f"spec/{SPEC_ID}") == spec_head
    assert "src/tier1_fix.py" in fixture.git.run(
        ["diff", "--cached", "--name-only"]
    ).stdout.splitlines()
    assert fixed.exists()

    # Commit works now: recover the retained fixer tree without another fixer call.
    monkeypatch.setattr(GitRepo, "run", original_run)
    calls_before_resume = len(provider.calls)
    resumed = Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert resumed.exit_code == 0

    new_calls = provider.calls[calls_before_resume:]
    assert [call.role for call in new_calls if call.role in {"tier1-fixer", "coder"}] == []
    final = read_state(paths)
    assert final.run_status == "completed"
    assert final.spec(SPEC_ID).status == "done"
    assert final.spec(SPEC_ID).tier1_fixes_used == 1
    assert final.spec(SPEC_ID).tier2_rebuilds_used == 0

    recovered_attempts = _tier1_attempts(paths)
    assert [record["outcome"] for record in recovered_attempts] == ["commit-failed", "passed"]
    assert [record["attemptNumber"] for record in recovered_attempts] == [1, 1]
    recovered_sha = recovered_attempts[-1]["endHead"]
    assert recovered_sha == fixture.git.branch_head(f"spec/{SPEC_ID}")

    subjects = _log_subjects(fixture)
    assert subjects.count("tier1 fix 1: 001-alpha") == 1
    assert subjects.count("task T001: Build the feature") == 1
    assert subjects.count("task T002: Verify the feature") == 1
    recovered_events = [
        event
        for event in _journal_events(paths)
        if event["payload"].get("action") == "tier1-fix-commit-recovered"
    ]
    assert len(recovered_events) == 1
    assert recovered_events[0]["payload"]["commit"] == recovered_sha
    assert len(_tier1_reservations(paths)) == 1
    assert "src/tier1_fix.py" in fixture.git.run(
        ["show", "--name-only", "--format=", recovered_sha]
    ).stdout.splitlines()
    assert fixture.git.dirty_entries() == []


def test_manually_committed_tier1_fix_resumes_without_duplicate_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A human commit of the retained fixer tree is recognized without a fixer call."""
    fixture = make_repo(tmp_path / "repo", specs={SPEC_ID: spec_markdown("Alpha")})
    provider = _tier1_provider(fixture)
    config = _config(fixture.root)
    original_run = _fail_tier1_commits(monkeypatch)

    with pytest.raises(GitCommitError):
        Runner(repo_root=fixture.root, config=config, provider=provider).build(
            [f"specs/{SPEC_ID}"], run_id=RUN_ID
        )

    paths = RunPaths(fixture.root, RUN_ID)
    monkeypatch.setattr(GitRepo, "run", original_run)
    fixture.git.run(["commit", "-m", "manual tier1 fix"])
    manual_head = fixture.git.head()

    calls_before = len(provider.calls)
    resumed = Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)
    assert resumed.exit_code == 0
    new_calls = provider.calls[calls_before:]
    assert [call.role for call in new_calls if call.role in {"tier1-fixer", "coder"}] == []

    final = read_state(paths)
    assert final.run_status == "completed"
    assert final.spec(SPEC_ID).status == "done"
    assert final.spec(SPEC_ID).tier1_fixes_used == 1
    assert final.spec(SPEC_ID).tier2_rebuilds_used == 0
    attempts = _tier1_attempts(paths)
    assert [record["outcome"] for record in attempts] == ["commit-failed", "passed"]
    assert attempts[-1]["endHead"] == manual_head
    subjects = _log_subjects(fixture)
    assert subjects.count("manual tier1 fix") == 1
    assert subjects.count("tier1 fix 1: 001-alpha") == 0
    recovered_events = [
        event
        for event in _journal_events(paths)
        if event["payload"].get("action") == "tier1-fix-commit-recovered-external"
    ]
    assert len(recovered_events) == 1
    assert recovered_events[0]["payload"]["commit"] == manual_head
    assert len(_tier1_reservations(paths)) == 1
    assert fixture.git.dirty_entries() == []


def test_tier1_fixer_commit_recovery_refuses_changed_retained_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An operator edit to the retained fixer tree must halt untouched, not be committed."""
    fixture = make_repo(tmp_path / "repo", specs={SPEC_ID: spec_markdown("Alpha")})
    provider = _tier1_provider(fixture)
    config = _config(fixture.root)
    original_run = _fail_tier1_commits(monkeypatch)

    with pytest.raises(GitCommitError):
        Runner(repo_root=fixture.root, config=config, provider=provider).build(
            [f"specs/{SPEC_ID}"], run_id=RUN_ID
        )

    paths = RunPaths(fixture.root, RUN_ID)
    spec_head = fixture.git.branch_head(f"spec/{SPEC_ID}")
    retained = fixture.root / "src" / "tier1_fix.py"
    retained.write_text("# operator edit\n", encoding="utf-8", newline="\n")
    monkeypatch.setattr(GitRepo, "run", original_run)

    calls_before = len(provider.calls)
    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)

    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert "unstaged changes" in str(error)
    assert fixture.git.branch_head(f"spec/{SPEC_ID}") == spec_head
    assert retained.read_text(encoding="utf-8") == "# operator edit\n"
    assert "tier1 fix 1: 001-alpha" not in _log_subjects(fixture)
    assert len(provider.calls) == calls_before

    state = read_state(paths)
    assert state.run_status == "halted"
    assert "unknown" in (state.halt_reason or "")
    assert state.spec(SPEC_ID).tier1_fixes_used == 1
    assert state.spec(SPEC_ID).tier2_rebuilds_used == 0
    assert [record["outcome"] for record in _tier1_attempts(paths)] == ["commit-failed"]
    assert "src/tier1_fix.py" in fixture.git.run(
        ["diff", "--cached", "--name-only"]
    ).stdout.splitlines()
    report = load_report(paths)
    assert report.run_status == "halted"
    assert any("unknown" in item for item in report.unresolved_errors)


def test_tier1_fixer_timed_out_commit_is_ambiguous_and_resume_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A timed-out fixer commit proves nothing and must never be auto-resolved."""
    fixture = make_repo(tmp_path / "repo", specs={SPEC_ID: spec_markdown("Alpha")})
    provider = _tier1_provider(fixture)
    config = _config(fixture.root)
    original_run = _fail_tier1_commits(monkeypatch, timeout_mode=True)

    with pytest.raises(GitCommitError) as excinfo:
        Runner(repo_root=fixture.root, config=config, provider=provider).build(
            [f"specs/{SPEC_ID}"], run_id=RUN_ID
        )
    error = excinfo.value
    assert error.known is False
    assert error.code == "COMMIT_AMBIGUOUS"
    assert "timed out" in str(error)

    paths = RunPaths(fixture.root, RUN_ID)
    state = read_state(paths)
    assert state.run_status == "halted"
    assert state.spec(SPEC_ID).tier1_fixes_used == 1
    attempts = _tier1_attempts(paths)
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "commit-unknown"
    assert attempts[0]["endHead"] == attempts[0]["startHead"]
    fixed = fixture.root / "src" / "tier1_fix.py"
    assert fixed.exists()
    spec_head = fixture.git.branch_head(f"spec/{SPEC_ID}")

    monkeypatch.setattr(GitRepo, "run", original_run)
    calls_before = len(provider.calls)
    with pytest.raises(GitCommitError) as retry:
        Runner(repo_root=fixture.root, config=config, provider=provider).resume(RUN_ID)

    assert retry.value.known is False
    assert retry.value.code == "COMMIT_AMBIGUOUS"
    assert fixture.git.branch_head(f"spec/{SPEC_ID}") == spec_head
    assert fixed.exists()
    assert len(provider.calls) == calls_before
    retried = read_state(paths)
    assert retried.run_status == "halted"
    assert retried.spec(SPEC_ID).tier1_fixes_used == 1
    assert [record["outcome"] for record in _tier1_attempts(paths)] == ["commit-unknown"]
