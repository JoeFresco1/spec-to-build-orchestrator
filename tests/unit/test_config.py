from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from dag.config import build_config, load_config
from dag.errors import ConfigError


def good_checks() -> dict[str, list[str]]:
    return {
        "global_build": ["python", "-m", "compileall", "-q", "src"],
        "typecheck": ["mypy", "src"],
        "spec_tests": ["pytest", "-q", "{spec_dir}"],
        "prior_spec_tests": ["pytest", "-q", "tests"],
    }


def test_explicit_path_overrides_environment_and_default(tmp_path: Path) -> None:
    explicit = tmp_path / "explicit.toml"
    explicit.write_text(
        "[checks]\n"
        "global_build = ['a']\n"
        "typecheck = ['b']\n"
        "spec_tests = ['c', '{spec_id}']\n"
        "prior_spec_tests = ['d']\n"
        "[provider]\nkind = 'fake'\nfixture = 'x.json'\n",
        encoding="utf-8",
    )
    env_path = tmp_path / "env.toml"
    env_path.write_text("invalid = true\n", encoding="utf-8")
    config = load_config(
        explicit,
        repo_root=tmp_path,
        environ={"DAG_CONFIG": str(env_path)},
    )
    assert config.checks.global_build == ["a"]


def test_missing_required_check_is_config_error() -> None:
    with pytest.raises(ConfigError, match="global_build is required"):
        build_config(checks={"typecheck": ["x"], "spec_tests": ["x"], "prior_spec_tests": ["x"]})


def test_timeout_order_is_validated() -> None:
    with pytest.raises(ConfigError, match="model_idle_seconds"):
        build_config(
            checks=good_checks(),
            timeouts={"model_idle_seconds": 100, "model_wall_seconds": 50},
        )


def test_safety_caps_cannot_be_raised() -> None:
    with pytest.raises(ConfigError):
        build_config(checks=good_checks(), run={"max_tier1_fixes": 3})
    with pytest.raises(ConfigError):
        build_config(checks=good_checks(), run={"max_tier2_rebuilds": 2})


def test_placeholders_only_in_spec_tests_and_inside_one_argument() -> None:
    checks = good_checks()
    checks["global_build"] = ["echo", "{spec_id}"]
    with pytest.raises(ConfigError, match="placeholders"):
        build_config(checks=checks)
    checks = good_checks()
    checks["spec_tests"] = ["pytest", "{spec_dir}/tests"]
    config = build_config(checks=checks)
    assert config.resolve_check_cmd("spec_tests", "specs/001", "001") == [
        "pytest",
        "specs/001/tests",
    ]


def test_canonical_digest_ignores_path_and_is_stable(tmp_path: Path) -> None:
    first = build_config(checks=good_checks(), repo_root=tmp_path)
    second = build_config(checks=good_checks(), repo_root=tmp_path)
    assert first.digest() == second.digest()
    changed = build_config(
        checks=good_checks(), repo_root=tmp_path, logging={"level": "debug"}
    )
    assert changed.digest() != first.digest()


def test_unknown_section_rejected() -> None:
    with pytest.raises(ConfigError, match="unknown configuration sections"):
        load_config(
            data={
                "checks": good_checks(),
                "provider": {"kind": "fake", "fixture": "x"},
                "unexpected": {},
            }
        )


def test_opencode_provider_defaults_are_configurable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DAG_OPENCODE_MODEL", raising=False)
    monkeypatch.delenv("DAG_OPENCODE_BIN", raising=False)
    config = build_config(checks=good_checks(), provider={"kind": "opencode"}, repo_root=tmp_path)
    assert config.provider.kind == "opencode"
    assert config.provider.model == "opencode-go/deepseek-v4.1-flash"
    assert config.provider.binary == "opencode"
    assert config.provider.read_only_agent == "plan"
    assert config.provider.mutating_agent == "build"
    command = config.provider.opencode_command()
    assert command[1:3] == ["-m", "dag.providers.opencode"]
    assert command[command.index("--model") + 1] == "opencode-go/deepseek-v4.1-flash"


def test_opencode_model_environment_and_explicit_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DAG_OPENCODE_MODEL", "env/model")
    monkeypatch.setenv("DAG_OPENCODE_BIN", "env-opencode")
    config = build_config(checks=good_checks(), provider={"kind": "opencode"}, repo_root=tmp_path)
    assert config.provider.model == "env/model"
    assert config.provider.binary == "env-opencode"

    explicit = build_config(
        checks=good_checks(),
        provider={"kind": "opencode", "model": "user/model", "binary": "user-opencode"},
        repo_root=tmp_path,
    )
    assert explicit.provider.model == "user/model"
    assert explicit.provider.binary == "user-opencode"


def test_opencode_extra_args_are_forwarded_per_argument(
    tmp_path: Path,
) -> None:
    config = build_config(
        checks=good_checks(),
        provider={"kind": "opencode", "extra_args": ["--thinking", "--log-level", "error"]},
        repo_root=tmp_path,
    )
    command = config.provider.opencode_command()
    assert "--opencode-arg=--thinking" in command
    assert "--opencode-arg=--log-level" in command
    assert "--opencode-arg=error" in command
    assert not any(pair == ("--opencode-arg", "--thinking") for pair in itertools.pairwise(command))


def test_opencode_rejects_blank_model_or_agent(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"provider\.model"):
        build_config(checks=good_checks(), provider={"kind": "opencode", "model": " "})
    with pytest.raises(ConfigError, match=r"provider\.read_only_agent"):
        build_config(
            checks=good_checks(),
            provider={"kind": "opencode", "read_only_agent": ""},
        )
    with pytest.raises(ConfigError, match=r"provider\.extra_args"):
        build_config(checks=good_checks(), provider={"kind": "opencode", "extra_args": [""]})
