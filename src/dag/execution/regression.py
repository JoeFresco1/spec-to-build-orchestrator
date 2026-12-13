"""Keep the original Python test assertions outside the branch a rebuild resets."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from dag.artifacts import RunPaths
from dag.config import Config
from dag.git.repo import GitRepo
from dag.models.base import digest_text
from dag.models.check import CheckResult
from dag.models.run_state import SpecNode
from dag.process.checks import run_check
from dag.state.journal import Journal
from dag.state.store import write_text_atomic

# unittest prints e.g. FAIL: test_filter (test_analysis.SnapshotTests.test_filter)
_UNIT = r"\w+(?:\.\w+){2,}"
_PYTEST = r"(?:[\w-]+/)*[\w-]+\.py(?:::\w+)+"


def _failed_names(root: Path, check: CheckResult) -> list[str]:
    if "unittest" in check.argv:
        output = (root / check.stderr_path).read_text(encoding="utf-8", errors="replace")
        return re.findall(rf"^(?:FAIL|ERROR): \w+ \(({_UNIT})\)", output, re.MULTILINE)
    if any(Path(arg).stem == "pytest" for arg in check.argv):
        output = (root / check.stdout_path).read_text(encoding="utf-8", errors="replace")
        # Strip parameter suffixes so every variant of the failing function reruns.
        return re.findall(
            rf"^(?:FAILED|ERROR) ({_PYTEST})", output.replace(chr(92), "/"), re.MULTILINE
        )
    return []


def _module(name: str) -> Path:
    if "::" in name:
        return Path(name.split("::", 1)[0])
    return Path(*name.split(".")[:-2]).with_suffix(".py")


def retain_failures(paths: RunPaths, spec: SpecNode, checks: list[CheckResult]) -> None:
    if spec.tier2_rebuilds_used:
        return
    for check in checks:
        if check.outcome != "failed":
            continue
        for name in _failed_names(paths.repo_root, check):
            if name in spec.regression_tests:
                continue
            source = paths.repo_root / _module(name)
            if not source.is_file() or not source.resolve().is_relative_to(
                paths.repo_root.resolve()
            ):
                continue
            text = source.read_text(encoding="utf-8")
            digest = digest_text(text)
            write_text_atomic(paths.spec_paths(spec.id).root / "regressions" / digest, text)
            spec.regression_tests[name] = digest


def replay_failures(
    repo: GitRepo, paths: RunPaths, spec: SpecNode, config: Config, journal: Journal
) -> str | None:
    # Different attempts can fail in different revisions of the same test module.
    groups: dict[tuple[str, str], list[str]] = {}
    for name, digest in spec.regression_tests.items():
        framework = "pytest" if "::" in name else "unittest"
        groups.setdefault((framework, digest), []).append(name)
    for (framework, digest), names in groups.items():
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or any(
            not re.fullmatch(_PYTEST if framework == "pytest" else _UNIT, name) for name in names
        ):
            return "Invalid retained regression metadata"
        saved = paths.spec_paths(spec.id).root / "regressions" / digest
        if not saved.is_file():
            return f"Missing retained regression for {names[0]}"
        source = saved.read_text(encoding="utf-8", errors="replace")
        if digest_text(source) != digest:
            return f"Changed retained regression for {names[0]}"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo.run(["checkout-index", "--all", f"--prefix={root.as_posix()}/"])
            for name in names:
                target = root / _module(name)
                if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
                    return f"Unsafe regression destination for {name}"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding="utf-8")
            result = run_check(
                paths=paths,
                kind="spec-tests",
                task_id="tier2-regression",
                argv=[sys.executable, "-B", "-m", framework, *names],
                cwd=root,
                repo_root=repo.root,
                spec_id=spec.id,
                timeout_seconds=config.timeouts.check_seconds,
                grace_seconds=config.timeouts.terminate_grace_seconds,
                confirm_seconds=config.timeouts.terminate_confirm_seconds,
            )
            journal.append(
                "check-recorded",
                {
                    "checkId": result.check_id,
                    "kind": result.kind,
                    "outcome": result.outcome,
                    "retainedTests": names,
                },
                spec_id=spec.id,
            )
            log = result.stdout_path if framework == "pytest" else result.stderr_path
            output = (repo.root / log).read_text(encoding="utf-8", errors="replace")
            if result.outcome != "passed" or re.search(
                r"skipped=|Ran 0 tests|\d+ (?:skipped|xfailed)", output
            ):
                return f"Tier 2 regression failed for {names}: {log}"
    return None
