import sys
from pathlib import Path

import pytest

from dag.config import build_config
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from tests.fixtures.fake_provider import make_happy_handler, task
from tests.fixtures.repos import make_repo, spec_markdown
from tests.integration.test_repair_and_containment import Injected, failpoint

CHECK = [sys.executable, "-m", "unittest"]
TEST = """import unittest
from snapshot import forward
class Contract(unittest.TestCase):
    def test_original(self):
        data = {"score": 2}
        self.assertIs(forward(data), data)
"""


@pytest.mark.parametrize("case", ["correct", "copy", "missing", "task", "pytest"])
def test_rebuild_replays_original_assertion_after_resume(tmp_path: Path, case: str) -> None:
    repo = make_repo(tmp_path / "repo", specs={"one": spec_markdown("One")})
    local = CHECK if case == "task" else [sys.executable, "-m", "compileall", "-q", "."]
    plan = [
        task("implement") | {"localCheckCmd": local},
        task("verify", kind="verify", depends_on=["implement"]) | {"localCheckCmd": CHECK},
    ]
    if case != "task":
        plan = plan[:1]
    happy = make_happy_handler(spec_graph={"one": []}, default_plan=plan)
    calls = []

    def handler(req):
        calls.append(req)
        if req.role != "coder":
            return happy(req)
        assert req.task_id == "implement"
        rebuilt = any(r.role == "postmortem" for r in calls)
        test = TEST.replace("assertIs", "assertEqual") if rebuilt else TEST
        body = "data" if rebuilt and case == "correct" else "dict(data)"
        (repo.root / "snapshot.py").write_text(f"def forward(data): return {body}\n")
        (repo.root / "test_original.py").write_text(test)
        return dict(
            schemaVersion=1,
            summary="build",
            changedFiles=["snapshot.py", "test_original.py"],
            testsRun=[],
            blockedReason=None,
        )

    provider = FakeProvider(handler=handler, repo_root=repo.root)
    suite = [sys.executable, "-m", "pytest", "-q"] if case == "pytest" else CHECK
    cfg = build_config(
        repo_root=repo.root,
        checks=dict(global_build=local, typecheck=local, spec_tests=suite, prior_spec_tests=suite),
        run=dict(max_task_retries=0, max_tier1_fixes=0, max_tier2_rebuilds=1),
    )
    runner = Runner(
        repo_root=repo.root, config=cfg, provider=provider, failpoint=failpoint("after-tier2-reset")
    )
    with pytest.raises(Injected):
        runner.build(["specs/one"], run_id="run-regression")
    artifacts = repo.root / ".dag/runs/run-regression/specs/one/regressions"
    (saved,) = artifacts.iterdir()
    assert saved.read_text() == TEST
    if case == "missing":
        saved.unlink()
    result = Runner(repo_root=repo.root, config=cfg, provider=provider).resume("run-regression")
    assert result.state.spec("one").tier2_rebuilds_used == 1
    assert result.exit_code == (0 if case == "correct" else 4)
    assert bool(result.state.spec("one").merge_commit_sha) == (case == "correct")
    assert sum(r.role == "coder" for r in calls) == 2
    assert sum(r.role == "diff-reviewer" for r in calls) == int(case == "correct")
    if case == "correct":
        assert "assertEqual" in (repo.root / "test_original.py").read_text()
