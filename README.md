# Spec to Build Orchestrator

A Python orchestrator that builds software from Spec Kit feature specifications using a two-level, just-in-time DAG workflow.

## Project guidance

- [Engineering guardrails](agent_rules_engineering_guardrails.md)
- [V2 architecture and phased plan](v2_architecture_handoff_brief.md)
- [Schemas and LLM role contracts](v2_data_schemas_llm_role_contracts.md)
- [Current architecture v2.2](mermaid%20diagram.md.txt), [v2.1](specs/008-rebuild-regressions/architecture-v2.1.mmd) and [v2](specs/007-acceptance-integrity/architecture-v2.mmd)
- [Factory assessment and validation evidence](FACTORY-ASSESSMENT.md)
- [Acceptance integrity changes](specs/007-acceptance-integrity/spec.md)
- [Project constitution](.specify/memory/constitution.md)
- [Implementation plan](specs/001-spec-build-orchestrator/plan.md)
- [Task list](specs/001-spec-build-orchestrator/tasks.md)
- [Quickstart validation guide](specs/001-spec-build-orchestrator/quickstart.md)

## Spec-driven workflow

Spec Kit is initialized for Codex. The project workflows and templates are in `.specify/`, and project skills are in `.agents/skills/`.

1. Create a feature specification with `$speckit-specify`.
2. Create its implementation plan with `$speckit-plan`.
3. Generate tasks with `$speckit-tasks`.
4. Review the artifacts, then implement with `$speckit-implement`.

## Acceptance and review scope

Use a trusted checkout and independent product checks. OpenCode spec and task reviewers receive the supplied plan inputs without automatic tool approval. The adapter applies a child-only deny rule to their selected agent. Existing OPENCODE_CONFIG_CONTENT must be a JSON object when set. Verify permissions on your installed provider before relying on isolation. Planners, diff reviewers and writers can still use tools. Git mutation detection does not confine subprocesses, ignored files or external reads.

A halted review requires inspection. A blocked worker cannot pass on edits alone. After a tactical task fix the local check must pass before successors run. A final fix requires review against merged specs, distinct merged-spec gate commands and E2E. The original spec text must remain unchanged. Inspect omitted suites and unresolved errors even on a completed workflow.

## v2.2 recovery and verification

The [rebuild specification](specs/008-rebuild-regressions/spec.md) covers these changes.

- A verify task matching a configured spec gate argv exactly runs through the check runner without a coder. Inline programs using `-c` and other custom tasks retain their workers. Checks still produce logs and consume the same retry budget. Configure matching tasks for command-only work.
- On exhausted local checks and failed spec gates the runner retains the original Python test modules for named failing methods and pytest functions. After a Tier 2 reset, the original methods must pass on a temporary export of the rebuilt Git index before diff review. Missing or modified retained evidence blocks acceptance. Test modules are stored under the spec's `regressions/` directory and referenced by digest in run state.
- Replay targets standard `python -m unittest` failure lines with importable module, class and method names and pytest failure summaries with file-based node IDs. A failed parameterized pytest function runs with all parameters. Test sources must be UTF-8 and rooted in the checkout. It uses the runner's Python environment and tracked files. Other frameworks, import errors without a resolvable method, and non-test failures continue through the ordinary gates. Retention starts on new failures and cannot recover tests from previous runs retroactively.
- Post-mortems receive recent check outcomes and bounded diagnostic excerpts. The planner receives field limits and the post-mortem constraints. Both planning reviewers remain enabled.

## Installation

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# POSIX:   source .venv/bin/activate
pip install -e ".[dev]"
```

Python 3.12+ and Git 2.30+ are required.

## CLI

```text
dag build --spec <dir> [--spec <dir> ...] [--run-id <id>] [--plan-only] [--config <path>] [--json]
dag resume --run-id <id> [--config <path>] [--acknowledge-worker-stopped] [--json]
dag status --run-id <id> [--json]
dag report --run-id <id> [--format md|json] [--json]
```

Exit codes: `0` success or plan-only, `2` usage/config/input error, `3` planning rejected, `4` one or more specs failed or blocked, `5` final E2E gate failed, `6` halted/unresolved ambiguity, `7` controller lock contention.

`build --plan-only` locks and prints the reviewed spec DAG without creating an integration branch or invoking a worker. A normal build creates or reuses `integration/<run-id>`, builds each ready spec on `spec/<id>`, and leaves all completed work on the integration branch for human review. It never merges to the operator's original branch automatically.

## Configuration

Configuration is TOML from `--config`, `DAG_CONFIG`, or `.dag/config.toml`. Commands are argv lists executed with `shell=False`; required checks have no built-in defaults. See [contracts/config.md](specs/001-spec-build-orchestrator/contracts/config.md).

The default development configuration (`.dag/config.toml`) uses the real OpenCode CLI adapter:

```toml
[provider]
kind = "opencode"
model = "opencode-go/deepseek-v4.1-flash"   # set another model here, or omit and use DAG_OPENCODE_MODEL
# binary = "opencode"                        # set another executable, or omit and use DAG_OPENCODE_BIN
# read_only_agent = "plan"
# mutating_agent = "build"
```

The adapter is a normal command provider (`python -m dag.providers.opencode`) that reads one request JSON object on stdin and writes one structured response JSON object on stdout. Read-only roles run with the OpenCode `plan` agent; coder/fixer roles run with the `build` agent and may modify only the supplied workdir. The runner still owns every Git commit, merge, reset, and handoff, and it rejects read-only role mutations to tracked files and untracked non-ignored files by tree digest. Ignored paths are outside that digest; do not place secrets or trusted inputs where a read-only provider could rewrite an ignored file.

For deterministic dry runs and tests, use `.dag/config.fake.toml`, which keeps the scripted fake provider:

```bash
python -m dag build --spec specs/001-spec-build-orchestrator --plan-only \
  --config .dag/config.fake.toml --json
```

You can also use `provider.kind = "command"` with any adapter that implements [contracts/provider-adapter.md](specs/001-spec-build-orchestrator/contracts/provider-adapter.md).

### Live OpenCode smoke test

The deterministic suite never calls a real model. One opt-in test runs a real plan-only pass through OpenCode in a temporary Git repository:

```bash
DAG_LIVE_OPENCODE=1 python -m pytest tests/integration/test_live_opencode_plan_only.py -q
```

If `provider.model` is omitted, `DAG_OPENCODE_MODEL` selects the model; likewise `provider.binary` falls back to `DAG_OPENCODE_BIN`. An explicit config value wins.

## Run artifacts

Every run lives under `.dag/runs/<run-id>/`:

- `run-state.json` / `run-state.bak.json` — atomic durable state snapshot and previous snapshot for manual recovery; the backup is never auto-loaded because it may predate durable budget reservations or completed work
- `events.jsonl` — append-only intent/applied journal
- `effective-config.json` — frozen effective configuration and digest
- `shared-conventions.md`, `handoff.md` — locked conventions and append-only handoff
- `planning/spec-dag.json`, `shared-conventions.md` — locked plan
- `specs/<id>/` — ephemeral task plan, attempts, local check evidence (retained on failure)
- `postmortems/<id>.md` — failure diagnosis retained on containment
- `evidence/` and `logs/` — check/review evidence and run logs
- `report.md` / `report.json` — final report for every terminal state

## Local checks

```bash
python -m pytest -q
ruff check .
mypy src
```

The full acceptance procedure, including failure and restart boundaries, is in [quickstart.md](specs/001-spec-build-orchestrator/quickstart.md).
