from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from dag.config import build_config
from dag.errors import StateError
from dag.providers.fake import FakeProvider
from dag.runner import Runner
from dag.state.store import read_state
from tests.fixtures.fake_provider import make_happy_handler
from tests.fixtures.repos import make_repo, passing_check, spec_markdown

CONTRACTS = Path(__file__).resolve().parents[2] / "specs" / "001-spec-build-orchestrator" / "contracts"


def registry() -> Registry:
    resources = []
    for path in CONTRACTS.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(schema)
        resources.append((path.name, resource))
        if "$id" in schema:
            resources.append((schema["$id"], resource))
    return Registry().with_resources(resources)


def validate(schema_name: str, payload: object) -> None:
    schema = json.loads((CONTRACTS / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, registry=registry())
    errors = sorted(validator.iter_errors(payload), key=lambda error: list(error.path))
    assert not errors, "\n".join(error.message for error in errors)


def build_fixture(tmp_path: Path):
    fixture = make_repo(tmp_path / "repo", specs={"001-alpha": spec_markdown("Alpha")})
    check = passing_check()
    config = build_config(
        checks={
            "global_build": check,
            "typecheck": check,
            "spec_tests": check,
            "prior_spec_tests": check,
        },
        provider={"kind": "fake", "fixture": "tests/fixtures/provider_responses.json"},
        retention={"keep_task_graphs": True},
        repo_root=fixture.root,
    )
    provider = FakeProvider(
        handler=make_happy_handler(spec_graph={"001-alpha": []}),
        repo_root=fixture.root,
    )
    result = Runner(repo_root=fixture.root, config=config, provider=provider).build(
        ["specs/001-alpha"], run_id="run-contract"
    )
    return fixture, result


def test_persisted_artifacts_validate_against_contract_schemas(tmp_path: Path) -> None:
    _fixture, result = build_fixture(tmp_path)
    paths = result.paths
    validate("run-state.schema.json", json.loads(paths.state_path.read_text(encoding="utf-8")))
    validate("task-plan.schema.json", json.loads(paths.spec_paths("001-alpha").task_plan_path.read_text(encoding="utf-8")))
    for line in paths.spec_paths("001-alpha").attempts_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            validate("attempt.schema.json", json.loads(line))
    for result_path in list((paths.evidence_dir / "checks").glob("*/result.json")) + list(
        paths.spec_paths("001-alpha").checks_dir.glob("*/result.json")
    ):
        validate("check-result.schema.json", json.loads(result_path.read_text(encoding="utf-8")))
    review_paths = list((paths.evidence_dir / "reviews").glob("*.json")) + list(
        paths.spec_paths("001-alpha").reviews_dir.glob("*.json")
    )
    assert review_paths
    for review_path in review_paths:
        validate("review-report.schema.json", json.loads(review_path.read_text(encoding="utf-8")))
    validate("report.schema.json", json.loads(paths.report_json_path.read_text(encoding="utf-8")))


def test_unknown_fields_and_versions_are_rejected(tmp_path: Path) -> None:
    _fixture, result = build_fixture(tmp_path)
    payload = json.loads(result.paths.state_path.read_text(encoding="utf-8"))
    payload["unexpected"] = True
    result.paths.state_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(StateError, match="failed validation"):
        read_state(result.paths)
    payload.pop("unexpected")
    payload["schemaVersion"] = 99
    result.paths.state_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(StateError, match="schemaVersion"):
        read_state(result.paths)
