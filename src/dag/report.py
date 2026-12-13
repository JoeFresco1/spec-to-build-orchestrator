"""Final Markdown and JSON report writing."""

from __future__ import annotations

from pathlib import Path

from dag.artifacts import RunPaths
from dag.models.base import utcnow
from dag.models.check import CheckResult
from dag.models.report import (
    FinalGateReport,
    FinalReport,
    ReportArtifacts,
    SpecReport,
)
from dag.models.run_state import RunState
from dag.state.store import write_json_atomic, write_text_atomic


def _task_count(paths: RunPaths, spec_id: str) -> int:
    plan_path = paths.spec_paths(spec_id).task_plan_path
    if not plan_path.exists():
        return 0
    try:
        import json

        payload = json.loads(plan_path.read_text(encoding="utf-8"))
        tasks = payload.get("tasks", [])
        return len(tasks) if isinstance(tasks, list) else 0
    except (OSError, ValueError):
        return 0


def build_report(
    paths: RunPaths,
    state: RunState,
    *,
    checks: list[CheckResult] | None = None,
    final_gate: FinalGateReport | None = None,
    unresolved_errors: list[str] | None = None,
    finished_at: object | None = None,
) -> FinalReport:
    specs = [
        SpecReport(
            id=spec.id,
            status=spec.status,
            commit_sha=spec.commit_sha,
            merge_commit_sha=spec.merge_commit_sha,
            parked_branch=spec.parked_branch,
            blocked_by=list(spec.blocked_by),
            blocking_cause=spec.blocking_cause,
            tier1_fixes_used=spec.tier1_fixes_used,
            tier2_rebuilds_used=spec.tier2_rebuilds_used,
            task_count=_task_count(paths, spec.id),
        )
        for spec in state.specs
    ]
    parked = sorted({spec.parked_branch for spec in state.specs if spec.parked_branch})
    if state.final_fix_branch:
        parked.append(state.final_fix_branch)
        parked = sorted(set(parked))
    postmortems: list[str] = []
    if paths.postmortems_dir.exists():
        postmortems = sorted(
            paths.rel(path) for path in paths.postmortems_dir.glob("*.md") if path.is_file()
        )
    artifacts = ReportArtifacts(
        run_dir=paths.rel(paths.run_dir),
        state_path=paths.rel(paths.state_path),
        journal_path=paths.rel(paths.journal_path),
        config_path=paths.rel(paths.effective_config_path),
        conventions_path=paths.rel(paths.conventions_path),
        handoff_path=paths.rel(paths.handoff_path),
        logs_dir=paths.rel(paths.logs_dir),
        report_path=paths.rel(paths.report_md_path),
    )
    now = utcnow()
    report = FinalReport(
        run_id=state.run_id,
        run_status=state.run_status,
        created_at=state.created_at,
        finished_at=now,
        base_commit_sha=state.base_commit_sha,
        integration_head=state.integration_head,
        integration_branch=state.integration_branch,
        specs=specs,
        checks=checks or [],
        final_gate=final_gate
        or FinalGateReport(status="omitted", reason="final gate not evaluated"),
        parked_branches=list(parked),
        post_mortems=postmortems,
        unresolved_errors=unresolved_errors or [],
        effective_config_digest=state.config_digest,
        artifacts=artifacts,
    )
    return report


def write_report(paths: RunPaths, report: FinalReport) -> None:
    paths.ensure()
    write_json_atomic(
        paths.report_json_path,
        report.model_dump(by_alias=True, mode="json", exclude_none=True),
    )
    write_text_atomic(paths.report_md_path, render_markdown(report))


def render_markdown(report: FinalReport) -> str:
    lines: list[str] = [
        f"# Run report: {report.run_id}",
        "",
        f"- Status: `{report.run_status}`",
        f"- Integration branch: `{report.integration_branch}`",
        f"- Base commit: `{report.base_commit_sha}`",
        f"- Integration head: `{report.integration_head}`",
        f"- Final gate: `{report.final_gate.status}`",
    ]
    if report.final_gate.reason:
        lines.append(f"- Final gate reason: {report.final_gate.reason}")
    lines.extend(["", "## Specs", "", "| Spec | Status | Merge | Parked | Fixes |", "|---|---|---|---|---|"])
    for spec in report.specs:
        lines.append(
            f"| {spec.id} | {spec.status} | {spec.merge_commit_sha or '-'} | "
            f"{spec.parked_branch or '-'} | {spec.tier1_fixes_used}/{spec.tier2_rebuilds_used} |"
        )
    if report.parked_branches:
        lines.extend(["", "## Parked branches", ""])
        lines.extend(f"- `{branch}`" for branch in report.parked_branches)
    if report.post_mortems:
        lines.extend(["", "## Post-mortems", ""])
        lines.extend(f"- {path}" for path in report.post_mortems)
    if report.checks:
        lines.extend(["", "## Checks", "", "| Kind | Spec | Outcome | Exit |", "|---|---|---|---|"])
        for check in report.checks:
            lines.append(
                f"| {check.kind} | {check.spec_id or '-'} | {check.outcome} | "
                f"{check.exit_code if check.exit_code is not None else '-'} |"
            )
    if report.unresolved_errors:
        lines.extend(["", "## Unresolved errors", ""])
        lines.extend(f"- {error}" for error in report.unresolved_errors)
    lines.extend(["", "## Artifacts", ""])
    lines.append(f"- Run directory: `{report.artifacts.run_dir}`")
    lines.append(f"- State: `{report.artifacts.state_path}`")
    lines.append(f"- Journal: `{report.artifacts.journal_path}`")
    lines.append(f"- Handoff: `{report.artifacts.handoff_path}`")
    lines.append(f"- Logs: `{report.artifacts.logs_dir}`")
    lines.append("")
    return "\n".join(lines)


def load_report(paths: RunPaths) -> FinalReport:
    import json

    payload = json.loads(Path(paths.report_json_path).read_text(encoding="utf-8"))
    return FinalReport.model_validate(payload)
