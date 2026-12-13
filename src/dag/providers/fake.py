"""Fixture-driven deterministic provider used by tests and dry runs."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dag.errors import ProviderError
from dag.providers.base import MUTATING_ROLES, ProviderRequest, ProviderResult


class FakeProvider:
    """Scripted provider.

    Fixture shapes supported:

    ``{"responses": {"<role>": <response> | [<response>, ...], ...}}``
    and direct ``{"<role>": ...}``. A response may be keyed by task/spec ID.
    Worker responses may include ``_writes`` (mapping relative path -> content)
    which the fake applies to the request's ``workdir`` before returning.
    """

    def __init__(
        self,
        fixture: str | Path | dict[str, Any] | None = None,
        *,
        handler: Callable[[ProviderRequest], dict[str, Any]] | None = None,
        repo_root: str | Path = ".",
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.handler = handler
        self.responses: dict[str, Any] = {}
        self.calls: list[ProviderRequest] = []
        if fixture is not None:
            if isinstance(fixture, (str, Path)):
                path = Path(fixture)
                if not path.is_absolute():
                    path = self.repo_root / path
                try:
                    self.responses = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ProviderError(f"fake provider fixture is unreadable: {path}: {exc}") from exc
            else:
                self.responses = copy.deepcopy(fixture)
        if "responses" in self.responses and isinstance(self.responses["responses"], dict):
            self.responses = self.responses["responses"]

    def invoke(self, request: ProviderRequest) -> ProviderResult:
        self.calls.append(request)
        if self.handler is not None:
            payload = self.handler(request)
            if not isinstance(payload, dict):
                raise ProviderError("fake provider handler must return a dict")
            return ProviderResult(payload=payload)
        response = self._select(request)
        payload = copy.deepcopy(response)
        writes = payload.pop("_writes", None)
        if writes:
            if request.role not in MUTATING_ROLES:
                raise ProviderError(
                    f"read-only role {request.role} attempted to write the repository",
                    outcome="invalid-output",
                )
            workdir = request.inputs.get("workdir")
            if not isinstance(workdir, str):
                raise ProviderError("mutating fake response requires inputs.workdir")
            self._apply_writes(Path(workdir), writes)
        return ProviderResult(payload=payload)

    def _select(self, request: ProviderRequest) -> dict[str, Any]:
        node: Any = self.responses.get(request.role)
        if node is None:
            raise ProviderError(
                f"no scripted response for role {request.role}", outcome="invalid-output"
            )
        for key in (request.task_id, request.spec_id):
            if isinstance(node, dict) and key is not None and key in node:
                node = node[key]
                break
        if isinstance(node, list):
            if not node:
                raise ProviderError(
                    f"scripted responses exhausted for role {request.role}",
                    outcome="invalid-output",
                )
            node = node.pop(0)
        if not isinstance(node, dict):
            raise ProviderError(
                f"scripted response for {request.role} must be an object", outcome="invalid-output"
            )
        return node

    def _apply_writes(self, workdir: Path, writes: Any) -> None:
        if not isinstance(writes, dict) or not all(
            isinstance(path, str) and isinstance(content, str) for path, content in writes.items()
        ):
            raise ProviderError("_writes must map relative paths to string content")
        root = workdir.resolve()
        for relative, content in writes.items():
            target = (root / relative).resolve()
            if root != target and root not in target.parents:
                raise ProviderError(f"fake write escapes workdir: {relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
