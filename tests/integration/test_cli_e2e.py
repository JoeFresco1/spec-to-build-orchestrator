"""Full local CLI run with a scripted provider and executable product oracle."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixtures.fake_provider import review, task
from tests.fixtures.repos import make_repo, spec_markdown, write_config


@pytest.mark.e2e
def test_cli_delivers_behavior_on_integration_only(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path / "target",
        specs={
            "leave": spec_markdown(
                "Leave", "Remaining days are granted minus used, floored at zero."
            )
        },
    )
    check = [
        sys.executable,
        "-c",
        "from leave import remaining; assert remaining(10,3)==7 and remaining(1,4)==0",
    ]
    write_config(repo.root, e2e=check)
    responses = {
        "spec-planner": {
            "specs": [{"id": "leave", "specDir": "specs/leave", "dependsOn": []}],
            "conventionsMarkdown": "# Use whole days",
        },
        "spec-reviewer": [review("spec-order"), review("spec-coverage")],
        "task-planner": {"tasks": [task("T001") | {"localCheckCmd": check}]},
        "task-reviewer": [review("spec-coverage"), review("task-ordering-testability")],
        "coder": {
            "summary": "Implemented leave",
            "_writes": {
                "leave.py": "def remaining(granted, used):\n    return max(0, granted - used)\n"
            },
        },
        "diff-reviewer": {
            "approved": True,
            "issues": [],
            "antiCheating": {
                "weakenedTests": False,
                "skippedTests": False,
                "typeOrLintBypass": False,
                "mockedCodeUnderTest": False,
            },
        },
    }
    fixture = repo.root / "tests/fixtures/provider_responses.json"
    fixture.parent.mkdir(parents=True)
    fixture.write_text(json.dumps(responses))
    original = repo.git.commit_all("fixture configuration")
    result = subprocess.run(
        [sys.executable, "-m", "dag", "build", "--spec", "specs/leave", "--run-id", "run-leave"],
        cwd=repo.root,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((repo.root / ".dag/runs/run-leave/report.json").read_text(encoding="utf-8"))
    assert report["finalGate"]["status"] == "passed"
    assert repo.git.head("main") == original
    assert repo.git.head() == repo.git.head("integration/run-leave")
    subprocess.run(check, cwd=repo.root, check=True, timeout=10)
