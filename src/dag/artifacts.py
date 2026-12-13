"""Run-directory layout and safe path resolution."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from dag.errors import UsageError

RUN_ID_RE = re.compile(r"^run-[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class RunPaths:
    repo_root: Path
    run_id: str

    def __post_init__(self) -> None:
        if not RUN_ID_RE.match(self.run_id) or len(self.run_id) > 68:
            raise UsageError(f"invalid run ID: {self.run_id!r}")

    @property
    def run_dir(self) -> Path:
        return self.repo_root / ".dag" / "runs" / self.run_id

    @property
    def state_path(self) -> Path:
        return self.run_dir / "run-state.json"

    @property
    def backup_state_path(self) -> Path:
        return self.run_dir / "run-state.bak.json"

    @property
    def journal_path(self) -> Path:
        return self.run_dir / "events.jsonl"

    @property
    def lock_path(self) -> Path:
        return self.run_dir / "controller.lock"

    @property
    def effective_config_path(self) -> Path:
        return self.run_dir / "effective-config.json"

    @property
    def conventions_path(self) -> Path:
        return self.run_dir / "shared-conventions.md"

    @property
    def handoff_path(self) -> Path:
        return self.run_dir / "handoff.md"

    @property
    def report_json_path(self) -> Path:
        return self.run_dir / "report.json"

    @property
    def report_md_path(self) -> Path:
        return self.run_dir / "report.md"

    @property
    def planning_dir(self) -> Path:
        return self.run_dir / "planning"

    @property
    def spec_dag_path(self) -> Path:
        return self.planning_dir / "spec-dag.json"

    @property
    def spec_dir(self) -> Path:
        return self.run_dir / "specs"

    @property
    def evidence_dir(self) -> Path:
        return self.run_dir / "evidence"

    @property
    def postmortems_dir(self) -> Path:
        return self.run_dir / "postmortems"

    @property
    def logs_dir(self) -> Path:
        return self.run_dir / "logs"

    def spec_paths(self, spec_id: str) -> SpecPaths:
        return SpecPaths(self, spec_id)

    def ensure(self) -> None:
        for path in (
            self.run_dir,
            self.planning_dir,
            self.spec_dir,
            self.evidence_dir / "checks",
            self.evidence_dir / "reviews",
            self.postmortems_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.repo_root.resolve()).as_posix()
        except ValueError:
            return str(path).replace("\\", "/")


@dataclass(frozen=True)
class SpecPaths:
    run: RunPaths
    spec_id: str

    @property
    def root(self) -> Path:
        return self.run.spec_dir / self.spec_id

    @property
    def task_plan_path(self) -> Path:
        return self.root / "task-plan.json"

    @property
    def attempts_path(self) -> Path:
        return self.root / "attempts.jsonl"

    @property
    def checks_dir(self) -> Path:
        return self.root / "checks"

    @property
    def reviews_dir(self) -> Path:
        return self.root / "task-reviews"

    @property
    def postmortem_path(self) -> Path:
        return self.run.postmortems_dir / f"{self.spec_id}.md"

    def ensure(self) -> None:
        for path in (self.root, self.checks_dir, self.reviews_dir):
            path.mkdir(parents=True, exist_ok=True)
