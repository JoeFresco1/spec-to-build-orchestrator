"""Deterministic run loop and orchestration entry point."""

from __future__ import annotations

import copy
import json
import secrets
import string
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import Config, load_config
from dag.errors import (
    GitCommitError,
    GitError,
    HaltError,
    InputError,
    PlanningError,
    ProviderError,
    UsageError,
    WorkerStopUnconfirmedError,
)
from dag.execution.final_gate import run_final_gate
from dag.execution.gate import run_spec_gate
from dag.execution.regression import replay_failures, retain_failures
from dag.execution.tasks import TaskExhausted, execute_task_plan
from dag.git.branches import create_or_reuse_integration, prepare_spec_branch
from dag.git.merge import MergeConflict, append_handoff, merge_spec
from dag.git.repo import GitRepo
from dag.graph.validate import validate_spec_graph_ids
from dag.models.base import digest_json, utcnow
from dag.models.check import CheckResult
from dag.models.plan import SpecTaskPlan
from dag.models.report import FinalGateReport, FinalReport
from dag.models.run_state import RunState, SpecNode
from dag.planning.spec_plan import (
    persist_spec_plan,
    plan_spec_graph,
    select_specs,
)
from dag.planning.task_plan import (
    TaskPlanInvalid,
    load_task_plan,
    plan_task_graph,
)
from dag.providers.base import Provider
from dag.providers.command import CommandProvider
from dag.providers.fake import FakeProvider
from dag.repair.ladder import (
    FailureContext,
    contain_spec,
    ensure_containment_postmortem,
    invoke_tier1_fixer,
    recover_tier1_commit,
    reserve_tier1,
    reserve_tier2,
    reset_for_tier2,
    tier1_available,
    tier2_available,
)
from dag.repair.postmortem import generate_postmortem
from dag.report import build_report, write_report
from dag.review.diff_review import check_selected_specs, run_diff_review
from dag.scheduler import next_ready_spec, propagate_pending_containment
from dag.state.journal import Journal
from dag.state.lock import ControllerLock
from dag.state.reconcile import reconcile
from dag.state.store import read_state, save_state, write_json_atomic, write_text_atomic

Failpoint = Callable[[str], None] | None


@dataclass
class RunResult:
    run_id: str
    state: RunState
    paths: RunPaths
    plan_only: bool = False
    graph: dict[str, Any] | None = None
    conventions: str | None = None
    report: FinalReport | None = None
    exit_code: int = 0


def generate_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    suffix = "".join(secrets.choice(string.hexdigits.lower()) for _ in range(6))
    return f"run-{stamp}-{suffix}"


def make_provider(config: Config, repo_root: Path) -> Provider:
    if config.provider.kind == "fake":
        if config.provider.fixture is None:
            raise UsageError("provider.fixture is required for the fake provider")
        return FakeProvider(config.provider.fixture, repo_root=repo_root)
    if config.provider.kind == "opencode":
        provider_config = config.model_copy(
            update={
                "provider": config.provider.model_copy(
                    update={"command": config.provider.opencode_command()}
                )
            }
        )
        return CommandProvider(provider_config, repo_root=repo_root)
    return CommandProvider(config, repo_root=repo_root)


def collect_checks(paths: RunPaths) -> list[CheckResult]:
    checks: dict[str, CheckResult] = {}
    locations = [paths.evidence_dir / "checks"]
    if paths.spec_dir.exists():
        locations.extend(paths.spec_dir.glob("*/checks"))
    for location in locations:
        if not location.exists():
            continue
        for result_path in location.glob("*/result.json"):
            try:
                check = CheckResult.model_validate_json(result_path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            checks[check.check_id] = check
    return list(checks.values())


class Runner:
    def __init__(
        self,
        *,
        repo_root: str | Path,
        config: Config,
        provider: Provider | None = None,
        failpoint: Failpoint = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.config = config
        self.repo = GitRepo(self.repo_root)
        self.provider = provider or make_provider(config, self.repo_root)
        self.failpoint = failpoint

    # ------------------------------------------------------------------ build
    def build(
        self,
        spec_paths: list[str | Path],
        *,
        run_id: str | None = None,
        plan_only: bool = False,
    ) -> RunResult:
        self._require_repo()
        selected = select_specs(self.repo_root, spec_paths)
        ids = [spec.id for spec in selected]
        errors = validate_spec_graph_ids(ids)
        if errors:
            raise InputError("; ".join(errors))
        base_branch = self.repo.current_branch()
        if base_branch == "HEAD":
            raise HaltError("detached HEAD is not a safe base for a run")
        base_commit = self.repo.head()
        if run_id is not None and (self.repo_root / ".dag" / "runs" / run_id).exists():
            existing = read_state(RunPaths(self.repo_root, run_id))
            existing_ids = {spec.id for spec in existing.specs}
            if existing_ids != set(ids):
                raise UsageError(
                    "the supplied --spec set does not match the existing locked run"
                )
            return self.resume(run_id, acknowledge_worker_stopped=False)
        actual_run_id = run_id or generate_run_id()
        paths = RunPaths(self.repo_root, actual_run_id)
        paths.ensure()
        journal = Journal(paths.journal_path)
        lock = ControllerLock(paths, journal)
        lock.acquire()
        try:
            try:
                outcome = plan_spec_graph(
                    repo=self.repo,
                    paths=paths,
                    selected=selected,
                    provider=self.provider,
                    config=self.config,
                    run_id=actual_run_id,
                )
            except (ProviderError, PlanningError) as exc:
                self._write_planning_error(paths, journal, exc)
                if isinstance(exc, ProviderError):
                    raise PlanningError(f"planning failed: {exc}") from exc
                raise
            state = persist_spec_plan(
                repo=self.repo,
                paths=paths,
                outcome=outcome,
                selected=selected,
                config=self.config,
                run_id=actual_run_id,
                base_branch=base_branch,
                base_commit=base_commit,
            )
            if plan_only:
                return RunResult(
                    run_id=actual_run_id,
                    state=state,
                    paths=paths,
                    plan_only=True,
                    graph={
                        "specs": [
                            {
                                "id": spec.id,
                                "specDir": spec.spec_dir,
                                "dependsOn": spec.depends_on,
                            }
                            for spec in state.specs
                        ]
                    },
                    conventions=outcome.conventions,
                    exit_code=0,
                )
            self._start_integration(state, paths, journal)
            if self.failpoint is not None:
                self.failpoint("after-integration-branch")
            return self._run_loop(state, paths, journal)
        finally:
            lock.release()

    def resume(self, run_id: str, *, acknowledge_worker_stopped: bool = False) -> RunResult:
        self._require_repo()
        paths = RunPaths(self.repo_root, run_id)
        self._verify_effective_config(paths)
        journal = Journal(paths.journal_path)
        lock = ControllerLock(paths, journal)
        lock.acquire()
        try:
            state = read_state(paths)
            if state.run_status in {"completed", "failed"}:
                report = self._write_terminal_report_if_missing(state, paths)
                return RunResult(
                    run_id=run_id,
                    state=state,
                    paths=paths,
                    report=report,
                    exit_code=self._terminal_exit_code(state),
                )
            if state.run_status == "halted" and not acknowledge_worker_stopped:
                reason = state.halt_reason or "run is halted"
                if any(token in reason.lower() for token in ("worker", "ambig", "attempt")):
                    raise HaltError(
                        f"{reason}; resume with --acknowledge-worker-stopped after inspecting evidence"
                    )
            result = reconcile(
                paths,
                state,
                self.repo,
                journal,
                spec_branch_prefix=self.config.run.spec_branch_prefix,
                acknowledge_worker_stopped=acknowledge_worker_stopped,
            )
            if result.halted:
                self._finalize_failure(state, paths, journal, halted=True)
                raise HaltError(state.halt_reason or "run halted during reconciliation")
            self._ensure_done_handoffs(state, paths, journal)
            if state.run_status == "planned":
                self._start_integration(state, paths, journal)
            state.run_status = "running"
            state.halt_reason = None
            state.unresolved_operation_id = None
            state.touch()
            save_state(paths, state)
            return self._run_loop(state, paths, journal)
        finally:
            lock.release()

    # --------------------------------------------------------------- internals
    @staticmethod
    def _write_planning_error(paths: RunPaths, journal: Journal, exc: Exception) -> None:
        paths.ensure()
        message = str(exc)
        write_text_atomic(
            paths.planning_dir / "planning-error.md",
            "# Planning rejected\n\n"
            f"- Run: `{paths.run_id}`\n"
            f"- Error: {message}\n\n"
            "No integration branch or worker was started.\n",
        )
        write_json_atomic(
            paths.planning_dir / "planning-error.json",
            {"runId": paths.run_id, "error": message},
        )
        journal.append("halted", {"reason": message, "phase": "planning"})

    def _require_repo(self) -> None:
        if not self.repo.is_repo():
            raise UsageError(f"not a git repository: {self.repo_root}")

    def _verify_effective_config(self, paths: RunPaths) -> None:
        if not paths.effective_config_path.exists():
            return
        try:
            stored = json.loads(paths.effective_config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HaltError(f"effective config is unreadable: {exc}") from exc
        previous = stored.get("config")
        if not isinstance(previous, dict):
            raise HaltError("effective config is missing its frozen configuration")
        before = copy.deepcopy(previous)
        after = copy.deepcopy(self.config.effective_dict())
        for value in (before, after):
            logging_section = value.get("logging")
            if isinstance(logging_section, dict):
                logging_section["level"] = "normalized"
        if before != after:
            raise HaltError(
                "effective configuration changed since the run was planned; "
                "start a new run (only logging.level may change on resume)"
            )

    def _start_integration(self, state: RunState, paths: RunPaths, journal: Journal) -> None:
        op_id = str(uuid.uuid4())
        journal.append(
            "operation",
            {
                "operationType": "create-integration",
                "state": "intent",
                "branch": state.integration_branch,
                "preHead": state.base_commit_sha,
            },
            op_id=op_id,
        )
        try:
            head = create_or_reuse_integration(
                self.repo,
                base_commit=state.base_commit_sha,
                integration_branch=state.integration_branch,
                base_branch=state.base_branch,
            )
        except GitError as exc:
            reason = f"integration branch setup refused: {exc}"
            journal.append(
                "operation",
                {
                    "operationType": "create-integration",
                    "state": "failed",
                    "branch": state.integration_branch,
                    "preHead": state.base_commit_sha,
                    "reason": reason,
                },
                op_id=op_id,
            )
            self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc
        state.integration_head = head
        state.run_status = "running"
        state.touch()
        save_state(paths, state)
        journal.append(
            "operation",
            {
                "operationType": "create-integration",
                "state": "applied",
                "branch": state.integration_branch,
                "preHead": state.base_commit_sha,
                "postHead": head,
            },
            op_id=op_id,
        )

    def _next_executable(self, state: RunState) -> SpecNode | None:
        for spec in state.specs:
            if spec.status == "running":
                return spec
        return next_ready_spec(state)

    def _run_loop(self, state: RunState, paths: RunPaths, journal: Journal) -> RunResult:
        while True:
            propagate_pending_containment(state)
            spec = self._next_executable(state)
            if spec is None:
                break
            owned = spec.status == "running"
            if not owned:
                spec_branch = f"{self.config.run.spec_branch_prefix}/{spec.id}"
                if self.repo.branch_exists(spec_branch):
                    reason = (
                        f"spec branch {spec_branch} already exists and is not owned by this run; "
                        "refusing to modify or merge it"
                    )
                    self._halt_run(state, paths, journal, reason)
                    raise HaltError(reason)
                spec.status = "running"
                if spec.last_passing_commit_sha is None:
                    spec.last_passing_commit_sha = state.integration_head
                spec.updated_at = utcnow()
                save_state(paths, state)
                journal.append(
                    "state-transition",
                    {"specId": spec.id, "from": "pending", "to": "running"},
                    spec_id=spec.id,
                )
            self._build_spec(state, spec, paths, journal, owned)
        return self._finish_run(state, paths, journal)

    def _build_spec(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        owned: bool,
    ) -> None:
        spec_branch = f"{self.config.run.spec_branch_prefix}/{spec.id}"
        op_id = str(uuid.uuid4())
        journal.append(
            "operation",
            {
                "operationType": "create-spec-branch",
                "state": "intent",
                "branch": spec_branch,
                "preHead": state.integration_head,
            },
            op_id=op_id,
            spec_id=spec.id,
        )
        try:
            prepare_spec_branch(
                self.repo,
                spec_branch=spec_branch,
                integration_branch=state.integration_branch,
                integration_head=state.integration_head,
                owned=owned,
                last_passing_head=spec.last_passing_commit_sha,
            )
        except GitError as exc:
            reason = f"spec branch preparation refused: {exc}"
            journal.append(
                "operation",
                {
                    "operationType": "create-spec-branch",
                    "state": "failed",
                    "branch": spec_branch,
                    "preHead": state.integration_head,
                    "reason": reason,
                },
                op_id=op_id,
                spec_id=spec.id,
            )
            self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc
        journal.append(
            "operation",
            {
                "operationType": "create-spec-branch",
                "state": "applied",
                "branch": spec_branch,
                "preHead": state.integration_head,
                "postHead": self.repo.head(),
            },
            op_id=op_id,
            spec_id=spec.id,
        )
        conventions = self._read_text(paths.conventions_path)
        handoff = self._read_text(paths.handoff_path)
        try:
            check_selected_specs(self.repo, state)
        except GitError as exc:
            self._halt_run(state, paths, journal, str(exc))
            raise HaltError(str(exc)) from exc
        plan: SpecTaskPlan | None = None
        plan_path = paths.spec_paths(spec.id).task_plan_path
        if plan_path.exists():
            try:
                plan = load_task_plan(paths, spec.id)
            except ProviderError:
                plan = None
        postmortem_text: str | None = None
        if spec.post_mortem_path and spec.tier2_rebuilds_used > 0:
            postmortem_text = self._read_text(self.repo_root / spec.post_mortem_path)
            if not postmortem_text:
                postmortem_text = None
        try:
            if plan is None:
                result = plan_task_graph(
                    repo=self.repo,
                    paths=paths,
                    spec=spec,
                    provider=self.provider,
                    config=self.config,
                    run_id=state.run_id,
                    conventions=conventions,
                    handoff=handoff,
                    postmortem=postmortem_text,
                    start_revision=max(1, spec.task_plan_revision + 1),
                )
                plan = result.plan
                spec.task_plan_revision = plan.revision
                spec.updated_at = utcnow()
                save_state(paths, state)
        except TaskPlanInvalid as exc:
            self._contain_invalid_plan(state, spec, paths, journal, exc)
            return
        except ProviderError as exc:
            self._contain_planning_provider_failure(state, spec, paths, journal, str(exc))
            return
        assert plan is not None
        try:
            self._execute_and_repair(state, spec, paths, journal, plan, conventions, handoff)
        except GitCommitError as exc:
            detail = (
                "no commit was created and the staged work is retained; "
                "fix the Git error, then resume"
                if exc.known
                else "the commit result is unknown; inspect HEAD and the staged tree before resuming"
            )
            reason = f"git commit failed while building {spec.id}: {exc}; {detail}"
            if state.run_status != "halted":
                self._halt_run(state, paths, journal, reason)
            raise
        except GitError as exc:
            reason = f"git operation failed while building {spec.id}: {exc}"
            if state.run_status != "halted":
                self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc

    def _execute_and_repair(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        plan: SpecTaskPlan,
        conventions: str,
        handoff: str,
    ) -> None:
        while True:
            repaired = recover_tier1_commit(
                repo=self.repo,
                paths=paths,
                spec=spec,
                journal=journal,
                expected_branch=f"{self.config.run.spec_branch_prefix}/{spec.id}",
            )
            failure = self._execute_and_evaluate(
                state, spec, paths, journal, plan, conventions, handoff, repaired
            )
            if failure is None:
                self._merge_and_finish(state, spec, paths, journal, plan)
                return
            if failure.phase == "invalid-plan":
                self._contain_invalid_plan(
                    state, spec, paths, journal, TaskPlanInvalid([failure.message])
                )
                return
            while True:
                if tier1_available(self.config, spec):
                    op_id = reserve_tier1(paths=paths, state=state, spec=spec, journal=journal)
                    if op_id is None:
                        break
                    if self.failpoint is not None:
                        self.failpoint("after-budget-reserve")
                    try:
                        repaired = invoke_tier1_fixer(
                            repo=self.repo,
                            paths=paths,
                            provider=self.provider,
                            run_id=state.run_id,
                            spec=spec,
                            conventions=conventions,
                            failure=failure,
                            journal=journal,
                        )
                    except ProviderError as exc:
                        failure = FailureContext(
                            phase="tier1-fixer",
                            message=str(exc),
                            failure_logs=str(exc),
                            current_diff=self.repo.diff_range(state.integration_head),
                            prior_diffs=failure.prior_diffs,
                            attempt_ids=failure.attempt_ids,
                        )
                    else:
                        if not repaired:
                            failure.failure_logs += "\nPrior tactical fix made no changes. Reassess the cause."
                            continue
                        failure = self._execute_and_evaluate(
                            state, spec, paths, journal, plan, conventions, handoff, repaired
                        )
                        if failure is None:
                            self._merge_and_finish(state, spec, paths, journal, plan)
                            return
                    continue
                if tier2_available(self.config, spec):
                    op_id = reserve_tier2(paths=paths, state=state, spec=spec, journal=journal)
                    if op_id is None:
                        break
                    if not self._tier2_rebuild(
                        state, spec, paths, journal, conventions, handoff, failure
                    ):
                        return
                    plan = load_task_plan(paths, spec.id)
                    spec.task_plan_revision = plan.revision
                    save_state(paths, state)
                    break
                self._contain_exhausted(state, spec, paths, journal, failure)
                return
            # outer loop re-executes after a Tier 2 rebuild

    def _execute_and_evaluate(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        plan: SpecTaskPlan,
        conventions: str,
        handoff: str,
        repaired: bool,
    ) -> FailureContext | None:
        check_selected_specs(self.repo, state)
        try:
            execute_task_plan(
                repo=self.repo,
                paths=paths,
                state=state,
                spec=spec,
                plan=plan,
                provider=self.provider,
                config=self.config,
                run_id=state.run_id,
                journal=journal,
                conventions=conventions,
                handoff=handoff,
                repaired=repaired,
                failpoint=self.failpoint,
            )
        except TaskExhausted as exc:
            return FailureContext(
                phase="task",
                message=exc.failure.message,
                failure_logs=exc.failure.failure_logs,
                current_diff=exc.failure.current_diff,
                prior_diffs=exc.failure.prior_diffs or self._prior_diffs(paths, spec.id),
                attempt_ids=exc.failure.attempt_ids,
            )
        except WorkerStopUnconfirmedError as exc:
            self._halt_run(state, paths, journal, str(exc))
            raise
        return self._evaluate_branch(state, spec, paths, journal, conventions)

    def _evaluate_branch(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        conventions: str,
    ) -> FailureContext | None:
        check_selected_specs(self.repo, state)
        gate = run_spec_gate(
            paths=paths, repo=self.repo, config=self.config, spec=spec, journal=journal
        )
        if not gate.passed:
            retain_failures(paths, spec, gate.failed_checks)
            save_state(paths, state)
            logs = "\n".join(
                f"{check.kind} gateRun={check.gate_run} outcome={check.outcome} "
                f"exit={check.exit_code} stdout={check.stdout_path} stderr={check.stderr_path}"
                for check in gate.failed_checks
            )
            return FailureContext(
                phase="gate",
                message="spec gate failed after one deterministic rerun",
                failure_logs=logs,
                current_diff=self.repo.diff_range(state.integration_head),
                prior_diffs=self._prior_diffs(paths, spec.id),
            )
        if spec.tier2_rebuilds_used and spec.regression_tests:
            problem = replay_failures(self.repo, paths, spec, self.config, journal)
            if problem:
                return FailureContext(
                    phase="gate", message=problem, failure_logs=problem,
                    current_diff=self.repo.diff_range(state.integration_head),
                    prior_diffs=self._prior_diffs(paths, spec.id),
                )
        try:
            review = run_diff_review(
                repo=self.repo,
                paths=paths,
                provider=self.provider,
                config=self.config,
                run_id=state.run_id,
                spec=spec,
                conventions=conventions,
                integration_head=state.integration_head,
                journal=journal,
            )
        except ProviderError as exc:
            reason = f"diff review unavailable for {spec.id}: {exc}"
            self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc
        if review.approved:
            return None
        issues = "\n".join(
            f"[{issue.severity}] {issue.target_id}: {issue.summary}" for issue in review.issues
        )
        return FailureContext(
            phase="diff-review",
            message=f"diff review {review.review_id} rejected the change",
            failure_logs=issues or (review.summary or "rejected without details"),
            current_diff=self.repo.diff_range(state.integration_head),
            prior_diffs=self._prior_diffs(paths, spec.id),
        )

    def _tier2_rebuild(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        conventions: str,
        handoff: str,
        failure: FailureContext,
    ) -> bool:
        try:
            postmortem = generate_postmortem(
                repo=self.repo,
                paths=paths,
                provider=self.provider,
                run_id=state.run_id,
                spec=spec,
                diff=failure.current_diff,
                failure_logs=failure.failure_logs,
                attempt_summaries=[],
                kind="tier2",
            )
        except ProviderError:
            path = ensure_containment_postmortem(
                paths=paths,
                spec_id=spec.id,
                reason="Tier 2 post-mortem model failed; deterministic evidence retained",
                details=[failure.message, failure.failure_logs],
                title="Tier 2 fallback post-mortem",
            )
            postmortem_markdown = self._read_text(self.repo_root / path)
            spec.post_mortem_path = path
        else:
            postmortem_markdown = postmortem.markdown
            spec.post_mortem_path = paths.rel(postmortem.path)
        save_state(paths, state)
        try:
            reset_for_tier2(
                repo=self.repo,
                paths=paths,
                state=state,
                spec=spec,
                journal=journal,
                spec_branch_prefix=self.config.run.spec_branch_prefix,
            )
        except GitError as exc:
            reason = f"Tier 2 reset refused: {exc}"
            self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc
        if self.failpoint is not None:
            self.failpoint("after-tier2-reset")
        try:
            result = plan_task_graph(
                repo=self.repo,
                paths=paths,
                spec=spec,
                provider=self.provider,
                config=self.config,
                run_id=state.run_id,
                conventions=conventions,
                handoff=handoff,
                postmortem=postmortem_markdown,
                start_revision=max(1, spec.task_plan_revision + 1),
            )
        except TaskPlanInvalid as exc:
            self._contain_invalid_plan(state, spec, paths, journal, exc)
            return False
        except ProviderError as exc:
            self._contain_planning_provider_failure(state, spec, paths, journal, str(exc))
            return False
        spec.task_plan_revision = result.plan.revision
        save_state(paths, state)
        return True

    def _merge_and_finish(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        plan: SpecTaskPlan,
    ) -> None:
        if self.repo.current_branch() != f"{self.config.run.spec_branch_prefix}/{spec.id}":
            self.repo.checkout(f"{self.config.run.spec_branch_prefix}/{spec.id}")
        check_selected_specs(self.repo, state)
        spec.commit_sha = self.repo.head()
        bullets = self._handoff_bullets(spec, plan)
        expected = state.integration_head
        op_id = str(uuid.uuid4())
        journal.append(
            "operation",
            {
                "operationType": "merge-spec",
                "state": "intent",
                "branch": f"{self.config.run.spec_branch_prefix}/{spec.id}",
                "expectedIntegrationHead": expected,
                "handoffBullets": bullets,
                "preHead": spec.commit_sha,
            },
            op_id=op_id,
            spec_id=spec.id,
        )
        try:
            merge_sha = merge_spec(
                self.repo,
                spec_branch=f"{self.config.run.spec_branch_prefix}/{spec.id}",
                integration_branch=state.integration_branch,
                integration_head=expected,
                message=f"merge spec {spec.id}",
            )
        except MergeConflict as exc:
            journal.append(
                "operation",
                {
                    "operationType": "merge-spec",
                    "state": "failed",
                    "branch": f"{self.config.run.spec_branch_prefix}/{spec.id}",
                    "expectedIntegrationHead": expected,
                    "preHead": spec.commit_sha,
                    "reason": str(exc),
                },
                op_id=op_id,
                spec_id=spec.id,
            )
            self._contain_merge_conflict(state, spec, paths, journal, exc)
            return
        except GitError as exc:
            reason = f"merge refused: {exc}"
            journal.append(
                "operation",
                {
                    "operationType": "merge-spec",
                    "state": "failed",
                    "branch": f"{self.config.run.spec_branch_prefix}/{spec.id}",
                    "expectedIntegrationHead": expected,
                    "preHead": spec.commit_sha,
                    "reason": reason,
                },
                op_id=op_id,
                spec_id=spec.id,
            )
            self._halt_run(state, paths, journal, reason)
            raise HaltError(reason) from exc
        journal.append(
            "operation",
            {
                "operationType": "merge-spec",
                "state": "applied",
                "branch": f"{self.config.run.spec_branch_prefix}/{spec.id}",
                "expectedIntegrationHead": expected,
                "postHead": merge_sha,
                "handoffBullets": bullets,
                "preHead": spec.commit_sha,
            },
            op_id=op_id,
            spec_id=spec.id,
        )
        if self.failpoint is not None:
            self.failpoint("after-merge-before-state")
        spec.status = "done"
        spec.merge_commit_sha = merge_sha
        spec.parked_branch = None
        spec.blocking_cause = None
        spec.updated_at = utcnow()
        state.integration_head = merge_sha
        state.touch()
        save_state(paths, state)
        if self.failpoint is not None:
            self.failpoint("after-state-before-handoff")
        written = append_handoff(
            paths.handoff_path,
            spec_id=spec.id,
            merge_sha=merge_sha,
            bullets=bullets,
            minimum=self.config.run.handoff_bullets_min,
            maximum=self.config.run.handoff_bullets_max,
        )
        if written:
            journal.append(
                "handoff-appended",
                {"mergeCommitSha": merge_sha, "bullets": len(bullets)},
                spec_id=spec.id,
            )
        if self.failpoint is not None:
            self.failpoint("after-handoff")
        if not self.config.retention.keep_task_graphs:
            plan_path = paths.spec_paths(spec.id).task_plan_path
            if plan_path.exists():
                plan_path.unlink()
                journal.append(
                    "task-plan-discarded",
                    {"taskPlanPath": str(plan_path)},
                    spec_id=spec.id,
                )
        save_state(paths, state)
        journal.append(
            "state-transition",
            {"specId": spec.id, "from": "running", "to": "done", "mergeCommitSha": merge_sha},
            spec_id=spec.id,
        )

    def _finish_run(self, state: RunState, paths: RunPaths, journal: Journal) -> RunResult:
        try:
            final_gate = run_final_gate(
                repo=self.repo,
                paths=paths,
                state=state,
                config=self.config,
                provider=self.provider,
                run_id=state.run_id,
                journal=journal,
                conventions=self._read_text(paths.conventions_path),
            )
        except GitError as exc:
            self._halt_run(state, paths, journal, str(exc))
            raise HaltError(str(exc)) from exc
        failures = [
            spec
            for spec in state.specs
            if spec.status in {"failed", "blocked", "pending", "running"}
        ]
        if final_gate.report.status == "failed" or failures:
            state.run_status = "failed"
        else:
            state.run_status = "completed"
        state.touch()
        save_state(paths, state)
        unresolved = [
            f"{spec.id}: {spec.blocking_cause or spec.status}" for spec in failures
        ] + final_gate.unresolved_errors
        report = build_report(
            paths,
            state,
            checks=collect_checks(paths),
            final_gate=final_gate.report,
            unresolved_errors=unresolved,
        )
        write_report(paths, report)
        journal.append(
            "report-written",
            {"runStatus": state.run_status, "reportPath": paths.rel(paths.report_md_path)},
            state_digest=digest_json(state.model_dump(by_alias=True, mode="json")),
        )
        state.last_event_seq = journal.last_seq
        save_state(paths, state)
        if final_gate.report.status == "failed":
            exit_code = 5
        elif failures:
            exit_code = 4
        else:
            exit_code = 0
        return RunResult(
            run_id=state.run_id,
            state=state,
            paths=paths,
            report=report,
            exit_code=exit_code,
        )

    def _halt_run(
        self, state: RunState, paths: RunPaths, journal: Journal, reason: str
    ) -> None:
        state.run_status = "halted"
        state.halt_reason = reason
        state.touch()
        save_state(paths, state)
        report = build_report(
            paths,
            state,
            checks=collect_checks(paths),
            final_gate=FinalGateReport(
                status="omitted", reason="run halted before the final gate"
            ),
            unresolved_errors=[reason],
        )
        write_report(paths, report)
        journal.append(
            "halted",
            {"reason": reason},
            state_digest=digest_json(state.model_dump(by_alias=True, mode="json")),
        )

    def _finalize_failure(
        self,
        state: RunState,
        paths: RunPaths,
        journal: Journal,
        *,
        halted: bool,
    ) -> None:
        state.run_status = "halted" if halted else "failed"
        state.touch()
        save_state(paths, state)
        report = build_report(
            paths,
            state,
            checks=collect_checks(paths),
            final_gate=FinalGateReport(
                status="omitted",
                reason="run halted before the final gate" if halted else "run failed before the final gate",
            ),
            unresolved_errors=[state.halt_reason] if state.halt_reason else [],
        )
        write_report(paths, report)
        journal.append(
            "halted" if halted else "report-written",
            {"reason": state.halt_reason} if halted else {"runStatus": state.run_status},
            state_digest=digest_json(state.model_dump(by_alias=True, mode="json")),
        )

    def _write_terminal_report_if_missing(
        self, state: RunState, paths: RunPaths
    ) -> FinalReport | None:
        if paths.report_json_path.exists():
            from dag.report import load_report

            return load_report(paths)
        report = build_report(
            paths,
            state,
            checks=collect_checks(paths),
            final_gate=FinalGateReport(status="omitted", reason="terminal state without report"),
            unresolved_errors=[state.halt_reason] if state.halt_reason else [],
        )
        write_report(paths, report)
        return report

    def _contain_invalid_plan(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        exc: TaskPlanInvalid,
    ) -> None:
        cause = "task plan remained invalid after one targeted correction"
        path = ensure_containment_postmortem(
            paths=paths,
            spec_id=spec.id,
            reason=cause,
            details=exc.errors,
            title="Invalid task plan (contained without Tier 2 rebuild)",
        )
        contain_spec(
            paths=paths,
            state=state,
            spec=spec,
            repo=self.repo,
            cause=cause,
            postmortem_path=path,
            journal=journal,
            spec_branch_prefix=self.config.run.spec_branch_prefix,
        )
        self.repo.checkout(state.integration_branch)

    def _contain_planning_provider_failure(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        message: str,
    ) -> None:
        cause = f"task planning failed: {message}"
        path = ensure_containment_postmortem(
            paths=paths,
            spec_id=spec.id,
            reason=cause,
            details=[message],
            title="Task planning provider failure",
        )
        contain_spec(
            paths=paths,
            state=state,
            spec=spec,
            repo=self.repo,
            cause=cause,
            postmortem_path=path,
            journal=journal,
            spec_branch_prefix=self.config.run.spec_branch_prefix,
        )
        self.repo.checkout(state.integration_branch)

    def _contain_merge_conflict(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        exc: MergeConflict,
    ) -> None:
        cause = f"merge conflict: {exc}"
        path = ensure_containment_postmortem(
            paths=paths,
            spec_id=spec.id,
            reason=cause,
            details=[f"conflicted paths: {', '.join(exc.paths)}"],
            title="Merge conflict (no automatic resolution)",
        )
        contain_spec(
            paths=paths,
            state=state,
            spec=spec,
            repo=self.repo,
            cause=cause,
            postmortem_path=path,
            journal=journal,
            spec_branch_prefix=self.config.run.spec_branch_prefix,
        )
        self.repo.checkout(state.integration_branch)

    def _contain_exhausted(
        self,
        state: RunState,
        spec: SpecNode,
        paths: RunPaths,
        journal: Journal,
        failure: FailureContext,
    ) -> None:
        cause = f"repairs exhausted ({failure.phase}): {failure.message}"
        path = spec.post_mortem_path or ensure_containment_postmortem(
            paths=paths,
            spec_id=spec.id,
            reason=cause,
            details=[failure.failure_logs],
            title="Repair exhausted",
        )
        contain_spec(
            paths=paths,
            state=state,
            spec=spec,
            repo=self.repo,
            cause=cause,
            postmortem_path=path,
            journal=journal,
            spec_branch_prefix=self.config.run.spec_branch_prefix,
        )
        self.repo.checkout(state.integration_branch)

    def _handoff_bullets(self, spec: SpecNode, plan: SpecTaskPlan) -> list[str]:
        bullets = [f"{task.id} ({task.type}): {task.title}" for task in plan.tasks]
        if len(bullets) > self.config.run.handoff_bullets_max:
            bullets = bullets[: self.config.run.handoff_bullets_max]
        extras = [
            f"Spec {spec.id} merged after {len(plan.tasks)} planned tasks.",
            "Spec gate passed: current spec tests, global build, typecheck, and prior spec tests.",
            "Diff reviewer approved and reported no anti-cheating flags.",
            "Shared conventions and required handoff context are retained in the run directory.",
        ]
        for extra in extras:
            if len(bullets) >= self.config.run.handoff_bullets_min:
                break
            bullets.append(extra)
        return bullets[: self.config.run.handoff_bullets_max]

    def _prior_diffs(self, paths: RunPaths, spec_id: str) -> list[str]:
        diffs: list[str] = []
        attempts_dir = paths.spec_paths(spec_id).root / "attempts"
        if attempts_dir.exists():
            for path in sorted(attempts_dir.glob("*/attempt.patch")):
                diffs.append(path.read_text(encoding="utf-8", errors="replace"))
        return diffs

    def _ensure_done_handoffs(self, state: RunState, paths: RunPaths, journal: Journal) -> None:
        for spec in state.specs:
            if spec.status != "done" or not spec.merge_commit_sha:
                continue
            if spec.merge_commit_sha in self._read_text(paths.handoff_path):
                continue
            for event in reversed(journal.read_events()):
                if event.type != "operation" or event.spec_id != spec.id:
                    continue
                if self._read_text(paths.handoff_path).find(spec.merge_commit_sha) >= 0:
                    break
                bullets = event.payload.get("handoffBullets")
                if (
                    event.payload.get("operationType") == "merge-spec"
                    and event.payload.get("state") == "applied"
                    and isinstance(bullets, list)
                    and all(isinstance(item, str) for item in bullets)
                ):
                    append_handoff(
                        paths.handoff_path,
                        spec_id=spec.id,
                        merge_sha=spec.merge_commit_sha,
                        bullets=bullets,
                        minimum=self.config.run.handoff_bullets_min,
                        maximum=self.config.run.handoff_bullets_max,
                    )
                    journal.append(
                        "handoff-appended",
                        {"mergeCommitSha": spec.merge_commit_sha, "reconciled": True},
                        spec_id=spec.id,
                    )
                    break

    def _terminal_exit_code(self, state: RunState) -> int:
        if state.run_status == "halted":
            return 6
        if any(spec.status in {"failed", "blocked"} for spec in state.specs):
            return 4
        if state.run_status == "completed":
            return 0
        if state.run_status == "failed":
            return 5
        return 0

    @staticmethod
    def _read_text(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""


def load_runner(repo_root: str | Path, config_path: str | Path | None = None) -> Runner:
    root = Path(repo_root).resolve()
    config = load_config(config_path, repo_root=root)
    return Runner(repo_root=root, config=config)


__all__ = ["RunResult", "Runner", "generate_run_id", "load_runner", "make_provider"]
