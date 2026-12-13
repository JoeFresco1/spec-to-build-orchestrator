from __future__ import annotations

from pathlib import Path

from tests.fixtures.repos import make_repo, spec_markdown


def test_tree_digest_tracks_untracked_file_content(tmp_path: Path) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001": spec_markdown("One")})
    untracked = fixture.root / "notes.txt"
    untracked.write_text("first\n", encoding="utf-8")
    first = fixture.git.tree_digest()
    untracked.write_text("second\n", encoding="utf-8")
    assert fixture.git.tree_digest() != first
