"""Integration merge, conflict abort, handoff append, and parking."""

from __future__ import annotations

import os
from pathlib import Path

from dag.errors import GitError
from dag.git.repo import GitRepo, MergeConflict


def merge_spec(
    repo: GitRepo,
    *,
    spec_branch: str,
    integration_branch: str,
    integration_head: str,
    message: str,
) -> str:
    if not repo.branch_exists(spec_branch):
        raise GitError(f"spec branch missing: {spec_branch}")
    repo.checkout_integration_verified(integration_branch, integration_head)
    merge_sha = repo.merge_no_ff(spec_branch, message)
    if not repo.is_ancestor(integration_head, merge_sha):
        raise GitError("merge commit does not descend from the recorded integration head")
    return merge_sha


def handoff_marker(spec_id: str, merge_sha: str) -> str:
    return f"<!-- spec: {spec_id} merge: {merge_sha} -->"


def append_handoff(
    path: Path,
    *,
    spec_id: str,
    merge_sha: str,
    bullets: list[str],
    minimum: int = 4,
    maximum: int = 6,
) -> bool:
    """Append a handoff entry exactly once. Returns True when written."""
    marker = handoff_marker(spec_id, merge_sha)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if marker in existing:
        return False
    if not minimum <= len(bullets) <= maximum:
        raise ValueError(f"handoff requires {minimum}-{maximum} bullets, got {len(bullets)}")
    clean = [bullet.strip() for bullet in bullets]
    if any(not bullet for bullet in clean):
        raise ValueError("handoff bullets may not be empty")
    entry = marker + "\n" + "\n".join(f"- {bullet}" for bullet in clean) + "\n\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(entry)
        handle.flush()
        os.fsync(handle.fileno())
    return True


def park_failed_branch(repo: GitRepo, branch: str) -> str:
    if not repo.branch_exists(branch):
        raise GitError(f"cannot park missing branch: {branch}")
    return branch


__all__ = [
    "MergeConflict",
    "append_handoff",
    "handoff_marker",
    "merge_spec",
    "park_failed_branch",
]
