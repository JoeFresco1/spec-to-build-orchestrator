"""Pre-fix probe: reproduce the missing-identity commit escape in a real temp repo."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from tests.fixtures.fake_provider import make_happy_handler
from tests.fixtures.repos import make_repo, passing_check, spec_markdown

from dag.artifacts import RunPaths
from dag.config import build_config
from dag.errors import DagError
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="dag-commit-probe-"))
    try:
        fixture = make_repo(root / "repo", specs={"001-alpha": spec_markdown("Alpha")})
        empty_global = root / "empty-global.gitconfig"
        empty_system = root / "empty-system.gitconfig"
        empty_global.write_text("", encoding="utf-8")
        empty_system.write_text("", encoding="utf-8")
        os.environ["GIT_CONFIG_GLOBAL"] = str(empty_global)
        os.environ["GIT_CONFIG_SYSTEM"] = str(empty_system)
        os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
        for name in (
            "GIT_AUTHOR_NAME",
            "GIT_AUTHOR_EMAIL",
            "GIT_COMMITTER_NAME",
            "GIT_COMMITTER_EMAIL",
            "EMAIL",
        ):
            os.environ.pop(name, None)
        fixture.git.run(["config", "--local", "user.useConfigOnly", "true"])
        for key in ("user.name", "user.email"):
            fixture.git.run(["config", "--local", "--unset", key], check=False)

        check = passing_check()
        config = build_config(
            checks={
                "global_build": check,
                "typecheck": check,
                "spec_tests": check,
                "prior_spec_tests": check,
            },
            repo_root=fixture.root,
        )
        provider = FakeProvider(
            handler=make_happy_handler(spec_graph={"001-alpha": []}), repo_root=fixture.root
        )
        run_id = "run-red-probe"
        raised = None
        try:
            Runner(repo_root=fixture.root, config=config, provider=provider).build(
                ["specs/001-alpha"], run_id=run_id
            )
        except DagError as exc:
            raised = f"{type(exc).__name__} code={exc.code} exit={exc.exit_code}: {exc}"
        paths = RunPaths(fixture.root, run_id)
        state = read_state(paths)
        attempts = paths.spec_paths("001-alpha").attempts_path.read_text(encoding="utf-8")
        last = json.loads([line for line in attempts.splitlines() if line.strip()][-1])
        staged = fixture.git.run(["diff", "--cached", "--name-only"]).stdout.splitlines()
        print("RAISED:", raised)
        print("RUN_STATUS:", state.run_status)
        print("HALT_REASON:", state.halt_reason)
        print("REPORT_EXISTS:", paths.report_json_path.exists())
        print("ATTEMPT_OUTCOME:", last.get("outcome"))
        print("ATTEMPT_ENDED_AT:", last.get("endedAt"))
        print("STAGED:", staged)
        print("BRANCH:", fixture.git.current_branch())
        print("HEAD:", fixture.git.head())
        print("SPEC_STATUS:", state.spec("001-alpha").status)
        print("TIER1:", state.spec("001-alpha").tier1_fixes_used)
        print("TIER2:", state.spec("001-alpha").tier2_rebuilds_used)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
