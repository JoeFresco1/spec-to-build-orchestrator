"""Post-mortem generation, validation, and persistence."""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass
from pathlib import Path

from dag.artifacts import RunPaths
from dag.errors import ProviderError
from dag.git.repo import GitRepo
from dag.models.base import utcnow
from dag.models.check import CheckResult
from dag.models.run_state import SpecNode
from dag.providers.base import PostMortemResponse, Provider, ProviderRequest, validate_response
from dag.state.store import write_text_atomic

_TAIL_BYTES = 65536
_TAIL_CHARS = 800


@dataclass
class PostMortemResult:
    markdown: str
    constraints: list[str]
    path: Path


def _read_tail(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - _TAIL_BYTES))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return text[-_TAIL_CHARS:].strip()


def _check_summaries(paths: RunPaths, spec_id: str) -> list[str]:
    """Keep recent check outcomes and bounded log tails from this spec alone."""
    checks: list[tuple[CheckResult, Path]] = []
    for result in paths.spec_paths(spec_id).checks_dir.glob("*/result.json"):
        try:
            check = CheckResult.model_validate_json(result.read_bytes())
        except (OSError, ValueError):
            continue
        if check.spec_id == spec_id:
            checks.append((check, result.parent))
    checks.sort(key=lambda item: item[0].started_at)
    summaries = []
    for check, directory in checks[-24:]:
        label = f"{check.kind} {check.task_id or ''} gateRun={check.gate_run}"
        parts = [f"{check.started_at.isoformat()} [{check.outcome}] {label} exit={check.exit_code}"]
        for stream in ("stdout", "stderr"):
            tail = _read_tail(directory / f"{stream}.log")
            if tail:
                parts.append(f"{stream} tail:\n{tail}")
        summaries.append("\n".join(parts))
    return summaries


def generate_postmortem(
    *,
    repo: GitRepo,
    paths: RunPaths,
    provider: Provider,
    run_id: str,
    spec: SpecNode,
    diff: str,
    failure_logs: str,
    attempt_summaries: list[str],
    kind: str = "tier2",
) -> PostMortemResult:
    spec_markdown = ""
    with contextlib.suppress(OSError):
        spec_markdown = (repo.root / spec.spec_dir / "spec.md").read_text(encoding="utf-8")
    summaries = [*attempt_summaries, *_check_summaries(paths, spec.id)]
    request = ProviderRequest(
        request_id=str(uuid.uuid4()),
        role="postmortem",
        run_id=run_id,
        spec_id=spec.id,
        prompt=(
            "Write a concise failure post-mortem and hard constraints for a clean-slate replan. "
            "Diagnose the architectural or sequencing root cause, not just symptoms. Use the "
            "recorded check attempts in chronological order to distinguish successive failed "
            "assertions, reruns and unverified conclusions. If evidence is absent or "
            "inconclusive, say so explicitly and constrain the replan against the uncertainty. "
            "Return PostMortemResponse JSON: {schemaVersion:1, rootCause, constraints:[...], "
            "markdown}."
        ),
        inputs={
            "kind": kind,
            "spec": {"id": spec.id, "markdown": spec_markdown},
            "diff": diff,
            "failureLogs": failure_logs,
            "attemptSummaries": summaries,
            "workdir": str(repo.root),
        },
        constraints={"noShell": True, "readOnly": True, "maxOutputBytes": 1048576},
    )
    before = repo.tree_digest()
    result = provider.invoke(request)
    if repo.tree_digest() != before:
        raise ProviderError("post-mortem model modified the repository", outcome="invalid-output")
    validated = validate_response("postmortem", result.payload)
    assert isinstance(validated, PostMortemResponse)
    if not validated.markdown.strip():
        raise ProviderError("post-mortem markdown is empty", outcome="invalid-output")
    path = paths.spec_paths(spec.id).postmortem_path
    markdown = validated.markdown
    if validated.constraints:
        markdown += "\n\n## Rebuild constraints\n" + "\n".join(
            f"- {item}" for item in validated.constraints
        )
    write_text_atomic(path, markdown)
    return PostMortemResult(
        markdown=markdown,
        constraints=list(validated.constraints),
        path=path,
    )


def write_deterministic_postmortem(
    *,
    paths: RunPaths,
    spec_id: str,
    reason: str,
    details: list[str],
    title: str = "Containment post-mortem",
) -> Path:
    path = paths.spec_paths(spec_id).postmortem_path
    lines = [
        f"# Post-mortem: {spec_id}",
        "",
        f"**Phase**: {title}",
        "",
        f"**Cause**: {reason}",
        "",
        "## Evidence",
        "",
        *[f"- {detail}" for detail in details],
        "",
        "## Constraints for any future replan",
        "",
        "- Do not repeat the invalid plan or structural error recorded above.",
        "- Re-read the spec and the live repository before proposing tasks.",
        "",
        f"_Recorded {utcnow().isoformat()}_",
        "",
    ]
    write_text_atomic(path, "\n".join(lines))
    return path
