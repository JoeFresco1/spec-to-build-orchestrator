"""Sequential task execution with retries, checks, and per-task commits."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import GitCommitError, GitError, ProviderError, WorkerStopUnconfirmedError
from dag.execution.gate import GATE_CHECKS
from dag.execution.regression import retain_failures
from dag.git.commit_recovery import RetainedCommitEvidence, commit_retained_tree
from dag.git.repo import GitRepo
from dag.graph.topo import topological_sort
from dag.models.attempt import AttemptKind, AttemptRecord
from dag.models.base import digest_text, utcnow
from dag.models.check import CheckResult
from dag.models.plan import SpecTaskPlan, TaskNode
from dag.models.run_state import RunState, SpecNode
from dag.process.checks import run_check
from dag.providers.base import (
    Provider,
    ProviderRequest,
    WorkerResponse,
    validate_response,
)
from dag.state.journal import Journal
from dag.state.reconcile import read_attempts
from dag.state.store import save_state, write_json_atomic, write_text_atomic

Failpoint = Callable[[str], None] | None


@dataclass
class TaskFailure:
    spec_id: str
    task_id: str
    message: str
    failure_logs: str
    current_diff: str
    prior_diffs: list[str]
    attempt_ids: list[str]


class TaskExhausted(Exception):
    def __init__(self, failure: TaskFailure) -> None:
        super().__init__(failure.message)
        self.failure = failure


@dataclass
class ExecutionResult:
    checks: list[CheckResult] = field(default_factory=list)
    commits: list[str] = field(default_factory=list)
    attempt_ids: list[str] = field(default_factory=list)


def _append_attempt(path: Path, record: AttemptRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record.model_dump(by_alias=True, mode="json")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _attempt_evidence_dir(paths: RunPaths, spec_id: str, attempt_id: str) -> Path:
    path = paths.spec_paths(spec_id).root / "attempts" / attempt_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _worker_prompt(spec: SpecNode, task: TaskNode, attempt: int) -> str:
    return (
        f"Implement task {task.id} ({task.type}) for spec {spec.id}. {task.description}\n"
        f"Acceptance criteria:\n"
        + "\n".join(f"- {criterion}" for criterion in task.acceptance_criteria)
        + f"\nThis is attempt {attempt}. Make the declared local check pass. "
        "Return the WorkerResponse JSON; do not claim success without actual changes."
    )


def _invoke_worker(
    provider: Provider,
    *,
    run_id: str,
    spec: SpecNode,
    task: TaskNode,
    attempt: int,
    previous_failure: str,
    repo: GitRepo,
    conventions: str,
    handoff: str,
) -> WorkerResponse:
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="coder",
        run_id=run_id,
        spec_id=spec.id,
        task_id=task.id,
        attempt=attempt,
        prompt=_worker_prompt(spec, task, attempt),
        inputs={
            **({"previousFailure": previous_failure} if previous_failure else {}),
            "task": task.model_dump(by_alias=True, mode="json"),
            "spec": {"id": spec.id, "specDir": spec.spec_dir},
            "conventions": conventions,
            "handoff": handoff,
            "workdir": str(repo.root),
            "branch": repo.current_branch(),
        },
        constraints={"noShell": True, "readOnly": False, "maxOutputBytes": 1048576},
    )
    result = provider.invoke(request)
    validated = validate_response("coder", result.payload)
    assert isinstance(validated, WorkerResponse)
    return validated


def _evidence_text(check: CheckResult | None, summary: str, repo_root: Path) -> str:
    parts = [summary]
    if check is not None:
        for path in (check.stdout_path, check.stderr_path):
            candidate = Path(path)
            if not candidate.is_absolute():
                candidate = repo_root / candidate
            if candidate.exists():
                parts.append(candidate.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(part for part in parts if part.strip())


def _latest_task_attempt(paths: RunPaths, spec_id: str, task_id: str) -> dict[str, Any] | None:
    latest: dict[str, Any] | None = None
    for record in read_attempts(paths.spec_paths(spec_id).attempts_path):
        if record.get("taskId") == task_id:
            latest = record
    return latest


def _mark_task_commit_recovered(
    *,
    paths: RunPaths,
    state: RunState,
    spec: SpecNode,
    task: TaskNode,
    plan: SpecTaskPlan,
    journal: Journal,
    result: ExecutionResult,
    commit_sha: str,
    recorded_digest: str,
    action: str,
) -> None:
    task_state = plan.execution[task.id]
    task_state.status = "passed"
    task_state.last_passing_head = commit_sha
    task_state.current_attempt_id = None
    task_state.updated_at = utcnow()
    spec.last_passing_commit_sha = commit_sha
    spec.commit_sha = commit_sha
    spec.updated_at = utcnow()
    state.touch()
    save_state(paths, state)
    write_json_atomic(
        paths.spec_paths(spec.id).task_plan_path,
        plan.model_dump(by_alias=True, mode="json"),
    )
    journal.append(
        "state-transition",
        {
            "action": action,
            "taskId": task.id,
            "commit": commit_sha,
            "recordedDiffDigest": recorded_digest,
        },
        spec_id=spec.id,
        task_id=task.id,
    )
    result.commits.append(commit_sha)


def _recover_known_commit_failure(
    *,
    repo: GitRepo,
    paths: RunPaths,
    state: RunState,
    spec: SpecNode,
    task: TaskNode,
    plan: SpecTaskPlan,
    journal: Journal,
    result: ExecutionResult,
    expected_branch: str,
) -> bool:
    """Commit the retained tree for a known failed commit, or refuse when unsure.

    Recovery only runs for a task the persisted plan still records as failed, so a
    fresh Tier 2 plan (all tasks pending, zero used tries) is never affected by old
    commit evidence. Every mismatch raises ``COMMIT_AMBIGUOUS`` and leaves the tree
    untouched.
    """
    task_state = plan.execution[task.id]
    if task_state.status != "failed":
        return False
    record = _latest_task_attempt(paths, spec.id, task.id)
    if record is None:
        return False
    outcome = record.get("outcome")
    if outcome not in {"commit-failed", "commit-unknown"}:
        return False
    current_head = repo.head()
    subject = f"{spec.id}/{task.id}"
    if outcome == "commit-unknown":
        raise GitCommitError(
            f"the previous commit for {subject} has an unknown outcome; "
            "inspect HEAD and the staged tree, resolve the commit manually, then resume",
            known=False,
            head=current_head,
        )
    start_head = record.get("startHead")
    expected_digest = record.get("diffDigest")
    if not isinstance(start_head, str) or not isinstance(expected_digest, str):
        raise GitCommitError(
            f"the recorded commit evidence for {subject} is incomplete; "
            "inspect the branch manually, then resume",
            known=False,
            head=current_head,
        )
    evidence = RetainedCommitEvidence(
        subject=subject,
        start_head=start_head,
        diff_digest=expected_digest,
    )
    try:
        recovered = commit_retained_tree(
            repo,
            evidence=evidence,
            expected_branch=expected_branch,
            commit_message=f"task {task.id}: {task.title}",
        )
    except GitCommitError as exc:
        if exc.known:
            journal.append(
                "state-transition",
                {
                    "action": "task-commit-retry-failed",
                    "taskId": task.id,
                    "reason": str(exc),
                    "known": exc.known,
                },
                spec_id=spec.id,
                task_id=task.id,
            )
        raise
    _mark_task_commit_recovered(
        paths=paths,
        state=state,
        spec=spec,
        task=task,
        plan=plan,
        journal=journal,
        result=result,
        commit_sha=recovered.commit_sha,
        recorded_digest=expected_digest,
        action="task-commit-recovered-external" if recovered.external else "task-commit-recovered",
    )
    return True


def execute_task_plan(
    *,
    repo: GitRepo,
    paths: RunPaths,
    state: RunState,
    spec: SpecNode,
    plan: SpecTaskPlan,
    provider: Provider,
    config: Config,
    run_id: str,
    journal: Journal,
    conventions: str,
    handoff: str,
    failpoint: Failpoint = None,
    repaired: bool = False,
) -> ExecutionResult:
    result = ExecutionResult()
    spec_branch = repo.current_branch()
    order = topological_sort(
        [task.id for task in plan.tasks], {task.id: list(task.depends_on) for task in plan.tasks}
    )
    max_attempts = 1 + config.run.max_task_retries

    def local_check(task: TaskNode) -> CheckResult:
        checked = run_check(
            paths=paths,
            kind="task-local",
            argv=task.local_check_cmd,
            cwd=repo.root,
            repo_root=repo.root,
            timeout_seconds=config.timeouts.check_seconds,
            spec_id=spec.id,
            task_id=task.id,
            grace_seconds=config.timeouts.terminate_grace_seconds,
            confirm_seconds=config.timeouts.terminate_confirm_seconds,
        )
        result.checks.append(checked)
        return checked

    for task_id in order:
        task = plan.task(task_id)
        task_state = plan.execution[task_id]
        if task_state.status == "passed":
            continue
        if _recover_known_commit_failure(
            repo=repo,
            paths=paths,
            state=state,
            spec=spec,
            task=task,
            plan=plan,
            journal=journal,
            result=result,
            expected_branch=spec_branch,
        ):
            continue
        # Inline programs are custom tasks, even if a gate uses the same interpreter.
        direct = (
            task.type == "verify" and task.local_check_cmd is not None
            and "-c" not in task.local_check_cmd
            and any(task.local_check_cmd == config.resolve_check_cmd(key, spec.spec_dir, spec.id)
                    for _, key in GATE_CHECKS)
        )
        failure_logs: list[str] = []
        prior_diffs: list[str] = []
        attempt_ids: list[str] = []
        check: CheckResult | None
        if repaired and task_state.status == "failed" and task.local_check_cmd:
            check = local_check(task)
            journal.append("check-recorded", {
                "checkId": check.check_id, "kind": check.kind, "outcome": check.outcome,
                "afterTier1": True,
            }, spec_id=spec.id, task_id=task.id)
            if check.outcome == "passed":
                _mark_task_commit_recovered(
                    paths=paths, state=state, spec=spec, task=task, plan=plan, journal=journal,
                    result=result, commit_sha=repo.head(),
                    recorded_digest=digest_text(repo.diff_range(state.integration_head)),
                    action="task-rechecked-after-tier1",
                )
                repaired = False
                continue
            retain_failures(paths, spec, [check])
            save_state(paths, state)
            failure_logs.append(_evidence_text(check, "repair failed local check", repo.root)[-3000:])
        while task_state.attempts_used < max_attempts:
            attempt_number = task_state.attempts_used + 1
            kind: AttemptKind = "initial" if attempt_number == 1 else "local-retry"
            attempt_id = str(uuid.uuid4())
            start_head = repo.head()
            evidence_dir = _attempt_evidence_dir(paths, spec.id, attempt_id)
            record = AttemptRecord(
                attempt_id=attempt_id,
                spec_id=spec.id,
                task_id=task.id,
                kind=kind,
                attempt_number=attempt_number,
                started_at=datetime.now(UTC),
                start_head=start_head,
                evidence_dir=paths.rel(evidence_dir),
                prior_attempt_ids=list(attempt_ids),
            )
            _append_attempt(paths.spec_paths(spec.id).attempts_path, record)
            task_state.status = "running"
            task_state.attempts_used = attempt_number
            task_state.current_attempt_id = attempt_id
            task_state.updated_at = utcnow()
            save_state(paths, state)
            journal.append(
                "attempt-recorded",
                {"attemptId": attempt_id, "taskId": task.id, "kind": kind, "state": "started"},
                spec_id=spec.id,
                task_id=task.id,
            )
            attempt_ids.append(attempt_id)
            check = None
            outcome: str
            summary = ""
            exit_code: int | None = None
            provider_error: ProviderError | None = None
            try:
                if direct:
                    summary = "Runner executed the configured verification command"
                else:
                    worker = _invoke_worker(
                        provider,
                        run_id=run_id,
                        spec=spec,
                        task=task,
                        attempt=attempt_number,
                        previous_failure=failure_logs[-1][-3500:] if failure_logs else "",
                        repo=repo,
                        conventions=conventions,
                        handoff=handoff,
                    )
                    summary = worker.summary
                    if worker.blocked_reason:
                        raise ProviderError(f"worker blocked: {worker.blocked_reason[:2000]}")
            except WorkerStopUnconfirmedError:
                raise
            except ProviderError as exc:
                provider_error = exc
                summary = str(exc)
                if exc.outcome == "ambiguous":
                    raise WorkerStopUnconfirmedError(
                        f"worker for {spec.id}/{task.id} could not be proven stopped"
                    ) from exc
            repo.stage_all()
            diff_text = repo.staged_diff(start_head)
            diff_digest = digest_text(diff_text)
            write_text_atomic(evidence_dir / "attempt.patch", diff_text)
            prior_diffs.append(diff_text)
            changed = bool(diff_text.strip())
            if task.local_check_cmd is not None:
                check = local_check(task)
            evidence = _evidence_text(check, summary, repo.root)
            exit_code = (
                check.exit_code
                if check is not None
                else (0 if provider_error is None else None)
            )
            if direct and (repo.head() != start_head or repo.dirty_entries()):
                raise GitError(f"verification command changed the repository for {task.id}")
            if provider_error is not None:
                outcome = provider_error.outcome
                if outcome not in {
                    "timeout",
                    "launch-error",
                    "invalid-output",
                    "ambiguous",
                }:
                    outcome = "failed"
                failure_logs.append(str(provider_error))
            elif check is not None and check.outcome != "passed":
                outcome = check.outcome if check.outcome == "timeout" else "failed"
                failure_logs.append(
                    f"local check {check.check_id} outcome={check.outcome} exit={check.exit_code}\n"
                    f"{evidence[-3000:]}"
                )
            elif task.type == "build" and not changed:
                outcome = "unverified-no-change"
                failure_logs.append(f"task {task.id} produced no diff")
            elif task.type == "verify" and not evidence.strip():
                outcome = "unverified-no-change"
                failure_logs.append(f"verify task {task.id} produced no evidence")
            else:
                outcome = "passed"
            end_head = repo.head()
            commit_sha: str | None = None
            if outcome == "passed" and changed:
                commit_message = f"task {task.id}: {task.title}"
                try:
                    commit_sha = repo.commit_all(commit_message)
                except GitCommitError as exc:
                    _append_attempt(
                        paths.spec_paths(spec.id).attempts_path,
                        record.model_copy(
                            update={
                                "ended_at": datetime.now(UTC),
                                "end_head": exc.head,
                                "diff_digest": diff_digest,
                                "exit_code": exit_code if provider_error is None else None,
                                "outcome": "commit-failed" if exc.known else "commit-unknown",
                                "check_result_id": check.check_id if check else None,
                                "summary": f"{summary}\n{exc}".strip(),
                            }
                        ),
                    )
                    result.attempt_ids.append(attempt_id)
                    task_state.status = "failed"
                    task_state.current_attempt_id = None
                    task_state.updated_at = utcnow()
                    write_json_atomic(
                        paths.spec_paths(spec.id).task_plan_path,
                        plan.model_dump(by_alias=True, mode="json"),
                    )
                    journal.append(
                        "attempt-recorded",
                        {
                            "attemptId": attempt_id,
                            "taskId": task.id,
                            "state": "commit-failed" if exc.known else "commit-unknown",
                            "summary": str(exc),
                        },
                        spec_id=spec.id,
                        task_id=task.id,
                    )
                    raise
                end_head = commit_sha
            terminal = record.model_copy(
                update={
                    "ended_at": datetime.now(UTC),
                    "end_head": end_head,
                    "diff_digest": diff_digest,
                    "exit_code": exit_code if provider_error is None else None,
                    "outcome": outcome,
                    "check_result_id": check.check_id if check else None,
                    "summary": summary,
                }
            )
            _append_attempt(paths.spec_paths(spec.id).attempts_path, terminal)
            result.attempt_ids.append(attempt_id)
            if outcome == "passed":
                if commit_sha is not None and failpoint is not None:
                    failpoint("after-task-commit")
                task_state.status = "passed"
                task_state.last_passing_head = end_head
                task_state.current_attempt_id = None
                task_state.updated_at = utcnow()
                spec.last_passing_commit_sha = end_head
                if commit_sha is not None:
                    spec.commit_sha = commit_sha
                spec.updated_at = utcnow()
                state.touch()
                save_state(paths, state)
                write_json_atomic(
                    paths.spec_paths(spec.id).task_plan_path,
                    plan.model_dump(by_alias=True, mode="json"),
                )
                journal.append(
                    "attempt-recorded",
                    {
                        "attemptId": attempt_id,
                        "taskId": task.id,
                        "state": "passed",
                        "commit": commit_sha,
                    },
                    spec_id=spec.id,
                    task_id=task.id,
                )
                if commit_sha is not None:
                    result.commits.append(commit_sha)
                break
            task_state.status = "failed"
            task_state.current_attempt_id = None
            task_state.updated_at = utcnow()
            write_json_atomic(
                paths.spec_paths(spec.id).task_plan_path,
                plan.model_dump(by_alias=True, mode="json"),
            )
            journal.append(
                "attempt-recorded",
                {
                    "attemptId": attempt_id,
                    "taskId": task.id,
                    "state": outcome,
                    "summary": summary,
                },
                spec_id=spec.id,
                task_id=task.id,
            )
            if check and attempt_number == max_attempts and check.outcome == "failed":
                retain_failures(paths, spec, [check])
                save_state(paths, state)
            restore = spec.last_passing_commit_sha or state.integration_head
            repo.reset_hard(restore)
            repo.clean_untracked()
        if task_state.status != "passed":
            failure = TaskFailure(
                spec_id=spec.id,
                task_id=task.id,
                message=f"task {task.id} exhausted {max_attempts} attempts on {spec_branch}",
                failure_logs="\n".join(failure_logs),
                current_diff=repo.diff_range(state.integration_head),
                prior_diffs=prior_diffs,
                attempt_ids=attempt_ids,
            )
            raise TaskExhausted(failure)
    return result


def attempt_patch_text(paths: RunPaths, spec_id: str, attempt_id: str) -> str:
    path = paths.spec_paths(spec_id).root / "attempts" / attempt_id / "attempt.patch"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


__all__ = [
    "ExecutionResult",
    "TaskExhausted",
    "TaskFailure",
    "attempt_patch_text",
    "execute_task_plan",
]
