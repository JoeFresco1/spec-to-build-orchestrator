from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from dag.config import build_config
from dag.errors import PlanningError, ProviderError
from dag.providers.base import ProviderRequest, Role, SpecPlanResponse, validate_response
from dag.providers.command import CommandProvider
from dag.providers.opencode import (
    AdapterProcessError,
    _child_env,
    extract_structured_response,
    invoke_request,
)
from dag.runner import Runner, make_provider
from tests.fixtures.repos import make_repo, passing_check, spec_markdown

STUB = r'''
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

mode = os.environ.get("STUB_MODE", "event")
stdin_text = sys.stdin.read()
if os.environ.get("STUB_ARGV_FILE"):
    Path(os.environ["STUB_ARGV_FILE"]).write_text(
        json.dumps(sys.argv), encoding="utf-8"
    )
if os.environ.get("STUB_STDIN_FILE"):
    Path(os.environ["STUB_STDIN_FILE"]).write_text(stdin_text, encoding="utf-8")
if os.environ.get("STUB_CWD_FILE"):
    Path(os.environ["STUB_CWD_FILE"]).write_text(str(Path.cwd()), encoding="utf-8")

if mode == "hang":
    time.sleep(30)
if mode == "active":
    for _ in range(8):
        print(json.dumps({
            "type": "step_start",
            "part": {"type": "step-start"},
        }), flush=True)
        time.sleep(0.4)
if mode == "exit":
    print("stub failed", file=sys.stderr)
    raise SystemExit(3)
if mode == "write":
    Path("stub_mutation.txt").write_text("changed\n", encoding="utf-8")
if mode == "error_event":
    print(json.dumps({"type": "error", "part": {"type": "error", "message": "stub failure"}}))
    raise SystemExit(0)
if mode == "empty":
    raise SystemExit(0)

response_file = os.environ.get("STUB_RESPONSE_FILE")
response = (
    Path(response_file).read_text(encoding="utf-8")
    if response_file
    else '{"schemaVersion":1}'
)
if mode == "invalid_json_text":
    response = "this is not json"
elif mode == "array":
    response = "[1, 2, 3]"

if mode == "bare":
    print(response)
else:
    print(json.dumps({
        "type": "step_start",
        "part": {"type": "step-start"},
    }))
    print(json.dumps({
        "type": "text",
        "part": {"type": "text", "text": response},
    }))
'''


def checks() -> dict[str, list[str]]:
    check = passing_check()
    return {
        "global_build": check,
        "typecheck": check,
        "spec_tests": check,
        "prior_spec_tests": check,
    }


def stub_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, response: object) -> Path:
    stub = tmp_path / "stub_opencode.py"
    stub.write_text(STUB, encoding="utf-8")
    response_file = tmp_path / "stub-response.json"
    response_file.write_text(json.dumps(response), encoding="utf-8")
    monkeypatch.setenv("STUB_RESPONSE_FILE", str(response_file))
    monkeypatch.setenv("STUB_ARGV_FILE", str(tmp_path / "stub-argv.json"))
    monkeypatch.setenv("STUB_STDIN_FILE", str(tmp_path / "stub-stdin.txt"))
    monkeypatch.setenv("STUB_CWD_FILE", str(tmp_path / "stub-cwd.txt"))
    monkeypatch.setenv("STUB_MODE", "event")
    if os.name == "nt":
        wrapper = tmp_path / "opencode.cmd"
        wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" "{stub}" %*\r\n', encoding="utf-8"
        )
    else:
        wrapper = tmp_path / "opencode"
        wrapper.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n', encoding="utf-8"
        )
        wrapper.chmod(0o755)
    return wrapper


def request(
    role: Role = "spec-planner",
    *,
    inputs: dict[str, object] | None = None,
    spec_id: str | None = None,
    task_id: str | None = None,
) -> ProviderRequest:
    return ProviderRequest(
        request_id="req-1",
        role=role,
        run_id="run-opencode",
        spec_id=spec_id,
        task_id=task_id,
        prompt="Do the role work.",
        inputs=inputs or {"workdir": str(Path.cwd())},
    )


def opencode_config(
    root: Path,
    binary: Path,
    *,
    model: str = "stub-model",
    read_only_agent: str = "plan-test",
    mutating_agent: str = "build-test",
    extra_args: list[str] | None = None,
    timeouts: dict[str, int] | None = None,
):
    return build_config(
        checks=checks(),
        provider={
            "kind": "opencode",
            "model": model,
            "binary": str(binary),
            "read_only_agent": read_only_agent,
            "mutating_agent": mutating_agent,
            "extra_args": extra_args or [],
        },
        repo_root=root,
        timeouts=timeouts,
    )


def spec_plan() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "specs": [{"id": "001-alpha", "specDir": "specs/001-alpha", "dependsOn": []}],
        "conventionsMarkdown": "# Shared conventions\n\n- typed.\n",
    }


def test_opencode_kind_dispatches_through_command_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    config = opencode_config(tmp_path, binary)
    provider = make_provider(config, tmp_path)
    assert isinstance(provider, CommandProvider)

    result = provider.invoke(request(inputs={"workdir": str(tmp_path)}))
    validated = validate_response("spec-planner", result.payload)
    assert validated.schema_version == 1

    argv = json.loads((tmp_path / "stub-argv.json").read_text(encoding="utf-8"))
    assert "run" in argv
    assert "--standalone" in argv
    assert argv[argv.index("--format") + 1] == "json"
    assert argv[argv.index("--model") + 1] == "stub-model"
    assert argv[argv.index("--agent") + 1] == "plan-test"
    message = (tmp_path / "stub-stdin.txt").read_text(encoding="utf-8")
    assert "You are the spec-planner role" in message
    assert "Required JSON shape" in message
    assert "READ-ONLY ROLE" in message
    assert "Do the role work." in message
    assert (tmp_path / "stub-cwd.txt").read_text(encoding="utf-8") == str(tmp_path)


def test_mutating_role_uses_build_agent_and_spec_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = {
        "schemaVersion": 1,
        "summary": "implemented",
        "changedFiles": ["src/feature.py"],
        "testsRun": [],
        "blockedReason": None,
    }
    binary = stub_binary(tmp_path, monkeypatch, response=response)
    config = opencode_config(tmp_path, binary)
    workdir = tmp_path / "spec-checkout"
    workdir.mkdir()

    result = make_provider(config, tmp_path).invoke(
        request(
            "coder",
            inputs={"workdir": str(workdir), "task": {"id": "T001"}},
            spec_id="001-alpha",
            task_id="T001",
        )
    )
    assert result.payload["summary"] == "implemented"
    argv = json.loads((tmp_path / "stub-argv.json").read_text(encoding="utf-8"))
    assert argv[argv.index("--agent") + 1] == "build-test"
    message = (tmp_path / "stub-stdin.txt").read_text(encoding="utf-8")
    assert "You may modify files only under" in message
    assert "Do not run git commit" in message
    assert (tmp_path / "stub-cwd.txt").read_text(encoding="utf-8") == str(workdir)


def test_reviewer_role_is_injected_into_role_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = {
        "schemaVersion": 1,
        "reviewerRole": "spec-coverage",
        "approved": True,
        "issues": [],
        "summary": "covered",
    }
    binary = stub_binary(tmp_path, monkeypatch, response=response)
    config = opencode_config(tmp_path, binary)
    inputs = {"workdir": str(tmp_path), "reviewerRole": "spec-coverage"}
    result = make_provider(config, tmp_path).invoke(request("spec-reviewer", inputs=inputs))
    assert result.payload["reviewerRole"] == "spec-coverage"
    message = (tmp_path / "stub-stdin.txt").read_text(encoding="utf-8")
    assert "Tools are disabled" in message
    argv = json.loads((tmp_path / "stub-argv.json").read_text(encoding="utf-8"))
    assert "--auto" not in argv
    assert "reviewerRole value MUST be exactly 'spec-coverage'" in message


def test_extra_args_are_forwarded_to_opencode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    config = opencode_config(
        tmp_path, binary, extra_args=["--thinking", "--log-level", "error"]
    )
    make_provider(config, tmp_path).invoke(request(inputs={"workdir": str(tmp_path)}))
    argv = json.loads((tmp_path / "stub-argv.json").read_text(encoding="utf-8"))
    assert "--thinking" in argv
    assert argv[argv.index("--log-level") + 1] == "error"


def test_adapter_emits_non_ascii_payload_under_cp1252_stdio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = spec_plan()
    conventions = "# Shared conventions\n\n- Use → for state transitions.\n"
    response["conventionsMarkdown"] = conventions
    binary = stub_binary(tmp_path, monkeypatch, response=response)
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    config = opencode_config(tmp_path, binary)

    result = make_provider(config, tmp_path).invoke(
        request(inputs={"workdir": str(tmp_path)})
    )

    validated = validate_response("spec-planner", result.payload)
    assert isinstance(validated, SpecPlanResponse)
    assert validated.conventions_markdown == conventions


def test_adapter_parses_event_stream_and_bare_json() -> None:
    payload = {"schemaVersion": 1, "markdown": "# post-mortem"}
    event = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(payload)}})
    assert extract_structured_response(event) == payload
    assert extract_structured_response(json.dumps(payload)) == payload
    fenced = json.dumps(
        {
            "type": "text",
            "part": {"type": "text", "text": "```json\n" + json.dumps(payload) + "\n```"},
        }
    )
    assert extract_structured_response(fenced) == payload
    assert extract_structured_response("") is None
    assert extract_structured_response("not json") is None


def test_adapter_nonzero_exit_is_launch_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "exit")
    config = opencode_config(tmp_path, binary)
    with pytest.raises(ProviderError, match="exited 3") as caught:
        make_provider(config, tmp_path).invoke(request())
    assert caught.value.outcome == "launch-error"


@pytest.mark.parametrize("mode", ["invalid_json_text", "array", "empty"])
def test_adapter_malformed_output_is_invalid_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", mode)
    config = opencode_config(tmp_path, binary)
    with pytest.raises(ProviderError, match="not a single JSON object") as caught:
        make_provider(config, tmp_path).invoke(request())
    assert caught.value.outcome == "invalid-output"


def test_adapter_error_event_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "error_event")
    config = opencode_config(tmp_path, binary)
    with pytest.raises(ProviderError, match="exited 2") as caught:
        make_provider(config, tmp_path).invoke(request())
    assert caught.value.outcome == "launch-error"


def test_missing_opencode_binary_is_launch_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    config = opencode_config(tmp_path, binary)
    config = config.model_copy(
        update={
            "provider": config.provider.model_copy(
                update={"binary": str(tmp_path / "does-not-exist-opencode")}
            )
        }
    )
    with pytest.raises(ProviderError, match="exited 2") as caught:
        make_provider(config, tmp_path).invoke(request(inputs={"workdir": str(tmp_path)}))
    assert caught.value.outcome == "launch-error"


def test_adapter_passes_invalid_structured_output_to_role_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response={"schemaVersion": 1, "specs": "nope"})
    config = opencode_config(tmp_path, binary)
    result = make_provider(config, tmp_path).invoke(request())
    with pytest.raises(ProviderError, match="invalid spec-planner response") as caught:
        validate_response("spec-planner", result.payload)
    assert caught.value.outcome == "invalid-output"


def test_adapter_direct_call_reports_process_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "exit")
    with pytest.raises(AdapterProcessError, match="exited 3"):
        invoke_request(request(), binary=str(binary), model="stub-model")


def test_read_only_role_mutation_is_rejected_by_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = make_repo(
        tmp_path / "repo",
        specs={"001-alpha": spec_markdown("Alpha")},
    )
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "write")
    config = opencode_config(fixture.root, binary)
    runner = Runner(repo_root=fixture.root, config=config)

    with pytest.raises(PlanningError, match="spec planner modified the repository") as caught:
        runner.build(["specs/001-alpha"], run_id="run-mutation", plan_only=True)
    assert isinstance(caught.value.__cause__, ProviderError)
    assert not fixture.git.branch_exists("integration/run-mutation")
    assert (fixture.root / "stub_mutation.txt").exists()


def test_active_nested_call_survives_outer_idle_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "active")
    config = opencode_config(
        tmp_path,
        binary,
        timeouts={
            "model_idle_seconds": 2,
            "model_wall_seconds": 12,
            "worker_idle_seconds": 2,
            "worker_wall_seconds": 12,
            "terminate_grace_seconds": 1,
            "terminate_confirm_seconds": 1,
        },
    )
    result = make_provider(config, tmp_path).invoke(request())
    assert result.payload["schemaVersion"] == 1


def test_hung_opencode_is_bounded_by_model_watchdog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "hang")
    config = opencode_config(
        tmp_path,
        binary,
        timeouts={
            "model_idle_seconds": 1,
            "model_wall_seconds": 3,
            "worker_idle_seconds": 1,
            "worker_wall_seconds": 3,
            "terminate_grace_seconds": 1,
            "terminate_confirm_seconds": 1,
        },
    )
    with pytest.raises(ProviderError) as caught:
        make_provider(config, tmp_path).invoke(request())
    assert caught.value.outcome == "timeout"


def test_bare_json_stub_response_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = stub_binary(tmp_path, monkeypatch, response=spec_plan())
    monkeypatch.setenv("STUB_MODE", "bare")
    config = opencode_config(tmp_path, binary)
    result = make_provider(config, tmp_path).invoke(request())
    assert result.payload["schemaVersion"] == 1


@pytest.mark.parametrize("role", ["spec-reviewer", "task-reviewer"])
def test_only_plan_reviews_disable_tools_in_child_env(role: Role, monkeypatch: pytest.MonkeyPatch) -> None:
    original = json.dumps({"agent": {"plan": {"temperature": 0.2}}, "theme": "system"})
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", original)
    env = _child_env(request(role, inputs={}), "plan")
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == {
        "agent": {"plan": {"temperature": 0.2, "permission": {"*": "deny"}}}, "theme": "system"
    }
    assert os.environ["OPENCODE_CONFIG_CONTENT"] == original
    assert _child_env(request("diff-reviewer", inputs={}), "plan")["OPENCODE_CONFIG_CONTENT"] == original
