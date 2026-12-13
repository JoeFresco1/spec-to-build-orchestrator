"""Git command wrapper with clean-tree and HEAD checks."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from dag.errors import GitCommitError, GitError
from dag.models.base import digest_bytes, digest_text

DEFAULT_GIT_TIMEOUT = 120


@dataclass
class GitResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str


class MergeConflict(GitError):
    def __init__(self, message: str, *, paths: list[str] | None = None) -> None:
        super().__init__(message)
        self.paths = paths or []


class GitRepo:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def run(
        self,
        args: Sequence[str],
        *,
        check: bool = True,
        timeout: int = DEFAULT_GIT_TIMEOUT,
    ) -> GitResult:
        argv = ["git", *args]
        try:
            completed = subprocess.run(
                argv,
                cwd=self.root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise GitError("git executable not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git command timed out: {' '.join(argv)}") from exc
        result = GitResult(
            args=list(args),
            returncode=completed.returncode,
            stdout=completed.stdout.strip(),
            stderr=completed.stderr.strip(),
        )
        if check and result.returncode != 0:
            detail = result.stderr or result.stdout or "no output"
            raise GitError(f"git {' '.join(args)} failed: {detail}")
        return result

    def is_repo(self) -> bool:
        result = self.run(["rev-parse", "--git-dir"], check=False)
        return result.returncode == 0

    def current_branch(self) -> str:
        return self.run(["rev-parse", "--abbrev-ref", "HEAD"]).stdout

    def head(self, rev: str = "HEAD") -> str:
        return self.run(["rev-parse", rev]).stdout

    def branch_exists(self, branch: str) -> bool:
        result = self.run(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], check=False)
        return result.returncode == 0

    def branch_head(self, branch: str) -> str:
        if not self.branch_exists(branch):
            raise GitError(f"branch does not exist: {branch}")
        return self.run(["rev-parse", f"refs/heads/{branch}"]).stdout

    def status_porcelain(self) -> list[str]:
        result = self.run(["status", "--porcelain=v1", "--untracked-files=all"])
        return [line for line in result.stdout.splitlines() if line.strip()]

    def dirty_entries(self, *, ignore_prefixes: tuple[str, ...] = (".dag/runs/",)) -> list[str]:
        entries: list[str] = []
        for line in self.status_porcelain():
            path = line[3:].strip()
            if any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in ignore_prefixes):
                continue
            entries.append(line)
        return entries

    def require_clean(self) -> None:
        dirty = self.dirty_entries()
        if dirty:
            preview = "; ".join(dirty[:5])
            raise GitError(f"working tree is not clean: {preview}")

    def checkout(self, branch: str) -> None:
        if not self.branch_exists(branch):
            raise GitError(f"cannot checkout missing branch: {branch}")
        if self.current_branch() == branch:
            return
        self.require_clean()
        self.run(["checkout", branch])

    def create_branch(self, branch: str, start: str) -> None:
        if self.branch_exists(branch):
            raise GitError(f"branch already exists: {branch}")
        self.require_clean()
        self.run(["checkout", "-b", branch, start])

    def ensure_branch(self, branch: str, start: str) -> None:
        if self.branch_exists(branch):
            self.checkout(branch)
        else:
            self.create_branch(branch, start)

    def stage_all(self) -> None:
        self.run(["add", "-A", "--", "."])
        # Unstage run artifacts after staging. An exclude pathspec is rejected by
        # git when .dag/runs is ignored, and gitignore alone misses a force-added
        # tracked file under that directory. Resetting only the index leaves the
        # working tree (and the live controller state) untouched.
        if self.run(["rev-parse", "--verify", "HEAD"], check=False).returncode == 0:
            self.run(["reset", "-q", "--", ".dag/runs"])

    def has_staged_changes(self, base: str) -> bool:
        return bool(self.run(["diff", "--cached", "--name-only", base]).stdout)

    def staged_diff_stat(self, base: str) -> str:
        return self.run(["diff", "--cached", "--stat", base]).stdout

    def staged_diff(self, base: str) -> str:
        return self.run(["diff", "--binary", "--cached", base]).stdout

    def diff_between(self, base: str, head: str) -> str:
        return self.run(["diff", "--binary", base, head]).stdout

    def diff_range(self, base: str, head: str = "HEAD") -> str:
        return self.run(["diff", f"{base}...{head}"]).stdout

    def diff_range_stat(self, base: str, head: str = "HEAD") -> str:
        return self.run(["diff", "--stat", f"{base}...{head}"]).stdout

    def changed_files(self, base: str, head: str = "HEAD") -> list[str]:
        output = self.run(["diff", "--name-only", f"{base}...{head}"]).stdout
        return [line for line in output.splitlines() if line]

    def commit_all(self, message: str) -> str:
        self.stage_all()
        head_before = self.head()
        branch_before = self.current_branch()
        tree_before = self._index_tree()
        try:
            result = self.run(["commit", "-m", message], check=False)
        except GitError as exc:
            # A timeout or launch failure may leave a commit process still running, so
            # nothing about the result can be proven. Never guess: halt as ambiguous.
            raise GitCommitError(
                f"git commit did not complete; its result is unknown: {exc}",
                known=False,
                head=head_before,
            ) from exc
        if result.returncode == 0:
            return self.head()
        combined = f"{result.stdout}\n{result.stderr}"
        if "nothing to commit" in combined.lower():
            raise GitError("no changes to commit")
        detail = result.stderr or result.stdout or "no output"
        head_after = self._commit_head_after_failure(head_before)
        if head_after == head_before:
            raise GitCommitError(f"git commit failed: {detail}", known=True, head=head_before)
        return self._prove_failed_commit_applied(
            head_before=head_before,
            head_after=head_after,
            branch_before=branch_before,
            tree_before=tree_before,
            output=detail,
        )

    def _index_tree(self) -> str | None:
        """Return the tree object of the current index, or None when it cannot be read."""
        try:
            result = self.run(["write-tree"], check=False)
        except GitError:
            return None
        return result.stdout if result.returncode == 0 and result.stdout else None

    def _commit_head_after_failure(self, fallback: str) -> str:
        try:
            return self.head()
        except GitError as exc:
            raise GitCommitError(
                f"git commit failed and HEAD could not be verified: {exc}",
                known=False,
                head=fallback,
            ) from exc

    def _prove_failed_commit_applied(
        self,
        *,
        head_before: str,
        head_after: str,
        branch_before: str,
        tree_before: str | None,
        output: str,
    ) -> str:
        """Return ``head_after`` only when it is provably the intended commit.

        A moved ``HEAD`` alone proves nothing: the new commit could be unrelated
        work written by another process. The commit is accepted only when the
        checked-out branch is unchanged, ``HEAD`` is a single commit directly on
        top of ``head_before``, its tree equals the tree staged before the attempt,
        and the index is clean relative to it.
        """
        try:
            reason = self._commit_mismatch_reason(
                head_before=head_before,
                head_after=head_after,
                branch_before=branch_before,
                tree_before=tree_before,
            )
        except GitError as exc:
            raise GitCommitError(
                f"git commit failed after HEAD moved to {head_after} and the result could not "
                f"be verified: {exc}; inspect HEAD and the staged tree before resuming",
                known=False,
                head=head_after,
            ) from exc
        if reason is not None:
            raise GitCommitError(
                f"git commit failed after HEAD moved to {head_after} but the result cannot be "
                f"proven to be the intended commit: {reason}; output: {output}; "
                "inspect HEAD, the branch, and the staged tree before resuming",
                known=False,
                head=head_after,
            )
        return head_after

    def _commit_mismatch_reason(
        self,
        *,
        head_before: str,
        head_after: str,
        branch_before: str,
        tree_before: str | None,
    ) -> str | None:
        if tree_before is None:
            return "the intended staged tree was not recorded before the commit"
        if self.current_branch() != branch_before:
            return f"the checked-out branch changed from {branch_before}"
        parents = self.parents(head_after)
        if parents != [head_before]:
            return f"HEAD is not a single commit directly on top of {head_before}"
        if self._tree_of(head_after) != tree_before:
            return "the new HEAD tree does not match the intended staged tree"
        if self.has_staged_changes(head_after):
            return "staged changes remain relative to the new HEAD"
        return None

    def _tree_of(self, sha: str) -> str:
        return self.run(["rev-parse", f"{sha}^{{tree}}"]).stdout

    def reset_hard(self, target: str) -> None:
        self.run(["reset", "--hard", target])

    def clean_untracked(self) -> None:
        self.run(["clean", "-fd", "-e", ".dag/runs"])

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        result = self.run(["merge-base", "--is-ancestor", ancestor, descendant], check=False)
        return result.returncode == 0

    def merge_base(self, left: str, right: str) -> str:
        return self.run(["merge-base", left, right]).stdout

    def parents(self, sha: str) -> list[str]:
        output = self.run(["rev-list", "--parents", "-n", "1", sha]).stdout
        parts = output.split()
        return parts[1:] if parts else []

    def merge_no_ff(self, branch: str, message: str) -> str:
        self.require_clean()
        result = self.run(["merge", "--no-ff", "--no-edit", branch, "-m", message], check=False)
        if result.returncode != 0:
            conflicts_result = self.run(["diff", "--name-only", "--diff-filter=U"], check=False)
            paths = [line for line in conflicts_result.stdout.splitlines() if line]
            self.run(["merge", "--abort"], check=False)
            raise MergeConflict(
                f"merge of {branch} failed and was aborted: {result.stderr or result.stdout}",
                paths=paths,
            )
        return self.head()

    def tree_digest(self) -> str:
        status = self.run(["status", "--porcelain=v1", "--untracked-files=all"]).stdout
        diff = self.run(["diff", "--binary"], check=False).stdout
        staged = self.run(["diff", "--cached", "--binary"], check=False).stdout
        untracked = self._untracked_digest()
        return digest_text("\n".join([self.current_branch(), self.head(), status, diff, staged, untracked]))

    def _untracked_digest(self) -> str:
        result = self.run(["ls-files", "--others", "--exclude-standard", "-z"], check=False)
        if result.returncode != 0:
            return ""
        parts: list[str] = []
        for relative in result.stdout.split("\0"):
            if not relative:
                continue
            path = self.root / relative
            try:
                parts.append(f"{relative}:{digest_bytes(path.read_bytes())}")
            except OSError:
                parts.append(f"{relative}:unreadable")
        return digest_text("\n".join(parts))

    def checkout_integration_verified(self, branch: str, expected_head: str) -> None:
        self.checkout(branch)
        actual = self.head()
        if actual != expected_head:
            raise GitError(
                f"integration head mismatch: expected {expected_head}, found {actual}; "
                "refusing destructive operation"
            )
