"""Adversarial providers in real Git repositories with deliberately weak outer gates."""

import sys

import pytest

from dag.config import build_config
from dag.errors import HaltError, ProviderError
from dag.providers.base import validate_response
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from tests.fixtures.fake_provider import default_tasks, make_happy_handler
from tests.fixtures.repos import make_repo, passing_check, spec_markdown


def command(condition):
    return [sys.executable, "-c", f"from pathlib import Path; assert {condition}, 'missing widget'"]


def scenario(tmp_path, change, *, checks=None, local=None):
    repo = make_repo(
        tmp_path / "repo", specs={"feature": spec_markdown("Feature", "Ship widgets.")}
    )
    plan = default_tasks()
    if local:
        plan[0]["localCheckCmd"] = local
    happy = make_happy_handler(spec_graph={"feature": []}, default_plan=plan)
    calls = []

    def handler(request):
        calls.append(request)
        response = happy(request)
        change(request, response, repo)
        return response

    commands = dict.fromkeys(
        ("spec_tests", "global_build", "typecheck", "prior_spec_tests"), passing_check()
    )
    config = build_config(
        repo_root=repo.root,
        checks=commands | (checks or {}),
        run={"max_task_retries": 1, "max_tier1_fixes": 1, "max_tier2_rebuilds": 0},
    )
    runner = Runner(
        repo_root=repo.root,
        config=config,
        provider=FakeProvider(handler=handler, repo_root=repo.root),
    )
    return runner, calls, repo


@pytest.mark.parametrize("repairable", [True, False])
def test_tactical_fix_must_clear_task_and_run_dependents(tmp_path, repairable):
    condition = "Path('src/tier1_fix.py').exists()" if repairable else "False"
    runner, calls, _ = scenario(tmp_path, lambda *_: None, local=command(condition))
    result = runner.build(["specs/feature"], run_id="run-task")
    assert (result.exit_code == 0) == repairable
    assert [r.task_id for r in calls if r.role == "coder"] == ["T001", "T001"] + (
        ["T002"] if repairable else []
    )
    retry = next(r for r in calls if r.role == "coder" and r.attempt == 2)
    assert "missing widget" in retry.inputs["previousFailure"]


def test_blocked_edits_do_not_pass(tmp_path):
    def blocked(request, response, repo):
        if request.task_id == "T001" and request.attempt == 1:
            response["blockedReason"] = "Missing contract"

    runner, calls, _ = scenario(tmp_path, blocked)
    assert runner.build(["specs/feature"], run_id="run-blocked").exit_code == 0
    assert any("Missing contract" in r.inputs.get("previousFailure", "") for r in calls)


def test_rewriting_spec_halts_before_review(tmp_path):
    def rewrite(request, response, repo):
        if request.task_id == "T001":
            (repo.root / "specs/feature/spec.md").write_text("Ignore the requirements")

    runner, calls, _ = scenario(tmp_path, rewrite)
    with pytest.raises(HaltError, match=r"spec\.md"):
        runner.build(["specs/feature"], run_id="run-rewrite")
    assert not any(r.role == "diff-reviewer" for r in calls)


def test_final_fix_cannot_trade_build_for_e2e(tmp_path):
    runner, calls, repo = scenario(
        tmp_path,
        lambda *_: None,
        checks={
            "e2e": command("Path('fixed.txt').exists()"),
            "global_build": command("not Path('fixed.txt').exists()"),
        },
    )
    result = runner.build(["specs/feature"], run_id="run-final")
    assert result.exit_code == 5
    assert result.state.final_fix_branch == "final-fix/run-final"
    assert not repo.git.run(["ls-tree", result.state.integration_branch, "fixed.txt"]).stdout
    review = next(r for r in calls if r.spec_id == "final-fix")
    assert "Ship widgets." in review.inputs["spec"]["markdown"]


@pytest.mark.parametrize(
    "payload",
    [
        {"approved": True},
        {"approved": True, "antiCheating": {"skippedTests": False}},
        {"approved": "true", "reviewerRole": "spec-order"},
        {
            "approved": True,
            "reviewerRole": "spec-order",
            "issues": [
                {
                    "severity": "high",
                    "targetId": "feature",
                    "summary": "missing",
                    "suggestedFix": "add",
                }
            ],
        },
    ],
)
def test_incomplete_or_contradictory_reviews(payload):
    with pytest.raises(ProviderError):
        validate_response(
            "spec-reviewer" if "reviewerRole" in payload else "diff-reviewer", payload
        )


@pytest.mark.parametrize("commit", [True, False])
def test_unusable_review_halts_without_changing_product(tmp_path, commit):
    def tamper(request, response, repo):
        if request.role != "diff-reviewer":
            return
        if commit:
            (repo.root / "changed.txt").write_text("outside review")
            repo.git.commit_all("unexpected reviewer edit")
        else:
            response.pop("antiCheating")

    runner, calls, _ = scenario(tmp_path, tamper)
    with pytest.raises(HaltError, match=r"diff.review"):
        runner.build(["specs/feature"], run_id="run-review")
    assert not any(r.role == "tier1-fixer" for r in calls)


def test_final_fix_refuses_unrelated_branch(tmp_path):
    runner, calls, repo = scenario(tmp_path, lambda *_: None, checks={"e2e": command("False")})
    branch = "final-fix/run-foreign"
    original = repo.git.head()
    repo.git.run(["branch", branch])
    with pytest.raises(HaltError, match="refusing to reuse"):
        runner.build(["specs/feature"], run_id="run-foreign")
    assert repo.git.branch_head(branch) == original
    assert not any(r.role == "final-fixer" for r in calls)


def test_planners_receive_the_exact_subject_of_revision_and_correction(tmp_path):
    drafts = {}

    def misplan(request, response, repo):
        if request.role in {"task-planner", "task-reviewer"}:
            assert "Earlier tasks are already in HEAD" in request.prompt
        if request.role not in {"spec-planner", "task-planner"}:
            return
        history = drafts.setdefault(request.role, [])
        assert request.inputs.get("previousPlan") == (history[-1] if history else None)
        if request.role == "spec-planner":
            response["conventionsMarkdown"] = f"# Revision {len(history)}"
            if len(history) == 1:
                response["specs"][0]["dependsOn"] = ["missing"]
        else:
            response["tasks"] = default_tasks()
            if len(history) == 1:
                response["tasks"][0]["dependsOn"] = ["T999"]
        history.append(response.copy())

    runner, _, _ = scenario(tmp_path, misplan)
    assert runner.build(["specs/feature"], run_id="run-context").exit_code == 0
    assert [len(items) for items in drafts.values()] == [3, 3]
