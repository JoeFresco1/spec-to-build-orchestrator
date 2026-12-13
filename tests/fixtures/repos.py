"""Temporary Git repository and Spec Kit fixtures."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from dag.git.repo import GitRepo


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout.strip()


@dataclass
class RepoFixture:
    root: Path
    git: GitRepo


def make_repo(
    root: Path,
    *,
    specs: dict[str, str] | None = None,
    files: dict[str, str] | None = None,
    branch: str = "main",
) -> RepoFixture:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-b", branch)
    git(root, "config", "user.name", "DAG Tests")
    git(root, "config", "user.email", "dag-tests@example.invalid")
    git(root, "config", "core.autocrlf", "false")
    (root / ".gitignore").write_text(".dag/runs/\n__pycache__/\n", encoding="utf-8")
    for relative, content in (files or {}).items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    for spec_id, markdown in (specs or {}).items():
        spec_dir = root / "specs" / spec_id
        spec_dir.mkdir(parents=True, exist_ok=True)
        (spec_dir / "spec.md").write_text(markdown, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-m", "initial fixture")
    return RepoFixture(root=root, git=GitRepo(root))


def passing_check() -> list[str]:
    return [sys.executable, "-c", "pass"]


def failing_check() -> list[str]:
    return [sys.executable, "-c", "raise SystemExit(1)"]


def spec_markdown(title: str, requirement: str = "Build the requested feature.") -> str:
    return f"# {title}\n\n## Requirements\n\n- {requirement}\n"


def write_config(root: Path, *, e2e: list[str] | None = None, extra: str = "") -> Path:
    check = passing_check()
    argv = ", ".join(repr(part) for part in check)
    e2e_line = ""
    if e2e is not None:
        e2e_argv = ", ".join(repr(part) for part in e2e)
        e2e_line = f"e2e = [{e2e_argv}]\n"
    path = root / ".dag" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[run]\n"
        "integration_branch_prefix = \"integration\"\n"
        "spec_branch_prefix = \"spec\"\n"
        "max_tier1_fixes = 2\n"
        "max_tier2_rebuilds = 1\n"
        "max_task_retries = 2\n\n"
        "[checks]\n"
        f"global_build = [{argv}]\n"
        f"typecheck = [{argv}]\n"
        f"spec_tests = [{argv}]\n"
        f"prior_spec_tests = [{argv}]\n"
        f"{e2e_line}\n"
        "[timeouts]\n"
        "model_idle_seconds = 30\n"
        "model_wall_seconds = 60\n"
        "worker_idle_seconds = 30\n"
        "worker_wall_seconds = 60\n"
        "check_seconds = 30\n"
        "e2e_seconds = 60\n"
        "terminate_grace_seconds = 1\n"
        "terminate_confirm_seconds = 1\n\n"
        "[provider]\n"
        "kind = \"fake\"\n"
        "fixture = \"tests/fixtures/provider_responses.json\"\n\n"
        f"{extra}",
        encoding="utf-8",
        newline="\n",
    )
    return path
