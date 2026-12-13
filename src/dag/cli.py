"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dag.artifacts import RunPaths
from dag.config import load_config
from dag.errors import EXIT_USAGE, DagError, StateError, UsageError
from dag.report import load_report
from dag.runner import Runner, RunResult, make_provider
from dag.state.store import read_state


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dag", description="Two-level JIT spec-to-build orchestrator")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="plan and build selected specs")
    build.add_argument("--spec", action="append", default=[], help="Spec Kit feature directory")
    build.add_argument("--run-id", default=None)
    build.add_argument("--plan-only", action="store_true")
    build.add_argument("--config", default=None)
    build.add_argument("--json", action="store_true")
    build.add_argument("--no-color", action="store_true")

    resume = sub.add_parser("resume", help="resume a named run")
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--config", default=None)
    resume.add_argument("--acknowledge-worker-stopped", action="store_true")
    resume.add_argument("--json", action="store_true")
    resume.add_argument("--no-color", action="store_true")

    status = sub.add_parser("status", help="show run status")
    status.add_argument("--run-id", required=True)
    status.add_argument("--json", action="store_true")
    status.add_argument("--config", default=None)

    report = sub.add_parser("report", help="print the final report")
    report.add_argument("--run-id", required=True)
    report.add_argument("--format", choices=["md", "json"], default="md")
    report.add_argument("--json", action="store_true")
    report.add_argument("--config", default=None)

    return parser


def _run_dir(args: argparse.Namespace) -> RunPaths:
    return RunPaths(Path.cwd(), args.run_id)


def _next_action(code: str) -> str:
    return {
        "LOCK_CONTENTION": "stop or verify the lock owner, then retry",
        "HALTED": "inspect the run evidence; resume with --acknowledge-worker-stopped only after verification",
        "PLANNING_REJECTED": "correct the selected specs or provider output, then start a new run",
        "CONFIG_ERROR": "fix the named configuration key and retry",
        "USAGE": "correct the command arguments and retry",
        "INPUT_ERROR": "fix the named input path or selection and retry",
        "SPEC_FAILED": "inspect report.json and the parked branches",
        "FINAL_GATE_FAILED": "inspect report.json and the final-fix branch evidence",
        "COMMIT_FAILED": (
            "fix the reported Git error (for example configure user.name and user.email in the "
            "run repository), then resume the run"
        ),
        "COMMIT_AMBIGUOUS": (
            "inspect HEAD and the staged tree, resolve the commit manually, then resume the run"
        ),
    }.get(code, "inspect the run directory for the recorded evidence")


def _error_payload(args: argparse.Namespace, exc: DagError) -> dict[str, Any]:
    run_id = getattr(args, "run_id", None)
    run_dir = None
    if run_id:
        try:
            run_dir = RunPaths(Path.cwd(), run_id).rel(RunPaths(Path.cwd(), run_id).run_dir)
        except DagError:
            run_dir = None
    return {
        "ok": False,
        "command": args.command,
        "code": exc.code,
        "message": str(exc),
        "runId": run_id,
        "runDir": run_dir,
        "details": exc.details,
        "nextAction": _next_action(exc.code),
    }


def _spec_summary(state: Any) -> list[dict[str, Any]]:
    return [
        {
            "id": spec.id,
            "status": spec.status,
            "commitSha": spec.commit_sha,
            "mergeCommitSha": spec.merge_commit_sha,
            "parkedBranch": spec.parked_branch,
            "blockedBy": spec.blocked_by,
            "blockingCause": spec.blocking_cause,
            "tier1FixesUsed": spec.tier1_fixes_used,
            "tier2RebuildsUsed": spec.tier2_rebuilds_used,
        }
        for spec in state.specs
    ]


def _build_command(args: argparse.Namespace) -> int:
    root = Path.cwd()
    config = load_config(args.config, repo_root=root)
    if not args.spec and args.run_id:
        paths = RunPaths(root, args.run_id)
        if paths.run_dir.exists():
            runner = Runner(repo_root=root, config=config, provider=make_provider(config, root))
            result = runner.resume(
                args.run_id, acknowledge_worker_stopped=False
            )
            return _emit_build(args, result)
    if not args.spec:
        raise UsageError("at least one --spec is required for a new run")
    runner = Runner(repo_root=root, config=config, provider=make_provider(config, root))
    result = runner.build(
        list(args.spec), run_id=args.run_id, plan_only=args.plan_only
    )
    return _emit_build(args, result)


def _emit_build(args: argparse.Namespace, result: RunResult) -> int:
    state = result.state
    payload: dict[str, Any] = {
        "ok": True,
        "command": "build",
        "runId": result.run_id,
        "runStatus": state.run_status,
        "integrationBranch": state.integration_branch,
        "integrationHead": state.integration_head,
        "runDir": result.paths.rel(result.paths.run_dir),
        "reportPath": result.paths.rel(result.paths.report_md_path),
        "planOnly": result.plan_only,
        "specs": _spec_summary(state),
    }
    if result.plan_only:
        payload["graph"] = result.graph
        payload["conventionsPath"] = result.paths.rel(result.paths.conventions_path)
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"{'Planned' if result.plan_only else 'Run'} {result.run_id}: "
            f"{state.run_status} on {state.integration_branch}"
        )
        for spec in state.specs:
            print(f"  {spec.id}: {spec.status}")
        if result.plan_only:
            print(f"  graph: {result.paths.rel(result.paths.spec_dag_path)}")
        elif result.paths.report_md_path.exists():
            print(f"  report: {result.paths.rel(result.paths.report_md_path)}")
    return result.exit_code


def _resume_command(args: argparse.Namespace) -> int:
    root = Path.cwd()
    config = load_config(args.config, repo_root=root)
    runner = Runner(repo_root=root, config=config, provider=make_provider(config, root))
    result = runner.resume(
        args.run_id, acknowledge_worker_stopped=args.acknowledge_worker_stopped
    )
    return _emit_build(args, result)


def _status_command(args: argparse.Namespace) -> int:
    paths = _run_dir(args)
    state = read_state(paths)
    payload = {
        "ok": True,
        "command": "status",
        "runId": state.run_id,
        "runStatus": state.run_status,
        "baseCommitSha": state.base_commit_sha,
        "baseBranch": state.base_branch,
        "integrationBranch": state.integration_branch,
        "integrationHead": state.integration_head,
        "haltReason": state.halt_reason,
        "unresolvedOperationId": state.unresolved_operation_id,
        "specs": _spec_summary(state),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"{state.run_id}: {state.run_status}")
        print(f"  integration: {state.integration_branch} @ {state.integration_head}")
        if state.halt_reason:
            print(f"  halt: {state.halt_reason}")
        for spec in state.specs:
            print(
                f"  {spec.id}: {spec.status} "
                f"(tier1={spec.tier1_fixes_used}, tier2={spec.tier2_rebuilds_used})"
            )
    return 0


def _report_command(args: argparse.Namespace) -> int:
    paths = _run_dir(args)
    if not paths.report_json_path.exists():
        state = read_state(paths)
        if state.run_status not in {"completed", "failed", "halted"}:
            raise StateError("report does not exist yet; the run is not terminal")
        raise StateError("report.json is missing for a terminal run")
    fmt = "json" if args.json else args.format
    if fmt == "json":
        report = load_report(paths)
        print(json.dumps(report.model_dump(by_alias=True, mode="json", exclude_none=True), indent=2))
    else:
        print(paths.report_md_path.read_text(encoding="utf-8"))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            return _build_command(args)
        if args.command == "resume":
            return _resume_command(args)
        if args.command == "status":
            return _status_command(args)
        if args.command == "report":
            return _report_command(args)
        parser.error(f"unknown command: {args.command}")
    except DagError as exc:
        if getattr(args, "json", False):
            print(json.dumps(_error_payload(args, exc), indent=2), file=sys.stdout)
        else:
            print(f"error [{exc.code}]: {exc}", file=sys.stderr)
            effective_run = exc.run_id or getattr(args, "run_id", None)
            if effective_run:
                print(f"run: {effective_run}", file=sys.stderr)
            print(f"next: {_next_action(exc.code)}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:  # pragma: no cover - unexpected surface
        print(f"internal error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
