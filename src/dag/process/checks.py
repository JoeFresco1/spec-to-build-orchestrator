"""Check execution with shell=False, timeouts, and durable evidence."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from dag.artifacts import RunPaths
from dag.models.base import digest_text
from dag.models.check import CheckKind, CheckOutcome, CheckResult
from dag.process.watchdog import run_process
from dag.state.store import write_json_atomic


def _evidence_paths(
    paths: RunPaths, check_id: str, *, spec_id: str | None
) -> tuple[Path, Path, Path]:
    if spec_id is not None:
        base = paths.spec_paths(spec_id).checks_dir / check_id
    else:
        base = paths.evidence_dir / "checks" / check_id
    base.mkdir(parents=True, exist_ok=True)
    return base, base / "stdout.log", base / "stderr.log"


def run_check(
    *,
    paths: RunPaths,
    kind: CheckKind,
    argv: list[str] | None,
    cwd: str | Path,
    repo_root: str | Path,
    timeout_seconds: float,
    spec_id: str | None = None,
    task_id: str | None = None,
    gate_run: int | None = None,
    idle_timeout_seconds: float | None = None,
    grace_seconds: float = 15.0,
    confirm_seconds: float = 5.0,
) -> CheckResult:
    check_id = str(uuid.uuid4())
    evidence_dir, stdout_path, stderr_path = _evidence_paths(paths, check_id, spec_id=spec_id)
    started = datetime.now(UTC)
    cwd_path = Path(cwd)
    repo_relative_cwd = _relative(cwd_path, Path(repo_root))
    if argv is None:
        stdout_path.write_text("", encoding="utf-8")
        stderr_path.write_text("check command is not configured\n", encoding="utf-8")
        result = CheckResult(
            check_id=check_id,
            kind=kind,
            spec_id=spec_id,
            task_id=task_id,
            argv=["<missing>"],
            cwd=repo_relative_cwd,
            started_at=started,
            ended_at=datetime.now(UTC),
            exit_code=None,
            outcome="missing",
            timed_out=False,
            duration_ms=0,
            stdout_path=_relative(stdout_path, Path(repo_root)),
            stderr_path=_relative(stderr_path, Path(repo_root)),
            gate_run=gate_run,
        )
        write_json_atomic(
            evidence_dir / "result.json",
            result.model_dump(by_alias=True, mode="json", exclude_none=True),
        )
        return result
    if not all(isinstance(part, str) for part in argv) or not argv:
        raise ValueError("argv must be a non-empty list of strings")
    outcome = run_process(
        argv,
        cwd=cwd_path,
        idle_timeout=idle_timeout_seconds or timeout_seconds,
        wall_timeout=timeout_seconds,
        grace_seconds=grace_seconds,
        confirm_seconds=confirm_seconds,
    )
    stdout_path.write_text(outcome.stdout, encoding="utf-8", errors="replace")
    stderr_path.write_text(outcome.stderr, encoding="utf-8", errors="replace")
    ended = datetime.now(UTC)
    if outcome.launch_error is not None:
        check_outcome: CheckOutcome = "unlaunchable"
        if not outcome.stderr:
            stderr_path.write_text(outcome.launch_error + "\n", encoding="utf-8")
    elif outcome.timed_out:
        check_outcome = "timeout"
    elif outcome.exit_code == 0:
        check_outcome = "passed"
    else:
        check_outcome = "failed"
    result = CheckResult(
        check_id=check_id,
        kind=kind,
        spec_id=spec_id,
        task_id=task_id,
        argv=argv,
        cwd=repo_relative_cwd,
        started_at=started,
        ended_at=ended,
        exit_code=outcome.exit_code,
        outcome=check_outcome,
        timed_out=outcome.timed_out,
        duration_ms=outcome.duration_ms,
        stdout_path=_relative(stdout_path, Path(repo_root)),
        stderr_path=_relative(stderr_path, Path(repo_root)),
        gate_run=gate_run,
    )
    write_json_atomic(
        evidence_dir / "result.json",
        result.model_dump(by_alias=True, mode="json", exclude_none=True),
    )
    return result


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path).replace("\\", "/")


def output_digest(text: str) -> str:
    return digest_text(text)
