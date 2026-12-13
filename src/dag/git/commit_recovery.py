"""Proof-based recovery of a retained tree after a failed commit.

Task commits and Tier 1 fixer commits both keep the staged tree when ``git commit``
fails. Recovery must never guess: it commits only when the recorded branch, start
head, staged digest, and clean worktree exactly match the retained evidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from dag.errors import GitCommitError
from dag.git.repo import GitRepo
from dag.models.base import digest_text


@dataclass(frozen=True)
class RetainedCommitEvidence:
    """Recorded facts that prove a retained tree is the failed attempt's tree."""

    subject: str
    start_head: str
    diff_digest: str


@dataclass(frozen=True)
class RecoveredCommit:
    """A retained tree that is now committed, or was already committed by a human."""

    commit_sha: str
    external: bool


def commit_retained_tree(
    repo: GitRepo,
    *,
    evidence: RetainedCommitEvidence,
    expected_branch: str,
    commit_message: str,
) -> RecoveredCommit:
    """Commit the retained tree only when every recorded proof still holds.

    Any mismatch raises ``COMMIT_AMBIGUOUS``. This function never resets, cleans,
    checks out, or commits on an ambiguous path.
    """
    subject = evidence.subject
    current_head = repo.head()
    if repo.current_branch() != expected_branch:
        raise GitCommitError(
            f"the checked-out branch for {subject} is {repo.current_branch()!r}, not "
            f"{expected_branch!r}; inspect and resolve manually, then resume",
            known=False,
            head=current_head,
        )
    if repo.run(["diff", "--name-only"], check=False).stdout.strip():
        raise GitCommitError(
            f"the working tree has unstaged changes relative to the retained commit for "
            f"{subject}; inspect and resolve manually, then resume",
            known=False,
            head=current_head,
        )
    if any(line.startswith("?? ") for line in repo.status_porcelain()):
        raise GitCommitError(
            f"untracked files appeared since the failed commit for {subject}; "
            "inspect and resolve manually, then resume",
            known=False,
            head=current_head,
        )
    if current_head != evidence.start_head:
        # A human may have committed the retained tree manually. Accept that only
        # when the new commit sits directly on the recorded start head and its
        # committed diff is byte-identical to the recorded evidence.
        if repo.has_staged_changes(current_head):
            raise GitCommitError(
                f"the branch has staged changes on top of HEAD for {subject}; "
                "inspect and resolve manually, then resume",
                known=False,
                head=current_head,
            )
        if repo.parents(current_head) != [evidence.start_head]:
            raise GitCommitError(
                f"HEAD for {subject} is not a single commit on top of the recorded start "
                "head; inspect the history and resolve manually, then resume",
                known=False,
                head=current_head,
            )
        committed = repo.diff_between(evidence.start_head, current_head)
        if digest_text(committed) != evidence.diff_digest:
            raise GitCommitError(
                f"HEAD moved since the failed commit for {subject} and the committed diff "
                "does not match the recorded evidence; inspect and resolve manually, then resume",
                known=False,
                head=current_head,
            )
        return RecoveredCommit(commit_sha=current_head, external=True)
    staged = repo.staged_diff(evidence.start_head)
    if digest_text(staged) != evidence.diff_digest:
        raise GitCommitError(
            f"the staged diff for {subject} no longer matches the recorded commit evidence; "
            "inspect and resolve manually, then resume",
            known=False,
            head=current_head,
        )
    commit_sha = repo.commit_all(commit_message)
    return RecoveredCommit(commit_sha=commit_sha, external=False)


__all__ = ["RecoveredCommit", "RetainedCommitEvidence", "commit_retained_tree"]
