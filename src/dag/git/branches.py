"""Integration and spec branch lifecycle."""

from __future__ import annotations

from dag.errors import GitError
from dag.git.repo import GitRepo


def create_or_reuse_integration(
    repo: GitRepo,
    *,
    base_commit: str,
    integration_branch: str,
    base_branch: str,
    foreign_branches: set[str] | None = None,
) -> str:
    """Create/reuse the run integration branch and return its head."""
    if integration_branch == base_branch:
        raise GitError("integration branch may not equal the operator's base branch")
    if repo.branch_exists(integration_branch):
        repo.checkout(integration_branch)
        head = repo.head()
        if head != base_commit:
            raise GitError(
                f"existing integration branch {integration_branch} is not at the recorded "
                f"base commit {base_commit} (found {head}); refusing unjournaled or foreign history"
            )
        return head
    repo.checkout(base_branch)
    if repo.head() != base_commit:
        raise GitError(
            f"base branch {base_branch} moved: expected {base_commit}, found {repo.head()}"
        )
    repo.create_branch(integration_branch, base_commit)
    return repo.head()


def checkout_spec_branch(
    repo: GitRepo,
    *,
    spec_branch: str,
    integration_branch: str,
    integration_head: str,
    owned: bool,
    last_passing_head: str | None = None,
) -> str:
    """Create or safely reuse a spec branch off the current integration head."""
    return prepare_spec_branch(
        repo,
        spec_branch=spec_branch,
        integration_branch=integration_branch,
        integration_head=integration_head,
        owned=owned,
        last_passing_head=last_passing_head,
    )


def prepare_spec_branch(
    repo: GitRepo,
    *,
    spec_branch: str,
    integration_branch: str,
    integration_head: str,
    owned: bool,
    last_passing_head: str | None = None,
) -> str:
    if repo.branch_exists(spec_branch):
        if not owned:
            raise GitError(
                f"branch {spec_branch} already exists and is not owned by this run; "
                "refusing to overwrite it"
            )
        repo.checkout(spec_branch)
        if last_passing_head is not None and not repo.is_ancestor(
            last_passing_head, repo.head()
        ):
            raise GitError(f"spec branch {spec_branch} lost its last passing commit")
        return repo.head()
    repo.checkout_integration_verified(integration_branch, integration_head)
    repo.create_branch(spec_branch, integration_head)
    return repo.head()


def reset_spec_to_integration(
    repo: GitRepo,
    *,
    spec_branch: str,
    integration_branch: str,
    integration_head: str,
) -> str:
    """Tier 2 reset: verify branch and recorded integration head, then reset."""
    if repo.current_branch() != spec_branch:
        repo.checkout(spec_branch)
    if repo.current_branch() != spec_branch:
        raise GitError(f"refusing reset: not on {spec_branch}")
    if not repo.branch_exists(integration_branch):
        raise GitError(f"integration branch missing: {integration_branch}")
    actual_integration = repo.branch_head(integration_branch)
    if actual_integration != integration_head:
        raise GitError(
            f"refusing reset: integration head moved (expected {integration_head}, "
            f"found {actual_integration})"
        )
    if repo.is_ancestor(integration_head, repo.head()):
        pass
    repo.reset_hard(integration_head)
    repo.clean_untracked()
    return repo.head()


def park_spec_branch(repo: GitRepo, spec_branch: str) -> str:
    if not repo.branch_exists(spec_branch):
        raise GitError(f"cannot park missing branch: {spec_branch}")
    return spec_branch


def discard_branch(repo: GitRepo, branch: str) -> None:
    """Remove a temporary final-fix branch after a confirmed merge."""
    if repo.branch_exists(branch):
        repo.run(["branch", "-D", branch])
