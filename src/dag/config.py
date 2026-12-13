"""TOML configuration loading, validation, and canonical digest."""

from __future__ import annotations

import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dag.errors import ConfigError
from dag.models.base import canonical_json, digest_text

_REF_COMPONENT = re.compile(r"^(?!/)(?!.*\.\.)(?!.*[ ~^:?*\[\\])(?!-)(?!\.).*(?<![./])$")
_PLACEHOLDER = re.compile(r"\{(spec_dir|spec_id)\}")

DEFAULT_OPENCODE_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_OPENCODE_BINARY = "opencode"
DEFAULT_READ_ONLY_AGENT = "plan"
DEFAULT_MUTATING_AGENT = "build"


def _default_opencode_model() -> str:
    return os.environ.get("DAG_OPENCODE_MODEL") or DEFAULT_OPENCODE_MODEL


def _default_opencode_binary() -> str:
    return os.environ.get("DAG_OPENCODE_BIN") or DEFAULT_OPENCODE_BINARY


class RunSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    integration_branch_prefix: str = "integration"
    spec_branch_prefix: str = "spec"
    max_tier1_fixes: int = Field(default=2, ge=0, le=2)
    max_tier2_rebuilds: int = Field(default=1, ge=0, le=1)
    max_task_retries: int = Field(default=2, ge=0, le=2)
    handoff_bullets_min: int = Field(default=4, ge=4, le=6)
    handoff_bullets_max: int = Field(default=6, ge=4, le=6)

    @model_validator(mode="after")
    def _validate(self) -> RunSettings:
        for name in (self.integration_branch_prefix, self.spec_branch_prefix):
            if not _REF_COMPONENT.match(name):
                raise ValueError(f"invalid branch prefix: {name!r}")
        if self.handoff_bullets_min > self.handoff_bullets_max:
            raise ValueError("handoff_bullets_min must be <= handoff_bullets_max")
        return self


class CheckSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    global_build: list[str] | None = None
    typecheck: list[str] | None = None
    spec_tests: list[str] | None = None
    prior_spec_tests: list[str] | None = None
    e2e: list[str] | None = None

    @model_validator(mode="after")
    def _validate(self) -> CheckSettings:
        required = ("global_build", "typecheck", "spec_tests", "prior_spec_tests")
        for name in required:
            value = getattr(self, name)
            if value is None:
                raise ValueError(f"checks.{name} is required; configure an argv list")
        for name in (*required, "e2e"):
            value = getattr(self, name)
            if value is None:
                continue
            if not value or not all(isinstance(part, str) and part for part in value):
                raise ValueError(f"checks.{name} must be a non-empty argv list of strings")
            if name != "spec_tests" and any(_PLACEHOLDER.search(part) for part in value):
                raise ValueError(f"checks.{name} may not use spec placeholders")
        if self.spec_tests is not None:
            for part in self.spec_tests:
                if "{" in part or "}" in part:
                    matches = _PLACEHOLDER.findall(part)
                    if not matches or _PLACEHOLDER.sub("", part).count("{") or _PLACEHOLDER.sub(
                        "", part
                    ).count("}"):
                        raise ValueError(
                            "checks.spec_tests placeholders must be {spec_dir} or {spec_id}"
                        )
        return self


class TimeoutSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_idle_seconds: int = Field(default=300, gt=0)
    model_wall_seconds: int = Field(default=1800, gt=0)
    worker_idle_seconds: int = Field(default=600, gt=0)
    worker_wall_seconds: int = Field(default=3600, gt=0)
    check_seconds: int = Field(default=1800, gt=0)
    e2e_seconds: int = Field(default=7200, gt=0)
    terminate_grace_seconds: int = Field(default=15, gt=0)
    terminate_confirm_seconds: int = Field(default=5, gt=0)

    @model_validator(mode="after")
    def _validate(self) -> TimeoutSettings:
        if self.model_idle_seconds >= self.model_wall_seconds:
            raise ValueError("model_idle_seconds must be less than model_wall_seconds")
        if self.worker_idle_seconds >= self.worker_wall_seconds:
            raise ValueError("worker_idle_seconds must be less than worker_wall_seconds")
        return self


class ProviderSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["command", "fake", "opencode"] = "command"
    command: list[str] | None = None
    cwd: Literal["repo", "spec"] = "repo"
    fixture: str | None = None
    model: str = Field(default_factory=_default_opencode_model)
    binary: str = Field(default_factory=_default_opencode_binary)
    read_only_agent: str = DEFAULT_READ_ONLY_AGENT
    mutating_agent: str = DEFAULT_MUTATING_AGENT
    extra_args: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate(self) -> ProviderSettings:
        if self.kind == "command" and (not self.command or not all(self.command)):
            raise ValueError("provider.command is required for kind = 'command'")
        if self.kind == "fake" and not self.fixture:
            raise ValueError("provider.fixture is required for kind = 'fake'")
        for name in ("model", "binary", "read_only_agent", "mutating_agent"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"provider.{name} must be a non-empty string")
        if not all(isinstance(arg, str) and arg for arg in self.extra_args):
            raise ValueError("provider.extra_args must be a list of non-empty strings")
        return self

    def opencode_command(self) -> list[str]:
        """Build the command that runs this module behind the command-provider contract."""

        if self.kind != "opencode":
            raise ValueError("opencode_command is only valid for provider.kind = 'opencode'")
        command = [
            sys.executable,
            "-m",
            "dag.providers.opencode",
            "--binary",
            self.binary,
            "--model",
            self.model,
            "--read-only-agent",
            self.read_only_agent,
            "--mutating-agent",
            self.mutating_agent,
        ]
        for arg in self.extra_args:
            command.append(f"--opencode-arg={arg}")
        return command


class RetentionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keep_task_graphs: bool = False


class LoggingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: Literal["debug", "info", "warning", "error"] = "info"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: RunSettings = Field(default_factory=RunSettings)
    checks: CheckSettings
    timeouts: TimeoutSettings = Field(default_factory=TimeoutSettings)
    provider: ProviderSettings
    retention: RetentionSettings = Field(default_factory=RetentionSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    repo_root: str = "."
    config_path: str | None = None

    def effective_dict(self) -> dict[str, Any]:
        data = self.model_dump(
            include={
                "run",
                "checks",
                "timeouts",
                "provider",
                "retention",
                "logging",
            },
            mode="json",
        )
        return data

    def digest(self) -> str:
        return digest_text(canonical_json(self.effective_dict()))

    def resolve_check_cmd(self, kind: str, spec_dir: str, spec_id: str) -> list[str] | None:
        value = getattr(self.checks, kind)
        if value is None:
            return None
        return [
            part.replace("{spec_dir}", spec_dir).replace("{spec_id}", spec_id) for part in value
        ]


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"configuration file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc


def _resolve_config_path(
    explicit: str | Path | None, repo_root: Path, environ: dict[str, str] | None = None
) -> Path:
    env = environ if environ is not None else dict(os.environ)
    if explicit is not None:
        return Path(explicit).expanduser()
    if env.get("DAG_CONFIG"):
        return Path(env["DAG_CONFIG"]).expanduser()
    return repo_root / ".dag" / "config.toml"


def load_config(
    path: str | Path | None = None,
    *,
    repo_root: str | Path = ".",
    environ: dict[str, str] | None = None,
    data: dict[str, Any] | None = None,
) -> Config:
    root = Path(repo_root).resolve()
    if data is None:
        resolved = _resolve_config_path(path, root, environ)
        data = _read_toml(resolved)
        used_path: str | None = str(resolved)
    else:
        used_path = str(path) if path is not None else None
    allowed_sections = {"run", "checks", "timeouts", "provider", "retention", "logging"}
    unknown = set(data) - allowed_sections
    if unknown:
        raise ConfigError(f"unknown configuration sections: {sorted(unknown)}")
    try:
        cfg = Config.model_validate({**data, "repo_root": str(root), "config_path": used_path})
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    return cfg


def build_config(
    *,
    checks: dict[str, list[str] | None],
    provider: dict[str, Any] | None = None,
    run: dict[str, Any] | None = None,
    timeouts: dict[str, Any] | None = None,
    repo_root: str | Path = ".",
    retention: dict[str, Any] | None = None,
    logging: dict[str, Any] | None = None,
) -> Config:
    data: dict[str, Any] = {
        "checks": checks,
        "provider": provider or {"kind": "fake", "fixture": "tests/fixtures/provider_responses.json"},
    }
    if run is not None:
        data["run"] = run
    if timeouts is not None:
        data["timeouts"] = timeouts
    if retention is not None:
        data["retention"] = retention
    if logging is not None:
        data["logging"] = logging
    return load_config(data=data, repo_root=repo_root)
