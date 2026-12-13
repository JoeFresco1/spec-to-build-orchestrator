"""External command provider: JSON stdin/stdout with watchdog limits."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dag.config import Config
from dag.errors import ProviderError
from dag.process.watchdog import run_process
from dag.providers.base import MUTATING_ROLES, ProviderRequest, ProviderResult

MAX_OUTPUT_BYTES = 1_048_576


class CommandProvider:
    def __init__(self, config: Config, *, repo_root: Path | None = None) -> None:
        self.config = config
        self.repo_root = Path(repo_root or config.repo_root).resolve()

    def invoke(self, request: ProviderRequest) -> ProviderResult:
        if self.config.provider.command is None:
            raise ProviderError("provider.command is not configured", outcome="launch-error")
        cwd = self.repo_root
        if request.role in MUTATING_ROLES and self.config.provider.cwd == "spec":
            workdir = request.inputs.get("workdir")
            if isinstance(workdir, str):
                cwd = Path(workdir)
        mutating = request.role in MUTATING_ROLES
        timeouts = self.config.timeouts
        idle = timeouts.worker_idle_seconds if mutating else timeouts.model_idle_seconds
        wall = timeouts.worker_wall_seconds if mutating else timeouts.model_wall_seconds
        env = {
            **os.environ,
            "DAG_ROLE": request.role,
            "DAG_RUN_ID": request.run_id,
        }
        if request.spec_id:
            env["DAG_SPEC_ID"] = request.spec_id
        if request.task_id:
            env["DAG_TASK_ID"] = request.task_id
        outcome = run_process(
            self.config.provider.command,
            cwd=cwd,
            idle_timeout=idle,
            wall_timeout=wall,
            input_text=json.dumps(request.model_dump(by_alias=True, mode="json")),
            env=env,
            grace_seconds=timeouts.terminate_grace_seconds,
            confirm_seconds=timeouts.terminate_confirm_seconds,
        )
        if outcome.launch_error is not None:
            raise ProviderError(outcome.launch_error, outcome="launch-error")
        if not outcome.stop_confirmed:
            raise ProviderError(
                "provider process could not be proven stopped", outcome="ambiguous"
            )
        if outcome.timed_out:
            raise ProviderError(
                f"provider timed out after {outcome.duration_ms} ms", outcome="timeout"
            )
        if outcome.exit_code != 0:
            detail = outcome.stderr.strip() or outcome.stdout.strip() or "no output"
            raise ProviderError(
                f"provider exited {outcome.exit_code}: {detail}", outcome="launch-error"
            )
        if len(outcome.stdout.encode("utf-8")) > MAX_OUTPUT_BYTES:
            raise ProviderError("provider output exceeds maxOutputBytes", outcome="invalid-output")
        try:
            payload = json.loads(outcome.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderError(
                f"provider stdout is not a single JSON object: {exc}", outcome="invalid-output"
            ) from exc
        if not isinstance(payload, dict):
            raise ProviderError("provider response must be a JSON object", outcome="invalid-output")
        return ProviderResult(
            payload=payload,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            exit_code=outcome.exit_code,
            timed_out=outcome.timed_out,
        )
