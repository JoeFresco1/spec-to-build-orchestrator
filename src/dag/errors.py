"""Typed error hierarchy and CLI exit-code mapping."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_PLANNING = 3
EXIT_SPEC_FAILED = 4
EXIT_FINAL_GATE = 5
EXIT_HALTED = 6
EXIT_LOCKED = 7


@dataclass
class DagError(Exception):
    """Base error carrying a stable code and actionable context."""

    code: str
    message: str
    exit_code: int = EXIT_USAGE
    run_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.message


class UsageError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="USAGE", message=message, exit_code=EXIT_USAGE, **kwargs)


class ConfigError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="CONFIG_ERROR", message=message, exit_code=EXIT_USAGE, **kwargs)


class InputError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="INPUT_ERROR", message=message, exit_code=EXIT_USAGE, **kwargs)


class PlanningError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="PLANNING_REJECTED", message=message, exit_code=EXIT_PLANNING, **kwargs)


class SpecFailure(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="SPEC_FAILED", message=message, exit_code=EXIT_SPEC_FAILED, **kwargs)


class FinalGateError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="FINAL_GATE_FAILED", message=message, exit_code=EXIT_FINAL_GATE, **kwargs)


class HaltError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="HALTED", message=message, exit_code=EXIT_HALTED, **kwargs)


class LockContentionError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(
            code="LOCK_CONTENTION", message=message, exit_code=EXIT_LOCKED, **kwargs
        )


class WorkerStopUnconfirmedError(HaltError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(message=message, **kwargs)
        self.code = "WORKER_STOP_UNCONFIRMED"


class ProviderError(DagError):
    def __init__(self, message: str, *, outcome: str = "invalid-output", **kwargs: Any) -> None:
        super().__init__(code="PROVIDER_ERROR", message=message, exit_code=EXIT_HALTED, **kwargs)
        self.outcome = outcome


class GitError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="GIT_ERROR", message=message, exit_code=EXIT_HALTED, **kwargs)


class GitCommitError(GitError):
    """A failed ``git commit`` with a proven or unproven result.

    ``known`` is True only when the repository proves that ``HEAD`` did not move and
    no commit exists. Anything else is ambiguous and must never be auto-resolved.
    """

    def __init__(self, message: str, *, known: bool, head: str) -> None:
        super().__init__(message)
        self.code = "COMMIT_FAILED" if known else "COMMIT_AMBIGUOUS"
        self.known = known
        self.head = head
        self.details = {"known": known, "head": head}


class StateError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="STATE_ERROR", message=message, exit_code=EXIT_HALTED, **kwargs)


class LedgerError(DagError):
    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(code="REPAIR_EXHAUSTED", message=message, exit_code=EXIT_SPEC_FAILED, **kwargs)
