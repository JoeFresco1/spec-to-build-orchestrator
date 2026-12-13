from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.models.check import CheckOutcome, CheckResult
from dag.models.run_state import SpecNode
from dag.planning.task_plan import plan_task_graph
from dag.providers.base import ProviderRequest
from dag.providers.fake import FakeProvider
from dag.repair.postmortem import generate_postmortem
from tests.fixtures.fake_provider import default_tasks, review
from tests.fixtures.repos import make_repo, spec_markdown

CHECK = ["python", "-c", "pass"]


def spec(spec_id: str = "001") -> SpecNode:
    return SpecNode(id=spec_id, spec_dir=f"specs/{spec_id}", spec_digest="d" * 64)


def config(root: Path):
    return build_config(
        checks={
            "global_build": CHECK,
            "typecheck": CHECK,
            "spec_tests": CHECK,
            "prior_spec_tests": CHECK,
        },
        repo_root=root,
    )


def write_check(
    paths: RunPaths,
    *,
    check_id: str,
    outcome: CheckOutcome,
    started: datetime,
    stdout: str,
    stderr: str = "",
) -> None:
    check_dir = paths.spec_paths("001").checks_dir / check_id
    check_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = check_dir / "stdout.log"
    stderr_path = check_dir / "stderr.log"
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    result = CheckResult(
        check_id=check_id,
        kind="task-local",
        spec_id="001",
        task_id="T001",
        argv=["python", "-m", "unittest", "test_identity"],
        cwd=".",
        started_at=started,
        ended_at=started + timedelta(seconds=1),
        exit_code=0 if outcome == "passed" else 1,
        outcome=outcome,
        duration_ms=1000,
        stdout_path=paths.rel(stdout_path),
        stderr_path=paths.rel(stderr_path),
    )
    (check_dir / "result.json").write_text(
        result.model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8"
    )


def test_postmortem_builds_chronological_bounded_attempt_evidence(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    paths = RunPaths(fixture.root, "run-evidence")
    start = datetime(2026, 1, 1, tzinfo=UTC)
    write_check(
        paths,
        check_id="check-1",
        outcome="failed",
        started=start,
        stdout="EARLY-MARKER\n" + ("x" * 5000) + "\nAssertionError: identity mismatch\n",
        stderr="FAILED (failures=1)\n",
    )
    write_check(
        paths,
        check_id="check-2",
        outcome="passed",
        started=start + timedelta(minutes=1),
        stdout="Ran 1 test\nOK\n",
    )

    requests: list[ProviderRequest] = []

    def handler(request: ProviderRequest) -> dict[str, Any]:
        requests.append(request)
        return {
            "schemaVersion": 1,
            "rootCause": "The rebuild replaced the failing assertion.",
            "constraints": ["Keep the retained identity assertion."],
            "markdown": "# Post-mortem\n\nEvidence retained.\n",
        }

    result = generate_postmortem(
        repo=fixture.git,
        paths=paths,
        provider=FakeProvider(handler=handler),
        run_id="run-evidence",
        spec=spec(),
        diff="",
        failure_logs="",
        attempt_summaries=[],
    )

    assert "Keep the retained identity assertion." in result.path.read_text()
    summaries = requests[0].inputs["attemptSummaries"]
    assert isinstance(summaries, list) and len(summaries) == 2
    assert "[failed]" in summaries[0] and "identity mismatch" in summaries[0]
    assert "EARLY-MARKER" not in summaries[0]
    assert len(summaries[0]) < 2500
    assert "FAILED (failures=1)" in summaries[0]
    assert "[passed]" in summaries[1] and "Ran 1 test" in summaries[1]
    assert "inconclusive" in requests[0].prompt


def test_planner_and_review_prompts_state_validation_limits(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    paths = RunPaths(fixture.root, "run-limits")
    prompts: list[str] = []
    plans = [
        {"schemaVersion": 1, "tasks": default_tasks()},
        {
            "schemaVersion": 1,
            "tasks": [{**default_tasks()[0], "acceptanceCriteria": []}],
        },
        {"schemaVersion": 1, "tasks": default_tasks()},
    ]

    def handler(request: ProviderRequest) -> dict[str, Any]:
        if request.role == "task-planner":
            prompts.append(request.prompt)
            return plans[len(prompts) - 1]
        if request.role == "task-reviewer":
            return review(str(request.inputs["reviewerRole"]))
        raise AssertionError(request.role)

    plan_task_graph(
        repo=fixture.git,
        paths=paths,
        spec=spec(),
        provider=FakeProvider(handler=handler),
        config=config(fixture.root),
        run_id="run-limits",
        conventions="",
        handoff="",
    )

    assert len(prompts) == 3
    for prompt in prompts:
        for limit in ("1-60 tasks", "1-200", "1-4000", "1-10", "localCheckCmd"):
            assert limit in prompt
