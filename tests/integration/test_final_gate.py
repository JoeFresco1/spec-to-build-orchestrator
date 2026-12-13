from __future__ import annotations

import sys
from pathlib import Path

from dag.config import build_config
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from tests.fixtures.fake_provider import make_happy_handler
from tests.fixtures.repos import make_repo, passing_check, spec_markdown


def config(root: Path, e2e: list[str] | None):
    check = passing_check()
    return build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
            "e2e": e2e,
        },
        repo_root=root,
    )


def build(tmp_path: Path, e2e: list[str] | None, run_id: str):
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}),
        repo_root=fixture.root,
    )
    result = Runner(repo_root=fixture.root, config=config(fixture.root, e2e), provider=provider).build(
        ["specs/001-alpha"], run_id=run_id
    )
    return fixture, result


def test_final_gate_passes_first_run(tmp_path: Path) -> None:
    _fixture, result = build(tmp_path, passing_check(), "run-final-pass")
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.final_gate.status == "passed"
    assert result.report.final_gate.suite_run == 1
    assert result.report.final_gate.fix_used == 0


def test_final_gate_fails_once_then_passes(tmp_path: Path) -> None:
    script = (
        "from pathlib import Path;"
        "p=Path('.dag/runs/e2e_count');"
        "p.parent.mkdir(parents=True,exist_ok=True);"
        "n=int(p.read_text())+1 if p.exists() else 1;"
        "p.write_text(str(n));"
        "raise SystemExit(0 if n > 1 else 1)"
    )
    _fixture, result = build(tmp_path, [sys.executable, "-c", script], "run-final-rerun")
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.final_gate.status == "passed"
    assert result.report.final_gate.suite_run == 2
    assert result.report.final_gate.fix_used == 0


def test_final_fix_is_reviewed_and_merged(tmp_path: Path) -> None:
    e2e = [
        sys.executable,
        "-c",
        "from pathlib import Path; raise SystemExit(0 if Path('fixed.txt').exists() else 1)",
    ]
    fixture, result = build(tmp_path, e2e, "run-final-fix")
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.final_gate.status == "passed"
    assert result.report.final_gate.fix_used == 1
    assert (fixture.root / "fixed.txt").exists()
    assert fixture.git.run(["show", "integration/run-final-fix:fixed.txt"]).stdout == "fixed"


def test_final_gate_failure_retains_fix_branch_and_exit_five(tmp_path: Path) -> None:
    e2e = [sys.executable, "-c", "raise SystemExit(1)"]
    fixture, result = build(tmp_path, e2e, "run-final-fail")
    assert result.exit_code == 5
    assert result.report is not None
    assert result.report.final_gate.status == "failed"
    assert result.report.final_gate.fix_used == 1
    assert fixture.git.branch_exists("final-fix/run-final-fail")
    assert "final-fix/run-final-fail" in result.report.parked_branches
    resumed = Runner(
        repo_root=fixture.root, config=config(fixture.root, e2e), provider=FakeProvider(handler=make_happy_handler(spec_graph={"001-alpha": []}), repo_root=fixture.root)
    ).resume("run-final-fail")
    assert resumed.exit_code == 5


def test_final_gate_omitted_without_e2e(tmp_path: Path) -> None:
    _fixture, result = build(tmp_path, None, "run-final-omit")
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.final_gate.status == "omitted"
    assert "not configured" in (result.report.final_gate.reason or "")
