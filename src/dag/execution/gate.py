"""Spec gate: current spec tests, global build, typecheck, prior spec tests, one rerun."""

from __future__ import annotations

from dataclasses import dataclass, field

from dag.artifacts import RunPaths
from dag.config import Config
from dag.git.repo import GitRepo
from dag.models.check import CheckResult
from dag.models.run_state import SpecNode
from dag.process.checks import run_check
from dag.state.journal import Journal


@dataclass
class GateResult:
    passed: bool
    checks: list[CheckResult] = field(default_factory=list)
    rerun: bool = False

    @property
    def failed_checks(self) -> list[CheckResult]:
        return [check for check in self.checks if check.outcome != "passed"]


GATE_CHECKS: list[tuple[str, str]] = [
    ("spec-tests", "spec_tests"),
    ("global-build", "global_build"),
    ("typecheck", "typecheck"),
    ("prior-spec-tests", "prior_spec_tests"),
]


def run_spec_gate(
    *,
    paths: RunPaths,
    repo: GitRepo,
    config: Config,
    spec: SpecNode,
    journal: Journal,
) -> GateResult:
    first = run_gate_pass(
        paths=paths,
        repo=repo,
        config=config,
        spec=spec,
        journal=journal,
        gate_run=1,
    )
    if all(check.outcome == "passed" for check in first):
        return GateResult(passed=True, checks=first, rerun=False)
    second = run_gate_pass(
        paths=paths,
        repo=repo,
        config=config,
        spec=spec,
        journal=journal,
        gate_run=2,
    )
    passed = all(check.outcome == "passed" for check in second)
    return GateResult(passed=passed, checks=[*first, *second], rerun=True)


def run_gate_pass(
    *,
    paths: RunPaths,
    repo: GitRepo,
    config: Config,
    spec: SpecNode,
    journal: Journal,
    gate_run: int,
    seen: set[tuple[str, ...]] | None = None,
) -> list[CheckResult]:
    checks: list[CheckResult] = []
    for kind, config_key in GATE_CHECKS:
        argv = config.resolve_check_cmd(config_key, spec.spec_dir, spec.id)
        if seen is not None and argv is not None:
            if tuple(argv) in seen:
                continue
            seen.add(tuple(argv))
        result = run_check(
            paths=paths,
            kind=kind,  # type: ignore[arg-type]
            argv=argv,
            cwd=repo.root,
            repo_root=repo.root,
            timeout_seconds=config.timeouts.check_seconds,
            spec_id=spec.id,
            gate_run=gate_run,
            grace_seconds=config.timeouts.terminate_grace_seconds,
            confirm_seconds=config.timeouts.terminate_confirm_seconds,
        )
        checks.append(result)
        journal.append(
            "check-recorded",
            {
                "checkId": result.check_id,
                "kind": result.kind,
                "gateRun": gate_run,
                "outcome": result.outcome,
                "exitCode": result.exit_code,
            },
            spec_id=spec.id,
        )
    return checks
