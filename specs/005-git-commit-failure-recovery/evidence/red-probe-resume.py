"""Pre-fix probe: show that resume is blocked after a missing-identity commit failure."""

from __future__ import annotations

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
    root = Path(tempfile.mkdtemp(prefix="dag-commit-resume-probe-"))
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
        run_id = "run-red-resume-probe"
        try:
            Runner(repo_root=fixture.root, config=config, provider=provider).build(
                ["specs/001-alpha"], run_id=run_id
            )
        except DagError as exc:
            print("BUILD_ERROR:", type(exc).__name__, exc.code)

        fixture.git.run(["config", "--local", "--unset", "user.useConfigOnly"])
        fixture.git.run(["config", "--local", "user.name", "Recovered Identity"])
        fixture.git.run(["config", "--local", "user.email", "recovered@example.invalid"])

        calls_before = len(provider.calls)
        try:
            result = Runner(
                repo_root=fixture.root, config=config, provider=provider
            ).resume(run_id, acknowledge_worker_stopped=True)
            print("RESUME_RESULT:", result.exit_code, result.state.run_status)
        except DagError as exc:
            print("RESUME_ERROR:", type(exc).__name__, exc.code, str(exc))
        paths = RunPaths(fixture.root, run_id)
        state = read_state(paths)
        print("RESUME_RUN_STATUS:", state.run_status)
        print("RESUME_HALT_REASON:", state.halt_reason)
        print("REPORT_EXISTS_AFTER_RESUME:", paths.report_json_path.exists())
        print("NEW_PROVIDER_CALLS:", len(provider.calls) - calls_before)
        staged = fixture.git.run(["diff", "--cached", "--name-only"]).stdout.splitlines()
        print("STAGED_AFTER_RESUME:", staged)
        print("LOG:", fixture.git.run(["log", "--format=%s", "spec/001-alpha"]).stdout.splitlines())
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
