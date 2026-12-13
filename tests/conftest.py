"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dag.providers.fake import FakeProvider
from tests.fixtures.repos import RepoFixture, make_repo, spec_markdown


@pytest.fixture
def clock() -> Callable[[], datetime]:
    def now() -> datetime:
        return datetime.now(UTC)

    return now


@pytest.fixture
def provider_factory() -> Callable[..., FakeProvider]:
    def factory(**kwargs: object) -> FakeProvider:
        return FakeProvider(**kwargs)  # type: ignore[arg-type]

    return factory


@pytest.fixture
def repo_factory(tmp_path: Path) -> Callable[..., RepoFixture]:
    def factory(**kwargs: object) -> RepoFixture:
        root = Path(kwargs.pop("root", tmp_path / "repo"))
        return make_repo(root, **kwargs)  # type: ignore[arg-type]

    return factory


@pytest.fixture
def simple_repo(repo_factory: Callable[..., RepoFixture]) -> RepoFixture:
    return repo_factory(specs={"001-alpha": spec_markdown("Alpha", "Do alpha work.")})
