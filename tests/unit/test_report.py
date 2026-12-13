from __future__ import annotations

import json
from pathlib import Path

from dag.artifacts import RunPaths
from dag.models.report import FinalGateReport
from dag.models.run_state import RunState, SpecNode
from dag.report import build_report, render_markdown, write_report

SHA = "a" * 40


def state() -> RunState:
    return RunState(
        run_id="run-report",
        run_status="failed",
        created_at="2026-01-01T00:00:00Z",  # type: ignore[arg-type]
        updated_at="2026-01-01T00:00:00Z",  # type: ignore[arg-type]
        base_commit_sha=SHA,
        base_branch="main",
        integration_branch="integration/run-report",
        integration_head=SHA,
        graph_digest="d" * 64,
        config_digest="c" * 64,
        specs=[
            SpecNode(
                id="good",
                spec_dir="specs/good",
                spec_digest="e" * 64,
                status="done",
                commit_sha=SHA,
                merge_commit_sha=SHA,
            ),
            SpecNode(
                id="bad",
                spec_dir="specs/bad",
                spec_digest="e" * 64,
                status="failed",
                parked_branch="spec/bad",
                blocking_cause="gate failed",
            ),
            SpecNode(
                id="blocked",
                spec_dir="specs/blocked",
                spec_digest="e" * 64,
                status="blocked",
                blocked_by=["bad"],
                blocking_cause="gate failed",
            ),
        ],
    )


def test_report_contains_every_spec_and_omission_reason(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-report")
    paths.ensure()
    report = build_report(
        paths,
        state(),
        final_gate=FinalGateReport(status="omitted", reason="no e2e configured", suite_run=0),
        unresolved_errors=["bad: gate failed"],
    )
    assert {spec.id for spec in report.specs} == {"good", "bad", "blocked"}
    assert report.final_gate.status == "omitted"
    assert report.parked_branches == ["spec/bad"]
    assert "bad" in render_markdown(report)


def test_report_json_is_written_and_reloadable(tmp_path: Path) -> None:
    paths = RunPaths(tmp_path, "run-report")
    report = build_report(
        paths,
        state(),
        final_gate=FinalGateReport(status="omitted", reason="no merged specs", suite_run=0),
    )
    write_report(paths, report)
    payload = json.loads(paths.report_json_path.read_text(encoding="utf-8"))
    assert payload["runId"] == "run-report"
    assert payload["specs"][0]["tier1FixesUsed"] == 0
    assert paths.report_md_path.exists()
