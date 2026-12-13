"""Bounded repair ladder: Tier 1 fixes, Tier 2 rebuild, Tier 3 containment."""

from __future__ import annotations

import contextlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import GitCommitError
from dag.git.branches import park_spec_branch, reset_spec_to_integration
from dag.git.commit_recovery import RetainedCommitEvidence, commit_retained_tree
from dag.git.repo import GitRepo
from dag.graph.containment import block_dependents
from dag.models.attempt import AttemptRecord
from dag.models.base import digest_text, utcnow
from dag.models.run_state import RunState, SpecNode
from dag.providers.base import FixerResponse, Provider, ProviderRequest, validate_response
from dag.repair.postmortem import write_deterministic_postmortem
from dag.state.journal import Journal
from dag.state.reconcile import read_attempts
from dag.state.store import save_state


@dataclass
class FailureContext:
    phase: str
    message: str
    failure_logs: str
    current_diff: str
    prior_diffs: list[str] = field(default_factory=list)
    attempt_ids: list[str] = field(default_factory=list)


def tier1_available(config: Config, spec: SpecNode) -> bool:
    return spec.tier1_fixes_used < min(2, config.run.max_tier1_fixes)


def tier2_available(config: Config, spec: SpecNode) -> bool:
    return spec.tier2_rebuilds_used < min(1, config.run.max_tier2_rebuilds)


def reserve_tier1(
    *, paths: RunPaths, state: RunState, spec: SpecNode, journal: Journal
) -> str | None:
    if spec.tier1_fixes_used >= 2:
        return None
    spec.tier1_fixes_used += 1
    spec.updated_at = utcnow()
    state.touch()
    save_state(paths, state)
    op_id = str(uuid.uuid4())
    journal.append(
        "budget-reserved",
        {
            "tier1FixesUsed": spec.tier1_fixes_used,
            "tier2RebuildsUsed": spec.tier2_rebuilds_used,
            "reservation": "tier1",
        },
        op_id=op_id,
        spec_id=spec.id,
    )
    journal.append(
        "operation",
        {
            "operationType": "budget-reserve",
            "state": "applied",
            "reservation": "tier1",
        },
        op_id=op_id,
        spec_id=spec.id,
    )
    return op_id


def reserve_tier2(
    *, paths: RunPaths, state: RunState, spec: SpecNode, journal: Journal
) -> str | None:
    if spec.tier2_rebuilds_used >= 1:
        return None
    spec.tier2_rebuilds_used += 1
    spec.updated_at = utcnow()
    state.touch()
    save_state(paths, state)
    op_id = str(uuid.uuid4())
    journal.append(
        "budget-reserved",
        {
            "tier1FixesUsed": spec.tier1_fixes_used,
            "tier2RebuildsUsed": spec.tier2_rebuilds_used,
            "reservation": "tier2",
        },
        op_id=op_id,
        spec_id=spec.id,
    )
    journal.append(
        "operation",
        {
            "operationType": "budget-reserve",
            "state": "applied",
            "reservation": "tier2",
        },
        op_id=op_id,
        spec_id=spec.id,
    )
    return op_id


def _attempt_diffs(paths: RunPaths, attempt_ids: list[str], spec_id: str) -> list[str]:
    diffs: list[str] = []
    for attempt_id in attempt_ids:
        path = paths.spec_paths(spec_id).root / "attempts" / attempt_id / "attempt.patch"
        if path.exists():
            diffs.append(path.read_text(encoding="utf-8", errors="replace"))
    return diffs


def _append_attempt(path: Path, record: AttemptRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record.model_dump(by_alias=True, mode="json")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _latest_tier1_attempt(paths: RunPaths, spec_id: str) -> dict[str, Any] | None:
    latest: dict[str, Any] | None = None
    for record in read_attempts(paths.spec_paths(spec_id).attempts_path):
        if record.get("kind") == "tier1-fix":
            latest = record
    return latest


def invoke_tier1_fixer(
    *,
    repo: GitRepo,
    paths: RunPaths,
    provider: Provider,
    run_id: str,
    spec: SpecNode,
    conventions: str,
    failure: FailureContext,
    journal: Journal,
) -> bool:
    diff = failure.current_diff or repo.diff_range(state_head(repo))
    prior_diffs = failure.prior_diffs or _attempt_diffs(paths, failure.attempt_ids, spec.id)
    spec_markdown = ""
    with contextlib.suppress(OSError):
        spec_markdown = (repo.root / spec.spec_dir / "spec.md").read_text(encoding="utf-8")
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="tier1-fixer",
        run_id=run_id,
        spec_id=spec.id,
        prompt=(
            "You are the Tier 1 tactical fixer. Fix the root cause of the recorded failure on the "
            "current spec branch. You receive failure logs, the current diff, and every prior "
            f"attempt diff. Do not weaken tests or bypass checks. Failure phase: {failure.phase}. "
            f"Failure: {failure.message}\n\nFailure logs:\n{failure.failure_logs}"
        ),
        inputs={
            "spec": {"id": spec.id, "markdown": spec_markdown},
            "conventions": conventions,
            "failureLogs": failure.failure_logs,
            "currentDiff": diff,
            "priorAttemptDiffs": prior_diffs,
            "priorAttemptIds": failure.attempt_ids,
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": False, "maxOutputBytes": 1048576},
    )
    result = provider.invoke(request)
    validated = validate_response("tier1-fixer", result.payload)
    assert isinstance(validated, FixerResponse)
    start_head = repo.head()
    repo.stage_all()
    diff_text = repo.staged_diff(start_head)
    diff_digest = digest_text(diff_text)
    attempt_number = min(99, spec.tier1_fixes_used)
    attempts_path = paths.spec_paths(spec.id).attempts_path
    try:
        if diff_text.strip():
            end_head = repo.commit_all(f"tier1 fix {spec.tier1_fixes_used}: {spec.id}")
        else:
            end_head = start_head
    except GitCommitError as exc:
        terminal = AttemptRecord(
            attempt_id=str(uuid.uuid4()),
            spec_id=spec.id,
            task_id=None,
            kind="tier1-fix",
            attempt_number=attempt_number,
            started_at=datetime.now(UTC),
            ended_at=datetime.now(UTC),
            start_head=start_head,
            end_head=exc.head,
            diff_digest=diff_digest,
            outcome="commit-failed" if exc.known else "commit-unknown",
            evidence_dir=paths.rel(paths.spec_paths(spec.id).root),
            summary=f"{validated.summary}\n{exc}".strip(),
            prior_attempt_ids=failure.attempt_ids,
        )
        _append_attempt(attempts_path, terminal)
        journal.append(
            "attempt-recorded",
            {
                "attemptId": terminal.attempt_id,
                "kind": "tier1-fix",
                "state": terminal.outcome,
                "summary": str(exc),
            },
            spec_id=spec.id,
        )
        raise
    record = AttemptRecord(
        attempt_id=str(uuid.uuid4()),
        spec_id=spec.id,
        task_id=None,
        kind="tier1-fix",
        attempt_number=attempt_number,
        started_at=datetime.now(UTC),
        ended_at=datetime.now(UTC),
        start_head=start_head,
        end_head=end_head,
        diff_digest=diff_digest,
        outcome="passed",
        evidence_dir=paths.rel(paths.spec_paths(spec.id).root),
        summary=validated.summary,
        prior_attempt_ids=failure.attempt_ids,
    )
    _append_attempt(attempts_path, record)
    journal.append(
        "attempt-recorded",
        {"attemptId": record.attempt_id, "kind": "tier1-fix", "summary": validated.summary},
        spec_id=spec.id,
    )
    return end_head != start_head


def recover_tier1_commit(
    *,
    repo: GitRepo,
    paths: RunPaths,
    spec: SpecNode,
    journal: Journal,
    expected_branch: str,
) -> bool:
    """Recover a retained Tier 1 fixer tree without another provider call or budget use."""
    record = _latest_tier1_attempt(paths, spec.id)
    if record is None:
        return False
    outcome = record.get("outcome")
    if outcome not in {"commit-failed", "commit-unknown"}:
        return False
    current_head = repo.head()
    attempt_number = record.get("attemptNumber")
    start_head = record.get("startHead")
    expected_digest = record.get("diffDigest")
    subject = f"tier 1 fix {attempt_number} for {spec.id}"
    if (
        not isinstance(attempt_number, int)
        or not 1 <= attempt_number <= 99
        or not isinstance(start_head, str)
        or not isinstance(expected_digest, str)
    ):
        raise GitCommitError(
            f"the recorded commit evidence for {subject} is incomplete; "
            "inspect the branch manually, then resume",
            known=False,
            head=current_head,
        )
    if outcome == "commit-unknown":
        raise GitCommitError(
            f"the previous commit for {subject} has an unknown outcome; "
            "inspect HEAD and the staged tree, resolve the commit manually, then resume",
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
            commit_message=f"tier1 fix {attempt_number}: {spec.id}",
        )
    except GitCommitError as exc:
        if exc.known:
            journal.append(
                "state-transition",
                {
                    "action": "tier1-commit-retry-failed",
                    "attemptNumber": attempt_number,
                    "reason": str(exc),
                    "known": exc.known,
                },
                spec_id=spec.id,
            )
        raise
    resolution = (
        "tier1-fix-commit-recovered-external"
        if recovered.external
        else "tier1-fix-commit-recovered"
    )
    recovery_record = AttemptRecord(
        attempt_id=str(uuid.uuid4()),
        spec_id=spec.id,
        task_id=None,
        kind="tier1-fix",
        attempt_number=attempt_number,
        started_at=datetime.now(UTC),
        ended_at=datetime.now(UTC),
        start_head=start_head,
        end_head=recovered.commit_sha,
        diff_digest=expected_digest,
        outcome="passed",
        evidence_dir=paths.rel(paths.spec_paths(spec.id).root),
        summary=(
            "recognized a manually committed retained tier 1 fix"
            if recovered.external
            else "recovered the retained tier 1 fix commit"
        ),
    )
    _append_attempt(paths.spec_paths(spec.id).attempts_path, recovery_record)
    journal.append(
        "state-transition",
        {
            "action": resolution,
            "attemptNumber": attempt_number,
            "commit": recovered.commit_sha,
            "recordedDiffDigest": expected_digest,
        },
        spec_id=spec.id,
    )
    return True


def state_head(repo: GitRepo) -> str:
    return repo.head()


def reset_for_tier2(
    *,
    repo: GitRepo,
    paths: RunPaths,
    state: RunState,
    spec: SpecNode,
    journal: Journal,
    spec_branch_prefix: str,
) -> None:
    branch = f"{spec_branch_prefix}/{spec.id}"
    op_id = str(uuid.uuid4())
    journal.append(
        "operation",
        {
            "operationType": "reset-spec",
            "state": "intent",
            "branch": branch,
            "expectedIntegrationHead": state.integration_head,
            "postHead": state.integration_head,
        },
        op_id=op_id,
        spec_id=spec.id,
    )
    reset_spec_to_integration(
        repo,
        spec_branch=branch,
        integration_branch=state.integration_branch,
        integration_head=state.integration_head,
    )
    plan_path = paths.spec_paths(spec.id).task_plan_path
    if plan_path.exists():
        plan_path.unlink()
    spec.last_passing_commit_sha = state.integration_head
    spec.commit_sha = state.integration_head
    spec.updated_at = utcnow()
    state.touch()
    save_state(paths, state)
    journal.append(
        "operation",
        {
            "operationType": "reset-spec",
            "state": "applied",
            "branch": branch,
            "expectedIntegrationHead": state.integration_head,
            "postHead": state.integration_head,
        },
        op_id=op_id,
        spec_id=spec.id,
    )


def contain_spec(
    *,
    paths: RunPaths,
    state: RunState,
    spec: SpecNode,
    repo: GitRepo,
    cause: str,
    postmortem_path: str | None,
    journal: Journal,
    spec_branch_prefix: str,
) -> list[str]:
    branch = f"{spec_branch_prefix}/{spec.id}"
    try:
        parked = park_spec_branch(repo, branch)
    except Exception:
        parked = branch
    spec.status = "failed"
    spec.parked_branch = parked
    spec.blocking_cause = cause
    spec.post_mortem_path = postmortem_path
    spec.updated_at = utcnow()
    blocked = block_dependents(state, spec.id, cause)
    state.touch()
    save_state(paths, state)
    journal.append(
        "state-transition",
        {
            "specId": spec.id,
            "from": "running",
            "to": "failed",
            "parkedBranch": parked,
            "blockingCause": cause,
            "blocked": blocked,
        },
        spec_id=spec.id,
    )
    return blocked


def ensure_containment_postmortem(
    *,
    paths: RunPaths,
    spec_id: str,
    reason: str,
    details: list[str],
    title: str,
) -> str:
    path = paths.spec_paths(spec_id).postmortem_path
    if not path.exists():
        write_deterministic_postmortem(
            paths=paths, spec_id=spec_id, reason=reason, details=details, title=title
        )
    return paths.rel(path)


__all__ = [
    "FailureContext",
    "contain_spec",
    "ensure_containment_postmortem",
    "invoke_tier1_fixer",
    "recover_tier1_commit",
    "reserve_tier1",
    "reserve_tier2",
    "reset_for_tier2",
    "tier1_available",
    "tier2_available",
]
