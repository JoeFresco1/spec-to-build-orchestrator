from __future__ import annotations

import json
from pathlib import Path

from dag.cli import main
from tests.fixtures.repos import make_repo, spec_markdown, write_config


def plan_fixture() -> str:
    return json.dumps(
        {
            "responses": {
                "spec-planner": [
                    {
                        "schemaVersion": 1,
                        "specs": [{"id": "001-alpha", "specDir": "specs/001-alpha", "dependsOn": []}],
                        "conventionsMarkdown": "# Shared conventions\n",
                    },
                    {
                        "schemaVersion": 1,
                        "specs": [{"id": "001-alpha", "specDir": "specs/001-alpha", "dependsOn": []}],
                        "conventionsMarkdown": "# Shared conventions\n\n- Review addressed.\n",
                    },
                ],
                "spec-reviewer": [
                    {
                        "schemaVersion": 1,
                        "reviewerRole": "spec-order",
                        "approved": True,
                        "issues": [],
                        "summary": "ordered",
                    },
                    {
                        "schemaVersion": 1,
                        "reviewerRole": "spec-coverage",
                        "approved": True,
                        "issues": [],
                        "summary": "covered",
                    },
                ],
            }
        }
    )


def test_plan_only_cli_json_envelope_and_status(tmp_path: Path, monkeypatch, capsys) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={"001-alpha": spec_markdown("Alpha")},
        files={"tests/fixtures/provider_responses.json": plan_fixture()},
    )
    write_config(fixture.root)
    monkeypatch.chdir(fixture.root)
    code = main(["build", "--spec", "specs/001-alpha", "--plan-only", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["planOnly"] is True
    assert payload["runId"].startswith("run-")
    assert payload["graph"]["specs"][0]["id"] == "001-alpha"
    assert payload["conventionsPath"].endswith("shared-conventions.md")
    assert not fixture.git.branch_exists("integration/" + payload["runId"])
    status_code = main(["status", "--run-id", payload["runId"], "--json"])
    assert status_code == 0
    status = json.loads(capsys.readouterr().out)
    assert status["runStatus"] == "planned"
    assert status["specs"][0]["tier1FixesUsed"] == 0


def test_cli_usage_error_is_machine_readable(tmp_path: Path, monkeypatch, capsys) -> None:
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    write_config(fixture.root)
    monkeypatch.chdir(fixture.root)
    code = main(["build", "--plan-only", "--json"])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["code"] == "USAGE"
    assert "at least one --spec" in payload["message"]
