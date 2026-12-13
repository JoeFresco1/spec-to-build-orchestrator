from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from dag.config import build_config
from dag.errors import ProviderError
from dag.providers.base import ProviderRequest, validate_response
from dag.providers.command import CommandProvider
from dag.providers.fake import FakeProvider


def request(role: str = "spec-planner", **kwargs: object) -> ProviderRequest:
    return ProviderRequest(
        request_id="r1",
        role=role,  # type: ignore[arg-type]
        run_id="run-provider",
        prompt="prompt",
        inputs={"workdir": str(Path.cwd())},
        **kwargs,  # type: ignore[arg-type]
    )


def test_fake_provider_returns_queue_and_validates() -> None:
    provider = FakeProvider(
        {
            "responses": {
                "spec-planner": [
                    {
                        "schemaVersion": 1,
                        "specs": [{"id": "001", "specDir": "specs/001", "dependsOn": []}],
                        "conventionsMarkdown": "# conventions",
                    }
                ]
            }
        }
    )
    result = provider.invoke(request())
    validated = validate_response("spec-planner", result.payload)
    assert validated.schema_version == 1


def test_invalid_response_rejected() -> None:
    with pytest.raises(ProviderError, match="invalid spec-planner response"):
        validate_response("spec-planner", {"schemaVersion": 1, "specs": "nope"})


def test_read_only_role_cannot_write() -> None:
    provider = FakeProvider(
        {
            "responses": {
                "spec-planner": {
                    "schemaVersion": 1,
                    "specs": [{"id": "001", "specDir": "specs/001", "dependsOn": []}],
                    "conventionsMarkdown": "# conventions",
                    "_writes": {"bad.txt": "changed"},
                }
            }
        }
    )
    with pytest.raises(ProviderError, match="read-only"):
        provider.invoke(request())


def test_command_provider_nonzero_and_invalid_json() -> None:
    config = build_config(
        checks={
            "global_build": ["x"],
            "typecheck": ["x"],
            "spec_tests": ["x"],
            "prior_spec_tests": ["x"],
        },
        provider={"kind": "command", "command": [sys.executable, "-c", "raise SystemExit(3)"]},
    )
    with pytest.raises(ProviderError, match="exited 3"):
        CommandProvider(config).invoke(request("spec-reviewer"))
    config = build_config(
        checks={
            "global_build": ["x"],
            "typecheck": ["x"],
            "spec_tests": ["x"],
            "prior_spec_tests": ["x"],
        },
        provider={"kind": "command", "command": [sys.executable, "-c", "print('not-json')"]},
    )
    with pytest.raises(ProviderError, match="not a single JSON object"):
        CommandProvider(config).invoke(request("spec-reviewer"))


def test_command_provider_rejects_oversized_output() -> None:
    script = "import json; print(json.dumps({'schemaVersion':1,'specs':[{'id':'001','specDir':'specs/001','dependsOn':[]}],'conventionsMarkdown':'x'*1100000}))"
    config = build_config(
        checks={
            "global_build": ["x"],
            "typecheck": ["x"],
            "spec_tests": ["x"],
            "prior_spec_tests": ["x"],
        },
        provider={"kind": "command", "command": [sys.executable, "-c", script]},
    )
    with pytest.raises(ProviderError, match="maxOutputBytes"):
        CommandProvider(config).invoke(request())


def test_fake_fixture_file_loads(tmp_path: Path) -> None:
    fixture = tmp_path / "responses.json"
    fixture.write_text(
        json.dumps(
            {
                "responses": {
                    "postmortem": {
                        "schemaVersion": 1,
                        "rootCause": "x",
                        "constraints": [],
                        "markdown": "# pm",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    provider = FakeProvider(fixture, repo_root=tmp_path)
    assert provider.invoke(request("postmortem")).payload["markdown"] == "# pm"
