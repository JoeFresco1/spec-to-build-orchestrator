from __future__ import annotations

import json
from pathlib import Path

import pytest

from dag.errors import StateError
from dag.state.journal import Journal


def test_sequence_and_torn_tail(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = Journal(path)
    journal.append("run-created", {"a": 1})
    journal.append("plan-locked", {"b": 2})
    assert [event.seq for event in Journal(path).read_events()] == [1, 2]
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"seq": 3, "torn"')
    assert [event.seq for event in journal.read_events()] == [1, 2]


def test_torn_tail_is_repaired_before_append(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = Journal(path)
    journal.append("run-created", {"a": 1})
    journal.append("plan-locked", {"b": 2})
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"seq": 3, "torn"')
    Journal(path).append("halted", {"c": 3})
    events = Journal(path).read_events()
    assert [event.seq for event in events] == [1, 2, 3]
    assert events[-1].type == "halted"


def test_invalid_utf8_torn_tail_is_dropped_and_repaired(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = Journal(path)
    journal.append("run-created", {"a": 1})
    with path.open("ab") as handle:
        handle.write(b"\xff\xfe")
    assert [event.seq for event in Journal(path).read_events()] == [1]
    Journal(path).append("plan-locked", {"b": 2})
    assert [event.seq for event in Journal(path).read_events()] == [1, 2]


def test_complete_unterminated_tail_is_terminated_before_append(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    journal = Journal(path)
    first = journal.append("run-created", {"a": 1})
    path.write_text(
        json.dumps(first.model_dump(by_alias=True, mode="json")),
        encoding="utf-8",
    )
    Journal(path).append("plan-locked", {"b": 2})
    assert [event.seq for event in Journal(path).read_events()] == [1, 2]


def test_malformed_middle_line_raises(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(
        json.dumps({"seq": 1, "eventId": "a", "at": "2026-01-01T00:00:00Z", "type": "run-created", "payload": {}})
        + "\nnot-json\n"
        + json.dumps({"seq": 3, "eventId": "c", "at": "2026-01-01T00:00:00Z", "type": "plan-locked", "payload": {}})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(StateError, match="malformed journal line 2"):
        Journal(path).read_events()


def test_sequence_gap_raises(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(
        json.dumps({"seq": 1, "eventId": "a", "at": "2026-01-01T00:00:00Z", "type": "run-created", "payload": {}})
        + "\n"
        + json.dumps({"seq": 3, "eventId": "c", "at": "2026-01-01T00:00:00Z", "type": "plan-locked", "payload": {}})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(StateError, match="sequence gap"):
        Journal(path).read_events()
