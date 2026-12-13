"""Final report models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from dag.models.base import CamelModel
from dag.models.check import CheckResult


class FinalGateReport(CamelModel):
    status: Literal["passed", "failed", "omitted"]
    reason: str | None = None
    suite_run: int = Field(default=0, ge=0, le=2)
    fix_used: int = Field(default=0, ge=0, le=1)


class ReportArtifacts(CamelModel):
    run_dir: str
    state_path: str
    journal_path: str
    config_path: str
    conventions_path: str
    handoff_path: str
    logs_dir: str
    report_path: str


class SpecReport(CamelModel):
    id: str
    status: Literal["pending", "running", "done", "blocked", "failed"]
    commit_sha: str | None = None
    merge_commit_sha: str | None = None
    parked_branch: str | None = None
    blocked_by: list[str] = Field(default_factory=list)
    blocking_cause: str | None = None
    tier1_fixes_used: int = Field(ge=0, le=2)
    tier2_rebuilds_used: int = Field(ge=0, le=1)
    task_count: int = Field(ge=0)


class FinalReport(CamelModel):
    schema_version: Literal[1] = 1
    run_id: str
    run_status: Literal["planned", "running", "halted", "completed", "failed"]
    created_at: datetime
    finished_at: datetime
    base_commit_sha: str
    integration_head: str
    integration_branch: str
    specs: list[SpecReport] = Field(min_length=1)
    checks: list[CheckResult] = Field(default_factory=list)
    final_gate: FinalGateReport
    parked_branches: list[str] = Field(default_factory=list)
    post_mortems: list[str] = Field(default_factory=list)
    unresolved_errors: list[str] = Field(default_factory=list)
    effective_config_digest: str
    artifacts: ReportArtifacts
