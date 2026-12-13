"""Resume reconciliation of journal, Git, budgets, and worker evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.errors import StateError
from dag.git.merge import append_handoff
from dag.git.repo import GitRepo
from dag.models.base import utcnow
from dag.models.plan import SpecTaskPlan
from dag.models.run_state import RunState
from dag.state.journal import Journal, JournalEvent
from dag.state.store import write_json_atomic


@dataclass
class ReconcileResult:
    actions: list[str] = field(default_factory=list)
    halted: bool = False
    reason: str | None = None


def read_attempts(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            is_last = index == len(lines) - 1
            if is_last and not line.endswith(("\n", "\r")):
                break
            raise StateError(f"malformed attempts line {index + 1} in {path}") from None
        if not isinstance(record, dict):
            raise StateError(f"attempt record must be an object: {path}")
        records.append(record)
    return records


def _open_intents(events: list[JournalEvent]) -> dict[str, JournalEvent]:
    latest: dict[str, JournalEvent] = {}
    for event in events:
        if event.type == "operation" and event.op_id:
            latest[event.op_id] = event
    return {
        op_id: event
        for op_id, event in latest.items()
        if event.payload.get("state") == "intent"
    }


def reconcile(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    *,
    spec_branch_prefix: str = "spec",
    acknowledge_worker_stopped: bool = False,
) -> ReconcileResult:
    result = ReconcileResult()
    events = journal.read_events()
    merge_budgets(paths, state, events)
    if state.last_event_seq < (events[-1].seq if events else 0):
        state.last_event_seq = events[-1].seq if events else 0
    _reconcile_applied_merges(paths, state, repo, journal, events, result)
    if result.halted:
        _halt(state, result.reason or "unresolved merge")
        return result
    _reconcile_open_intents(paths, state, repo, journal, events, result)
    if result.halted:
        _halt(state, result.reason or "unresolved operation")
        return result
    _reconcile_task_commits(paths, state, repo, journal, result, spec_branch_prefix)
    if result.halted:
        _halt(state, result.reason or "unresolved attempt")
        return result
    _reconcile_ambiguous_attempts(paths, state, result, acknowledge_worker_stopped)
    if result.halted:
        _halt(state, result.reason or "ambiguous worker outcome")
        return result
    _reconcile_git(paths, state, repo, result, spec_branch_prefix)
    if result.halted:
        _halt(state, result.reason or "unexpected git state")
        return result
    if state.run_status == "halted" and not result.halted:
        state.run_status = "running"
        state.halt_reason = None
        state.unresolved_operation_id = None
        result.actions.append("cleared-resolved-halt")
    state.touch()
    return result


def merge_budgets(paths: RunPaths, state: RunState, events: list[JournalEvent]) -> None:
    for spec in state.specs:
        if spec.status == "done":
            continue
        for event in events:
            if event.spec_id != spec.id:
                continue
            payload = event.payload
            if event.type == "budget-reserved":
                spec.tier1_fixes_used = max(
                    spec.tier1_fixes_used, int(payload.get("tier1FixesUsed", 0))
                )
                spec.tier2_rebuilds_used = max(
                    spec.tier2_rebuilds_used, int(payload.get("tier2RebuildsUsed", 0))
                )
        attempts_path = paths.spec_paths(spec.id).attempts_path
        for record in read_attempts(attempts_path):
            if record.get("kind") == "tier1-fix":
                spec.tier1_fixes_used = max(spec.tier1_fixes_used, 1)
            if record.get("kind") == "tier2-rebuild":
                spec.tier2_rebuilds_used = max(spec.tier2_rebuilds_used, 1)


def _reconcile_open_intents(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    events: list[JournalEvent],
    result: ReconcileResult,
) -> None:
    for op_id, event in _open_intents(events).items():
        operation = str(event.payload.get("operationType", ""))
        spec_id = event.spec_id
        if operation in {"create-integration", "create-spec-branch", "checkout-spec"}:
            branch = event.payload.get("branch")
            if isinstance(branch, str) and repo.branch_exists(branch):
                journal.append(
                    "operation",
                    {**event.payload, "state": "reconciled"},
                    op_id=op_id,
                    spec_id=spec_id,
                )
                result.actions.append(f"reconciled:{operation}")
                continue
        elif operation == "reset-spec":
            branch = event.payload.get("branch")
            expected = event.payload.get("postHead")
            if (
                isinstance(branch, str)
                and isinstance(expected, str)
                and isinstance(spec_id, str)
                and repo.branch_exists(branch)
                and repo.branch_head(branch) == expected
            ):
                _repair_tier2_reset(paths, state, spec_id, expected)
                journal.append(
                    "operation",
                    {**event.payload, "state": "reconciled"},
                    op_id=op_id,
                    spec_id=spec_id,
                )
                result.actions.append("reconciled:reset-spec")
                continue
        elif operation == "merge-spec":
            if _finish_merge(paths, state, repo, journal, op_id, event, result):
                continue
        elif operation == "append-handoff":
            if _finish_handoff(paths, journal, op_id, event, result):
                continue
        elif operation == "discard-task-plan":
            plan_path = event.payload.get("taskPlanPath")
            if isinstance(plan_path, str):
                Path(plan_path).unlink(missing_ok=True)
            journal.append(
                "operation",
                {**event.payload, "state": "reconciled"},
                op_id=op_id,
                spec_id=spec_id,
            )
            result.actions.append("reconciled:discard-task-plan")
            continue
        elif operation == "budget-reserve":
            journal.append(
                "operation",
                {**event.payload, "state": "reconciled"},
                op_id=op_id,
                spec_id=spec_id,
            )
            result.actions.append("reconciled:budget-reserve")
            continue
        elif operation == "merge-final-fix" and _finish_final_merge(
            state, repo, journal, op_id, event, result
        ):
            continue
        state.unresolved_operation_id = op_id
        result.halted = True
        result.reason = f"cannot resolve open operation {op_id} ({operation})"
        return


def _reconcile_applied_merges(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    events: list[JournalEvent],
    result: ReconcileResult,
) -> None:
    for event in events:
        if event.type != "operation" or event.payload.get("operationType") != "merge-spec":
            continue
        if event.payload.get("state") != "applied" or not event.spec_id or not event.op_id:
            continue
        try:
            spec = state.spec(event.spec_id)
        except KeyError:
            continue
        if spec.status == "done":
            continue
        if _finish_merge(paths, state, repo, journal, event.op_id, event, result):
            result.actions.append(f"reconciled-applied-merge:{event.spec_id}")


def _finish_merge(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    op_id: str,
    event: JournalEvent,
    result: ReconcileResult,
) -> bool:
    spec_id = event.spec_id
    if not spec_id:
        return False
    branch = event.payload.get("branch")
    expected = event.payload.get("expectedIntegrationHead")
    post_head = event.payload.get("postHead")
    if not isinstance(branch, str) or not isinstance(expected, str):
        return False
    actual = repo.branch_head(state.integration_branch)
    if actual == expected:
        journal.append(
            "operation",
            {**event.payload, "state": "failed", "reason": "merge not found"},
            op_id=op_id,
            spec_id=spec_id,
        )
        result.actions.append("merge-absent")
        return True
    spec = state.spec(spec_id)
    if isinstance(post_head, str) and actual != post_head:
        return False
    if not isinstance(post_head, str) and (
        spec.commit_sha is None or spec.commit_sha not in repo.parents(actual)
    ):
        return False
    if spec.commit_sha is None or not repo.is_ancestor(spec.commit_sha, actual):
        return False
    spec.status = "done"
    spec.merge_commit_sha = actual
    spec.parked_branch = None
    spec.blocking_cause = None
    spec.updated_at = utcnow()
    state.integration_head = actual
    journal.append(
        "operation", {**event.payload, "state": "applied"}, op_id=op_id, spec_id=spec_id
    )
    bullets = event.payload.get("handoffBullets")
    if isinstance(bullets, list) and all(isinstance(item, str) for item in bullets):
        append_handoff(
            paths.handoff_path,
            spec_id=spec_id,
            merge_sha=actual,
            bullets=bullets,
        )
    _discard_plan(paths, spec_id, journal, event.payload)
    result.actions.append("reconciled:merge-spec")
    return True


def _finish_handoff(
    paths: RunPaths,
    journal: Journal,
    op_id: str,
    event: JournalEvent,
    result: ReconcileResult,
) -> bool:
    spec_id = event.spec_id
    merge_sha = event.payload.get("postHead")
    bullets = event.payload.get("handoffBullets")
    if not spec_id or not isinstance(merge_sha, str):
        return False
    if not isinstance(bullets, list) or not all(isinstance(item, str) for item in bullets):
        return False
    append_handoff(
        paths.handoff_path,
        spec_id=spec_id,
        merge_sha=merge_sha,
        bullets=bullets,
    )
    journal.append(
        "operation", {**event.payload, "state": "applied"}, op_id=op_id, spec_id=spec_id
    )
    result.actions.append("reconciled:append-handoff")
    return True


def _finish_final_merge(
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    op_id: str,
    event: JournalEvent,
    result: ReconcileResult,
) -> bool:
    expected = event.payload.get("expectedIntegrationHead")
    post_head = event.payload.get("postHead")
    if not isinstance(expected, str) or not isinstance(post_head, str):
        return False
    actual = repo.branch_head(state.integration_branch)
    if actual not in {expected, post_head}:
        return False
    if actual == post_head:
        state.integration_head = actual
    journal.append("operation", {**event.payload, "state": "applied"}, op_id=op_id)
    result.actions.append("reconciled:merge-final-fix")
    return True


def _reconcile_task_commits(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    journal: Journal,
    result: ReconcileResult,
    spec_branch_prefix: str,
) -> None:
    for spec in state.specs:
        if spec.status not in {"running", "pending"}:
            continue
        plan_path = paths.spec_paths(spec.id).task_plan_path
        if not plan_path.exists():
            continue
        try:
            plan = SpecTaskPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        except ValueError:
            result.halted = True
            result.reason = f"task plan for {spec.id} is unreadable"
            return
        attempts = read_attempts(paths.spec_paths(spec.id).attempts_path)
        changed = False
        for record in attempts:
            task_id = record.get("taskId")
            if not isinstance(task_id, str) or record.get("outcome") != "passed":
                continue
            end_head = record.get("endHead")
            if not isinstance(end_head, str):
                continue
            task_state = plan.execution.get(task_id)
            if task_state is None:
                continue
            branch = f"{spec_branch_prefix}/{spec.id}"
            if not repo.branch_exists(branch) or not repo.is_ancestor(end_head, repo.branch_head(branch)):
                continue
            if task_state.status != "passed":
                task_state.status = "passed"
                task_state.attempts_used = max(task_state.attempts_used, int(record.get("attemptNumber", 1)))
                task_state.last_passing_head = end_head
                task_state.current_attempt_id = None
                task_state.updated_at = utcnow()
                spec.last_passing_commit_sha = end_head
                spec.commit_sha = end_head
                changed = True
        if changed:
            plan.plan_digest = _plan_digest(plan)
            write_json_atomic(plan_path, plan.model_dump(by_alias=True, mode="json"))
            journal.append(
                "state-transition",
                {"action": "task-commit-reconciled", "planDigest": plan.plan_digest},
                spec_id=spec.id,
            )
            result.actions.append(f"reconciled-tasks:{spec.id}")


def _reconcile_ambiguous_attempts(
    paths: RunPaths,
    state: RunState,
    result: ReconcileResult,
    acknowledge: bool,
) -> None:
    for spec in state.specs:
        if spec.status not in {"running", "pending"}:
            continue
        latest: dict[str, dict[str, Any]] = {}
        for record in read_attempts(paths.spec_paths(spec.id).attempts_path):
            attempt_id = record.get("attemptId")
            if isinstance(attempt_id, str):
                latest[attempt_id] = record
        for record in latest.values():
            if record.get("outcome") is None and record.get("endedAt") is None:
                if not acknowledge:
                    result.halted = True
                    result.reason = (
                        f"attempt {record.get('attemptId')} for spec {spec.id} has no proven outcome; "
                        "resume with --acknowledge-worker-stopped after inspecting the branch"
                    )
                    return
                result.halted = True
                result.reason = (
                    f"attempt {record.get('attemptId')} for spec {spec.id} cannot be proven terminal; "
                    "inspect evidence and retry only after manual resolution"
                )
                return


def _reconcile_git(
    paths: RunPaths,
    state: RunState,
    repo: GitRepo,
    result: ReconcileResult,
    spec_branch_prefix: str,
) -> None:
    if not repo.branch_exists(state.integration_branch):
        if state.run_status in {"planned", "running"}:
            return
        result.halted = True
        result.reason = f"integration branch missing: {state.integration_branch}"
        return
    actual = repo.branch_head(state.integration_branch)
    if actual != state.integration_head:
        if (
            state.integration_head
            and repo.is_ancestor(state.integration_head, actual)
            and _final_fix_merge_evidenced(state, repo, actual)
        ):
            state.integration_head = actual
            result.actions.append("updated-integration-head")
            return
        result.halted = True
        result.reason = "integration branch moved unexpectedly"
        return
    for spec in state.specs:
        if spec.status != "running":
            continue
        branch = f"{spec_branch_prefix}/{spec.id}"
        if repo.branch_exists(branch) and spec.last_passing_commit_sha and not repo.is_ancestor(
            spec.last_passing_commit_sha, repo.branch_head(branch)
        ):
            result.halted = True
            result.reason = f"spec branch {branch} lost its last passing commit"
            return
    for op_id, _event in _open_intents(Journal(paths.journal_path).read_events()).items():
        state.unresolved_operation_id = op_id
        result.halted = True
        result.reason = f"open operation remains unresolved: {op_id}"
        return


def _final_fix_merge_evidenced(state: RunState, repo: GitRepo, actual: str) -> bool:
    branch = state.final_fix_branch
    if not branch or not repo.branch_exists(branch):
        return False
    if state.integration_head not in repo.parents(actual):
        return False
    return repo.is_ancestor(repo.branch_head(branch), actual)


def _repair_tier2_reset(paths: RunPaths, state: RunState, spec_id: str, head: str) -> None:
    spec = state.spec(spec_id)
    spec.last_passing_commit_sha = head
    spec.commit_sha = head
    spec.updated_at = utcnow()
    plan_path = paths.spec_paths(spec_id).task_plan_path
    if plan_path.exists():
        plan_path.unlink()
    state.touch()


def _halt(state: RunState, reason: str) -> None:
    state.run_status = "halted"
    state.halt_reason = reason
    state.touch()


def _discard_plan(
    paths: RunPaths, spec_id: str, journal: Journal, payload: dict[str, Any]
) -> None:
    plan_path = paths.spec_paths(spec_id).task_plan_path
    if plan_path.exists():
        plan_path.unlink()
        journal.append(
            "task-plan-discarded",
            {"taskPlanPath": str(plan_path)},
            spec_id=spec_id,
        )


def _plan_digest(plan: SpecTaskPlan) -> str:
    from dag.models.base import digest_json

    return digest_json(
        {
            "specId": plan.spec_id,
            "revision": plan.revision,
            "tasks": [task.model_dump(by_alias=True, mode="json") for task in plan.tasks],
        }
    )
