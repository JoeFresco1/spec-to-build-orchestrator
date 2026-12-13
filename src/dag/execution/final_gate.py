"""Final E2E gate with one rerun and one bounded, reviewed final fix."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from dag.artifacts import RunPaths
from dag.config import Config
from dag.errors import GitError, ProviderError
from dag.execution.gate import run_gate_pass
from dag.git.branches import discard_branch
from dag.git.merge import merge_spec
from dag.git.repo import GitRepo
from dag.models.base import digest_text
from dag.models.check import CheckResult
from dag.models.report import FinalGateReport
from dag.models.run_state import RunState, SpecNode
from dag.process.checks import run_check
from dag.providers.base import FixerResponse, Provider, ProviderRequest, validate_response
from dag.review.diff_review import check_selected_specs, run_diff_review
from dag.state.journal import Journal
from dag.state.store import save_state


@dataclass
class FinalGateOutcome:
    report: FinalGateReport
    checks: list[CheckResult] = field(default_factory=list)
    unresolved_errors: list[str] = field(default_factory=list)


def _e2e_check(
    *,
    paths: RunPaths,
    repo: GitRepo,
    config: Config,
    journal: Journal,
    suite_run: int,
) -> CheckResult:
    argv = config.checks.e2e
    result = run_check(
        paths=paths,
        kind="e2e",
        argv=argv,
        cwd=repo.root,
        repo_root=repo.root,
        timeout_seconds=config.timeouts.e2e_seconds,
        gate_run=None,
        grace_seconds=config.timeouts.terminate_grace_seconds,
        confirm_seconds=config.timeouts.terminate_confirm_seconds,
    )
    journal.append(
        "check-recorded",
        {
            "checkId": result.check_id,
            "kind": "e2e",
            "suiteRun": suite_run,
            "outcome": result.outcome,
            "exitCode": result.exit_code,
        },
    )
    return result


def _merged_count(state: RunState) -> int:
    return sum(1 for spec in state.specs if spec.status == "done")


def run_final_gate(
    *,
    repo: GitRepo,
    paths: RunPaths,
    state: RunState,
    config: Config,
    provider: Provider,
    run_id: str,
    journal: Journal,
    conventions: str,
) -> FinalGateOutcome:
    if _merged_count(state) == 0:
        return FinalGateOutcome(
            report=FinalGateReport(
                status="omitted", reason="no spec merged; final E2E was not run", suite_run=0
            )
        )
    if config.checks.e2e is None:
        return FinalGateOutcome(
            report=FinalGateReport(
                status="omitted", reason="e2e check is not configured", suite_run=0
            )
        )
    repo.checkout_integration_verified(state.integration_branch, state.integration_head)
    check_selected_specs(repo, state)
    checks: list[CheckResult] = []
    first = _e2e_check(paths=paths, repo=repo, config=config, journal=journal, suite_run=1)
    checks.append(first)
    if first.outcome == "passed":
        return FinalGateOutcome(
            report=FinalGateReport(
                status="passed", reason=None, suite_run=1, fix_used=state.final_e2e_fix_used
            ),
            checks=checks,
        )
    second = _e2e_check(paths=paths, repo=repo, config=config, journal=journal, suite_run=2)
    checks.append(second)
    if second.outcome == "passed":
        return FinalGateOutcome(
            report=FinalGateReport(
                status="passed", reason=None, suite_run=2, fix_used=state.final_e2e_fix_used
            ),
            checks=checks,
        )
    if state.final_e2e_fix_used >= 1:
        return FinalGateOutcome(
            report=FinalGateReport(
                status="failed",
                reason="E2E failed twice and the final fix budget is exhausted",
                suite_run=2,
                fix_used=state.final_e2e_fix_used,
            ),
            checks=checks,
            unresolved_errors=["final E2E failed after the one permitted fix"],
        )
    branch = f"final-fix/{run_id}"
    if repo.branch_exists(branch):
        raise GitError(f"refusing to reuse existing branch {branch}")
    state.final_e2e_fix_used = 1
    state.touch()
    save_state(paths, state)
    journal.append(
        "budget-reserved",
        {"finalE2eFixUsed": 1, "reservation": "final-fix"},
        op_id=str(uuid.uuid4()),
    )
    base_head = state.integration_head
    state.final_fix_branch = branch
    state.touch()
    save_state(paths, state)
    repo.create_branch(branch, base_head)
    fix_request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="final-fixer",
        run_id=run_id,
        prompt=(
            "The final E2E suite failed twice. Fix the product on this temporary branch without "
            "weakening tests, skipping tests, or bypassing type/lint checks. Return FixerResponse."
        ),
        inputs={
            "failureLogs": f"stdout={second.stdout_path} stderr={second.stderr_path}",
            "diffSummary": repo.diff_range_stat(state.base_commit_sha),
            "handoff": (paths.handoff_path.read_text(encoding="utf-8") if paths.handoff_path.exists() else ""),
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": False, "maxOutputBytes": 1048576},
    )
    try:
        result = provider.invoke(fix_request)
        validated = validate_response("final-fixer", result.payload)
        assert isinstance(validated, FixerResponse)
        repo.stage_all()
        if not repo.has_staged_changes(base_head):
            return FinalGateOutcome(
                report=FinalGateReport(
                    status="failed",
                    reason="final fix produced no changes",
                    suite_run=2,
                    fix_used=1,
                ),
                checks=checks,
                unresolved_errors=["final fix produced no changes"],
            )
        reviewed_head = repo.commit_all(f"final e2e fix for {run_id}")
        pseudo_spec = SpecNode(
            id="final-fix",
            spec_dir=".",
            spec_digest=digest_text(run_id),
            status="running",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        check_selected_specs(repo, state)
        merged = [item for item in state.specs if item.status == "done"]
        review = run_diff_review(
            merged_specs=merged,
            repo=repo,
            paths=paths,
            provider=provider,
            config=config,
            run_id=run_id,
            spec=pseudo_spec,
            conventions=conventions,
            integration_head=base_head,
            journal=journal,
        )
        if not review.approved:
            return FinalGateOutcome(
                report=FinalGateReport(
                    status="failed",
                    reason="final fix diff review rejected the change",
                    suite_run=2,
                    fix_used=1,
                ),
                checks=checks,
                unresolved_errors=[f"final fix review {review.review_id} rejected"],
            )
        seen: set[tuple[str, ...]] = set()
        for item in merged:
            regressions = run_gate_pass(
                paths=paths, repo=repo, config=config, spec=item, journal=journal,
                gate_run=1, seen=seen,
            )
            checks.extend(regressions)
            for check in regressions:
                if check.outcome != "passed":
                    reason = f"final fix failed {item.id} {check.kind} check {check.check_id}"
                    return FinalGateOutcome(
                        report=FinalGateReport(status="failed", reason=reason, suite_run=2, fix_used=1),
                        checks=checks, unresolved_errors=[reason],
                    )
        post_fix = _e2e_check(paths=paths, repo=repo, config=config, journal=journal, suite_run=2)
        checks.append(post_fix)
        if post_fix.outcome != "passed":
            return FinalGateOutcome(
                report=FinalGateReport(
                    status="failed",
                    reason="E2E still failed after the final fix",
                    suite_run=2,
                    fix_used=1,
                ),
                checks=checks,
                unresolved_errors=["final E2E failed after the one permitted fix"],
            )
        if repo.current_branch() != branch or repo.head() != reviewed_head:
            raise GitError("final candidate changed during verification")
        check_selected_specs(repo, state)
        repo.checkout_integration_verified(state.integration_branch, state.integration_head)
        merge_sha = merge_spec(
            repo,
            spec_branch=branch,
            integration_branch=state.integration_branch,
            integration_head=state.integration_head,
            message=f"merge final e2e fix {run_id}",
        )
        state.integration_head = merge_sha
        state.final_fix_branch = None
        state.touch()
        save_state(paths, state)
        journal.append(
            "operation",
            {
                "operationType": "merge-final-fix",
                "state": "applied",
                "expectedIntegrationHead": base_head,
                "postHead": merge_sha,
                "branch": branch,
            },
            op_id=str(uuid.uuid4()),
        )
        discard_branch(repo, branch)
        repo.checkout(state.integration_branch)
        return FinalGateOutcome(
            report=FinalGateReport(
                status="passed", reason=None, suite_run=2, fix_used=1
            ),
            checks=checks,
        )
    except ProviderError as exc:
        return FinalGateOutcome(
            report=FinalGateReport(
                status="failed", reason=f"final fix failed: {exc}", suite_run=2, fix_used=1
            ),
            checks=checks,
            unresolved_errors=[str(exc)],
        )
