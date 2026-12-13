"""OpenCode CLI provider adapter.

The deterministic orchestrator invokes this module as a command provider. It reads
one :class:`~dag.providers.base.ProviderRequest` JSON object from stdin, translates
the request into a role-specific OpenCode CLI invocation, extracts the assistant's
structured JSON response from the ``--format json`` event stream, and writes exactly
one JSON object to stdout. Diagnostics go to stderr so the command-provider contract
is preserved.

The adapter owns no orchestration decisions. It never schedules, retries, merges,
resets, or changes branches. Read-only roles get the OpenCode ``plan`` agent and an
explicit no-write instruction; repo-mutating roles get the ``build`` agent and may
edit only the supplied workdir. The runner still verifies the tree digest for
read-only roles and owns all Git operations.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from dag.process.watchdog import ProcessOutcome, run_process
from dag.providers.base import MUTATING_ROLES, ProviderRequest

DEFAULT_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_BINARY = "opencode"
DEFAULT_READ_ONLY_AGENT = "plan"
DEFAULT_MUTATING_AGENT = "build"
MAX_EVENT_LINE_BYTES = 4 * 1024 * 1024
ACTIVITY_HEARTBEAT_SECONDS = 0.5
PLAN_REVIEWS = frozenset({"spec-reviewer", "task-reviewer"})


class AdapterError(Exception):
    """Base adapter failure that must not corrupt the stdout JSON contract."""


class AdapterLaunchError(AdapterError):
    """The OpenCode executable could not be launched or was stopped unexpectedly."""


class AdapterProcessError(AdapterError):
    """OpenCode exited non-zero."""

    def __init__(self, exit_code: int | None, detail: str) -> None:
        super().__init__(detail)
        self.exit_code = exit_code
        self.detail = detail


_RESPONSE_SCHEMAS: dict[str, str] = {
    "spec-planner": (
        '{"schemaVersion":1,"specs":[{"id":"<selected spec id>",'
        '"specDir":"<exact repo-relative spec directory>","dependsOn":["<spec id>"]}],'
        '"conventionsMarkdown":"<one-page markdown>"}'
    ),
    "spec-reviewer": (
        '{"schemaVersion":1,"reviewerRole":"<reviewerRole from inputs>",'
        '"approved":true|false,"issues":[{"severity":"high"|"medium"|"low",'
        '"targetId":"<id>","summary":"<issue>","suggestedFix":"<fix>"}],'
        '"summary":"<short summary>"}'
    ),
    "task-planner": (
        '{"schemaVersion":1,"tasks":[{"id":"<task id>","type":"build"|"verify",'
        '"title":"<title>","description":"<description>","dependsOn":["<task id>"],'
        '"localCheckCmd":["<argv>", "..."],"acceptanceCriteria":["<criterion>"]}]}'
    ),
    "task-reviewer": (
        '{"schemaVersion":1,"reviewerRole":"<reviewerRole from inputs>",'
        '"approved":true|false,"issues":[{"severity":"high"|"medium"|"low",'
        '"targetId":"<id>","summary":"<issue>","suggestedFix":"<fix>"}],'
        '"summary":"<short summary>"}'
    ),
    "coder": (
        '{"schemaVersion":1,"summary":"<what changed>",'
        '"changedFiles":["<repo-relative path>"],'
        '"testsRun":[{"argv":["<argv>", "..."],"exitCode":0}],'
        '"blockedReason":null|"<reason>"}'
    ),
    "tier1-fixer": (
        '{"schemaVersion":1,"summary":"<fix>","rootCause":"<root cause>",'
        '"changedFiles":["<repo-relative path>"]}'
    ),
    "postmortem": (
        '{"schemaVersion":1,"rootCause":"<root cause>","constraints":["<hard constraint>"],'
        '"markdown":"<concise post-mortem markdown>"}'
    ),
    "diff-reviewer": (
        '{"schemaVersion":1,"approved":true|false,"summary":"<summary>",'
        '"issues":[{"severity":"high"|"medium"|"low","targetId":"<path>",'
        '"summary":"<issue>","suggestedFix":"<fix>"}],'
        '"antiCheating":{"weakenedTests":false,"skippedTests":false,'
        '"typeOrLintBypass":false,"mockedCodeUnderTest":false}}'
    ),
    "final-fixer": (
        '{"schemaVersion":1,"summary":"<fix>","rootCause":"<root cause>",'
        '"changedFiles":["<repo-relative path>"]}'
    ),
}

_ROLE_GUIDANCE: dict[str, str] = {
    "spec-planner": (
        "Return a dependency DAG containing every selected spec exactly once. Use the exact "
        "repo-relative specDir values from the inputs. Foundations first. No unknown IDs, no "
        "self-dependencies, and no cycles. Keep conventionsMarkdown to approximately one page."
    ),
    "spec-reviewer": (
        "Review only cross-spec ordering and hard contradictions. Set reviewerRole to the exact "
        "reviewerRole in the inputs. Approved may be true with no high-severity issues."
    ),
    "task-planner": (
        "Return 1-60 vertical tasks. Include tests with small changes. All build and verify "
        "tasks need an executable argv localCheckCmd. Each check must be "
        "executable using only that task and its dependsOn. Put cross-task acceptance in verify tasks."
    ),
    "task-reviewer": (
        "Review coverage and ordering/testability only. Set reviewerRole to the exact "
        "reviewerRole in the inputs. Flag forward references and unverifiable acceptance as high."
    ),
    "coder": (
        "Implement only the supplied task in the current checkout. Make the declared local check "
        "pass and leave the changes in the working tree. Do not commit, checkout, merge, rebase, "
        "reset, or run any command that changes branches or history."
    ),
    "tier1-fixer": (
        "Fix the root cause of the recorded failure in the current checkout. Use the failure logs "
        "and every prior attempt diff. Do not weaken tests, delete assertions, skip tests, add type "
        "or lint suppressions, or bypass checks. Do not commit or change branches/history."
    ),
    "postmortem": (
        "Diagnose the architectural or sequencing root cause from the evidence. Return concise, "
        "actionable constraints for a clean-slate replan. Do not modify the repository."
    ),
    "diff-reviewer": (
        "Review the supplied diff for spec coverage. Reject weakened/deleted assertions, skipped "
        "or xfailed tests, type/lint suppressions, and mocks of the code under test. Set every "
        "antiCheating flag accurately; approved may be true only when all four are false and no "
        "high-severity issue remains."
    ),
    "final-fixer": (
        "Fix the final end-to-end failure on the temporary final-fix checkout. Do not weaken "
        "tests or bypass checks. Do not commit or change branches/history."
    ),
}


def _configure_utf8_stdio() -> None:
    """Make the JSON stdin/stdout contract independent of the host locale.

    The runner decodes this adapter's pipes as UTF-8. Python, however, picks the
    console code page for ``sys.stdin``/``sys.stdout`` on Windows, so a valid
    model response containing a character outside that code page (for example
    ``→`` under cp1252) would crash while being printed. Reconfigure the
    standard streams before any request is read or any response is written.
    """

    for stream, errors in (
        (sys.stdin, "replace"),
        (sys.stdout, "strict"),
        (sys.stderr, "backslashreplace"),
    ):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors=errors)
        except (ValueError, OSError):
            continue


def _resolve_model(explicit: str | None) -> str:
    return explicit or os.environ.get("DAG_OPENCODE_MODEL") or DEFAULT_MODEL


def _resolve_agent(explicit: str | None, default: str) -> str:
    return explicit or default


def _resolve_binary(explicit: str | None) -> str:
    candidate = explicit or os.environ.get("DAG_OPENCODE_BIN") or DEFAULT_BINARY
    resolved = shutil.which(candidate)
    return resolved or candidate


def _resolve_workdir(request: ProviderRequest) -> Path:
    raw = request.inputs.get("workdir")
    if isinstance(raw, str) and raw.strip():
        path = Path(raw).expanduser()
        if not path.is_dir():
            raise AdapterError(f"provider workdir is not a directory: {path}")
        return path.resolve()
    return Path.cwd().resolve()


def _boundary_text(request: ProviderRequest, workdir: Path) -> str:
    if request.role in PLAN_REVIEWS:
        return (
            "READ-ONLY ROLE: use only the supplied plan and inputs. Tools are disabled. "
            "Review independently without consulting peer findings or previous runs. "
            "Do not guess repository facts that are absent from the inputs."
        )
    if request.role in MUTATING_ROLES:
        return (
            f"You may modify files only under the supplied workdir ({workdir}). Do not create or "
            "modify files outside it. Do not run git commit, git checkout, git merge, git rebase, "
            "git reset, or any command that changes branches or history; the orchestrator owns "
            "commits, merges, resets, and handoff state. You may run tests and read-only commands."
        )
    return (
        "READ-ONLY ROLE: do not create, edit, delete, move, or copy files, including temporary "
        "files. Do not run shell commands that change the working tree, Git state, or system state. "
        "You may read files and run read-only inspection commands. Return only analysis as JSON."
    )


def _message(request: ProviderRequest, workdir: Path) -> str:
    schema = _RESPONSE_SCHEMAS.get(request.role)
    if schema is None:
        raise AdapterError(f"unknown provider role: {request.role}")
    reviewer_role = request.inputs.get("reviewerRole")
    reviewer_line = ""
    if request.role in {"spec-reviewer", "task-reviewer"}:
        reviewer_line = (
            f'\nThe reviewerRole value MUST be exactly {reviewer_role!r} as supplied in the inputs.'
        )
    inputs = json.dumps(request.inputs, indent=2, ensure_ascii=False, sort_keys=True)
    context = (
        f"Request context: role={request.role}; runId={request.run_id}; "
        f"specId={request.spec_id}; taskId={request.task_id}; attempt={request.attempt}."
    )
    return (
        f"You are the {request.role} role in a deterministic spec-to-build orchestrator.\n"
        f"{context}\n\n"
        "Respond with exactly one JSON object and nothing else. Do not use a markdown fence and "
        "do not add commentary before or after the object. Unknown fields are rejected.\n"
        f"Required JSON shape: {schema}\n"
        f"Role guidance: {_ROLE_GUIDANCE[request.role]}{reviewer_line}\n\n"
        f"Workspace boundary: {_boundary_text(request, workdir)}\n\n"
        f"Task instructions:\n{request.prompt}\n\n"
        f"Role inputs (JSON):\n{inputs}\n"
    )


def _event_text(event: Any) -> str | None:
    if not isinstance(event, dict):
        return None
    part = event.get("part")
    if isinstance(part, dict):
        text = part.get("text")
        if part.get("type") == "text" and isinstance(text, str):
            return text
        if part.get("type") == "error":
            message = part.get("message") or part.get("error") or part
            return f"__OPENCODE_ERROR__:{message}"
    text = event.get("text")
    if event.get("type") == "text" and isinstance(text, str):
        return text
    if event.get("type") == "error":
        message = event.get("message") or event.get("error") or event
        return f"__OPENCODE_ERROR__:{message}"
    return None


def _decode_json_object(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if not stripped:
        return None
    candidates: list[str] = []
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fenced is not None:
        candidates.append(fenced.group(1))
    candidates.append(stripped)
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    decoder = json.JSONDecoder()
    for index, char in enumerate(stripped):
        if char != "{":
            continue
        try:
            value, _end = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def extract_structured_response(stdout: str) -> dict[str, Any] | None:
    """Extract the assistant's JSON object from an OpenCode event stream.

    OpenCode's ``run --format json`` emits one JSON event per line. Text parts may
    arrive in more than one event, so the last text segment is tried first and the
    combined text is used as a fallback. A bare JSON object (for example from a
    stub executable or a future OpenCode format) is also accepted.
    """

    stripped = stdout.strip()
    if not stripped:
        return None
    direct = _decode_json_object(stripped)
    if direct is not None and not _looks_like_event(direct):
        return direct
    texts: list[str] = []
    errors: list[str] = []
    for line in stripped.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            texts.append(line)
            continue
        text = _event_text(event)
        if text is None:
            continue
        if text.startswith("__OPENCODE_ERROR__:"):
            errors.append(text.removeprefix("__OPENCODE_ERROR__:"))
        elif text.strip():
            texts.append(text)
    for text in reversed(texts):
        candidate = _decode_json_object(text)
        if candidate is not None:
            return candidate
    if texts:
        candidate = _decode_json_object("\n".join(texts))
        if candidate is not None:
            return candidate
    if errors and not texts:
        raise AdapterError("OpenCode reported an error: " + "; ".join(errors))
    return None


def _looks_like_event(value: dict[str, Any]) -> bool:
    return "type" in value and "part" in value


def _build_argv(
    *,
    binary: str,
    model: str,
    agent: str,
    request: ProviderRequest,
    extra_args: Sequence[str],
) -> list[str]:
    argv = [
        binary,
        "run",
        "--standalone",
        "--format",
        "json",
        "--model",
        model,
        "--agent",
        agent,
        *([] if request.role in PLAN_REVIEWS else ["--auto"]),
        "--archived",
        "--title",
        f"dag {request.role} {request.run_id}",
    ]
    argv.extend(extra_args)
    # The prompt is written to stdin. This keeps multi-line prompts and diffs
    # intact on Windows npm shims (opencode.cmd), which would otherwise split a
    # multi-line argv element while forwarding it.
    return argv


class _ActivityHeartbeat:
    """Relay nested progress to the supervisor without leaking provider content."""

    def __init__(self, role: str) -> None:
        self._role = role
        self._last = 0.0
        self._lock = threading.Lock()

    def __call__(self, stream: str, _line: str) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last < ACTIVITY_HEARTBEAT_SECONDS:
                return
            self._last = now
            with suppress(OSError, ValueError):
                print(
                    f"opencode adapter: {self._role} activity ({stream})",
                    file=sys.stderr,
                    flush=True,
                )


def _child_env(request: ProviderRequest, agent: str) -> dict[str, str]:
    env = dict(os.environ)
    if request.role in PLAN_REVIEWS:
        try:
            config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
            settings = config.setdefault("agent", {}).setdefault(agent, {})
            settings["permission"] = {"*": "deny"}
        except (ValueError, AttributeError, TypeError) as exc:
            raise AdapterError("invalid inline OpenCode configuration for plan review") from exc
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
    return env


def _invoke(
    *,
    binary: str,
    model: str,
    agent: str,
    workdir: Path,
    request: ProviderRequest,
    extra_args: Sequence[str],
    idle_timeout: float,
    wall_timeout: float,
) -> ProcessOutcome:
    argv = _build_argv(
        binary=binary,
        model=model,
        agent=agent,
        request=request,
        extra_args=extra_args,
    )
    heartbeat = _ActivityHeartbeat(request.role)
    heartbeat("start", "")
    outcome = run_process(
        argv,
        cwd=workdir,
        idle_timeout=idle_timeout if idle_timeout > 0 else math.inf,
        wall_timeout=wall_timeout if wall_timeout > 0 else math.inf,
        input_text=_message(request, workdir),
        env=_child_env(request, agent),
        grace_seconds=15.0,
        confirm_seconds=5.0,
        on_activity=heartbeat,
    )
    if outcome.launch_error is not None:
        raise AdapterLaunchError(outcome.launch_error)
    if not outcome.stop_confirmed:
        raise AdapterLaunchError("OpenCode process could not be proven stopped")
    if outcome.timed_out:
        raise AdapterLaunchError(
            f"OpenCode timed out after {outcome.duration_ms} ms"
            + (" (idle)" if outcome.idle_timed_out else " (wall clock)")
        )
    if outcome.exit_code != 0:
        detail = outcome.stderr.strip() or outcome.stdout.strip() or "no output"
        raise AdapterProcessError(
            outcome.exit_code, f"OpenCode exited {outcome.exit_code}: {detail}"
        )
    if len(outcome.stdout.encode("utf-8")) > MAX_EVENT_LINE_BYTES:
        raise AdapterError("OpenCode output exceeds the adapter event limit")
    return outcome


def invoke_request(
    request: ProviderRequest,
    *,
    binary: str | None = None,
    model: str | None = None,
    read_only_agent: str | None = None,
    mutating_agent: str | None = None,
    extra_args: Sequence[str] = (),
    idle_timeout: float = 0.0,
    wall_timeout: float = 0.0,
) -> dict[str, Any] | None:
    """Run one role request through OpenCode and return its structured JSON object."""

    workdir = _resolve_workdir(request)
    mutating = request.role in MUTATING_ROLES
    agent = _resolve_agent(
        mutating_agent if mutating else read_only_agent,
        DEFAULT_MUTATING_AGENT if mutating else DEFAULT_READ_ONLY_AGENT,
    )
    outcome = _invoke(
        binary=_resolve_binary(binary),
        model=_resolve_model(model),
        agent=agent,
        workdir=workdir,
        request=request,
        extra_args=extra_args,
        idle_timeout=idle_timeout,
        wall_timeout=wall_timeout,
    )
    return extract_structured_response(outcome.stdout)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m dag.providers.opencode",
        description="OpenCode CLI adapter for the DAG command-provider contract",
    )
    parser.add_argument("--binary", default=None, help="OpenCode executable (default: opencode)")
    parser.add_argument(
        "--model",
        default=None,
        help=f"OpenCode model in provider/model form (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--read-only-agent",
        default=None,
        help=f"agent for read-only roles (default: {DEFAULT_READ_ONLY_AGENT})",
    )
    parser.add_argument(
        "--mutating-agent",
        default=None,
        help=f"agent for repo-mutating roles (default: {DEFAULT_MUTATING_AGENT})",
    )
    parser.add_argument(
        "--opencode-arg",
        action="append",
        default=[],
        help="extra argument passed to the OpenCode run command; repeat as needed",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=0.0,
        help="optional internal idle timeout in seconds; 0 means rely on the outer watchdog",
    )
    parser.add_argument(
        "--wall-timeout",
        type=float,
        default=0.0,
        help="optional internal wall-clock timeout in seconds; 0 means rely on the outer watchdog",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8_stdio()
    args = _parser().parse_args(argv)
    raw = sys.stdin.read()
    try:
        request = ProviderRequest.model_validate_json(raw)
    except ValueError as exc:
        print(f"opencode adapter: invalid provider request: {exc}", file=sys.stderr)
        return 2
    try:
        payload = invoke_request(
            request,
            binary=args.binary,
            model=args.model,
            read_only_agent=args.read_only_agent,
            mutating_agent=args.mutating_agent,
            extra_args=list(args.opencode_arg),
            idle_timeout=args.idle_timeout,
            wall_timeout=args.wall_timeout,
        )
    except AdapterProcessError as exc:
        print(f"opencode adapter: {exc.detail}", file=sys.stderr)
        return exc.exit_code if exc.exit_code else 1
    except AdapterError as exc:
        print(f"opencode adapter: {exc}", file=sys.stderr)
        return 2
    if payload is None:
        print(
            "opencode adapter: OpenCode produced no structured JSON object; "
            "the command provider will record invalid-output",
            file=sys.stderr,
        )
        return 0
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
