"""Opt-in live OpenCode plan-only smoke test.

This test is deliberately excluded from the deterministic suite. It requires a
real OpenCode installation and model access, and it makes four live model calls
(planner, two reviewers, planner revision). Run it explicitly:

    DAG_LIVE_OPENCODE=1 python -m pytest tests/integration/test_live_opencode_plan_only.py -q

The model is taken from ``DAG_OPENCODE_MODEL`` (default in ``dag.config`` is
``opencode-go/deepseek-v4.1-flash``) and the binary from ``DAG_OPENCODE_BIN``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from dag.config import build_config
from dag.runner import Runner
from tests.fixtures.repos import make_repo, passing_check, spec_markdown

pytestmark = pytest.mark.live


@pytest.mark.skipif(
    os.environ.get("DAG_LIVE_OPENCODE") != "1",
    reason="set DAG_LIVE_OPENCODE=1 to run the real OpenCode smoke test",
)
@pytest.mark.timeout(900)
def test_live_opencode_plan_only_in_temporary_repo(tmp_path: Path) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={
            "001-live-smoke": spec_markdown(
                "Live OpenCode smoke",
                "Plan a tiny feature without modifying the repository.",
            )
        },
    )
    check = passing_check()
    config = build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        provider={"kind": "opencode"},
        repo_root=fixture.root,
        timeouts={
            "model_idle_seconds": 120,
            "model_wall_seconds": 600,
            "worker_idle_seconds": 120,
            "worker_wall_seconds": 600,
            "check_seconds": 60,
            "e2e_seconds": 60,
            "terminate_grace_seconds": 5,
            "terminate_confirm_seconds": 5,
        },
    )
    runner = Runner(repo_root=fixture.root, config=config)
    result = runner.build(["specs/001-live-smoke"], run_id="run-live-smoke", plan_only=True)

    assert result.exit_code == 0
    assert result.state.run_status == "planned"
    assert [spec.id for spec in result.state.specs] == ["001-live-smoke"]
    assert result.graph is not None
    assert result.graph["specs"][0]["id"] == "001-live-smoke"
    assert result.conventions is not None and result.conventions.strip()
    assert not fixture.git.branch_exists("integration/run-live-smoke")
    assert not fixture.git.branch_exists("spec/001-live-smoke")

    reviews = list((result.paths.evidence_dir / "reviews").glob("*.json"))
    roles = {
        json.loads(path.read_text(encoding="utf-8"))["reviewerRole"] for path in reviews
    }
    assert roles == {"spec-order", "spec-coverage"}
    state = json.loads(result.paths.state_path.read_text(encoding="utf-8"))
    assert state["runStatus"] == "planned"
    assert state["integrationHead"] == result.state.base_commit_sha
