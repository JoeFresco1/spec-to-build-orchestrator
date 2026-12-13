# Provider Adapter Contract

The orchestrator invokes models and repo-mutating workers only through a `Provider`. The control plane never parses free-form prose and never lets a provider schedule, retry, merge, or transition state.

## Protocol

```python
class Provider(Protocol):
    def invoke(self, request: ProviderRequest) -> ProviderResponse: ...
```

`CommandProvider` implements the protocol by spawning the configured argv with `shell=False`, writing one JSON request to stdin, and reading one JSON response from stdout. `FakeProvider` returns scripted responses from a fixture.

### Shipped OpenCode adapter

`provider.kind = "opencode"` selects `python -m dag.providers.opencode` behind the same command contract. The adapter:

- reads and validates one `ProviderRequest` JSON object from stdin;
- selects the OpenCode `plan` agent for read-only roles and the `build` agent for `coder`, `tier1-fixer`, and `final-fixer`;
- appends the role-specific response schema, hard rules, and `inputs` JSON to the request prompt, then sends the whole prompt to `opencode run` on **stdin** (not argv) so multi-line diffs survive Windows npm shims;
- runs `opencode run --standalone --format json --model <model> --agent <agent> --auto --archived`, parses the JSON event stream, and extracts the final assistant JSON object;
- writes exactly that one JSON object to stdout. Diagnostics, including malformed-output explanations, go to stderr;
- never commits, merges, resets, or checks out; Git remains entirely in the deterministic runner.

The model is configurable with `provider.model`, or with `DAG_OPENCODE_MODEL` when that key is omitted; `opencode-go/deepseek-v4.1-flash` is the example/default, not a hard requirement. `provider.binary`/`DAG_OPENCODE_BIN` follow the same precedence, and `provider.read_only_agent`, `provider.mutating_agent`, and `provider.extra_args` are also configurable. The adapter uses the outer `model_*`/`worker_*` watchdog; it does not retry.

### Process Rules

- The role is passed both in the request body and in the `DAG_ROLE` environment variable.
- stdout must contain exactly one JSON object and nothing else. Diagnostics go to stderr.
- Exit code must be 0. Non-zero exit is `launch-error`; unparsable/oversized stdout is `invalid-output`.
- `cwd` is the repository root for read-only roles and the `spec/<id>` checkout for repo-mutating roles (coder, Tier 1 fixer, final fixer).
- Read-only roles must not modify the repository. The runner verifies the tree is unchanged after their invocation and halts on violation.
- Model calls use idle/wall timeouts `model_*`; repo-mutating roles use `worker_*`.
- The runner records the effective command, cwd, start/end times, exit code, timeout flag, stdout, stderr, and response digest.

## Request Envelope

```json
{
  "schemaVersion": 1,
  "requestId": "<uuid>",
  "role": "spec-planner",
  "runId": "run-20261209T120000Z-a1b2c3",
  "specId": null,
  "taskId": null,
  "attempt": null,
  "prompt": "<complete instructions for this invocation>",
  "inputs": {},
  "constraints": {
    "noShell": true,
    "readOnly": true,
    "maxOutputBytes": 1048576
  }
}
```

`inputs` is role-specific and contains the exact context the role is allowed to see. The provider must not read outside the repository or the provided input paths. The runner redacts configured secret environment variables before writing the request.

## Roles

| Role | `DAG_ROLE` | Mutates repo | Timeout class | Required `inputs` | Validated response |
|------|------------|--------------|---------------|-------------------|--------------------|
| Spec planner | `spec-planner` | no | model | selected specs (`id`, `specDir`, `markdown`, `digest`) | `SpecPlanResponse` |
| Spec reviewer (x2) | `spec-reviewer` | no | model | selected specs, proposed graph, conventions | `ReviewResponse` |
| JIT task planner | `task-planner` | no | model | one spec, repo tree/summary, conventions, handoff, optional post-mortem | `TaskPlanResponse` |
| Task reviewer (x2) | `task-reviewer` | no | model | one spec, task plan, conventions | `ReviewResponse` |
| Coder | `coder` | yes | worker | one task, spec excerpt, conventions, handoff, current branch summary | `WorkerResponse` |
| Tier 1 fixer | `tier1-fixer` | yes | worker | failure logs, current diff, all prior attempt diffs, spec, conventions | `FixerResponse` |
| Tier 2 post-mortem | `postmortem` | no | model | spec, diff, failure logs, attempt summaries | `PostMortemResponse` |
| Diff reviewer | `diff-reviewer` | no | model | spec, conventions, full diff, changed test/config file list | `DiffReviewResponse` |
| Final fixer | `final-fixer` | yes | worker | E2E logs, integration diff summary, spec/handoff context | `FixerResponse` |

Reviewers are independent invocations: each receives the same plan but not the other reviewer's output. The planner revision receives both reports together.

## Response Schemas

All responses validate against [review-report.schema.json](./review-report.schema.json) or the inline schemas below. Unknown fields are rejected. `schemaVersion` is required.

### `SpecPlanResponse`

```json
{
  "schemaVersion": 1,
  "specs": [
    {"id": "001-foo", "specDir": "specs/001-foo", "dependsOn": []}
  ],
  "conventionsMarkdown": "# Shared conventions\n..."
}
```

- Every selected spec appears exactly once; no unknown IDs or directories.
- `specDir` must exactly match the selected repo-relative directory.
- `dependsOn` references selected IDs; no self-reference.
- `conventionsMarkdown` is non-empty, Markdown, and at most 12,000 characters (approximately one page).
- The model does not supply status, commits, or budgets; the runner owns those fields.

### `TaskPlanResponse`

```json
{
  "schemaVersion": 1,
  "tasks": [
    {
      "id": "T001",
      "type": "build",
      "title": "Add the parser entry point",
      "description": "Implement ...",
      "dependsOn": [],
      "localCheckCmd": ["pytest", "-q", "tests/test_parser.py"],
      "acceptanceCriteria": ["Parser returns a typed AST for the sample fixture"]
    }
  ]
}
```

- 1–60 tasks; the planner is prompted to target 10–30 vertical tasks when warranted.
- `type` is `build` or `verify`.
- `localCheckCmd` is an argv list or `null`. `verify` tasks must have a check or produce non-empty evidence.
- Each task has 1–10 acceptance criteria.
- At least one `verify` task when acceptance spans multiple tasks (reviewer-enforced; a missing one is a high-severity issue).

### `WorkerResponse` (coder / fixer)

```json
{
  "schemaVersion": 1,
  "summary": "Implemented the parser and added tests.",
  "changedFiles": ["src/parser.py", "tests/test_parser.py"],
  "testsRun": [{"argv": ["pytest", "-q", "tests/test_parser.py"], "exitCode": 0}],
  "blockedReason": null
}
```

The response is advisory. Success is determined by the deterministic check and diff analysis, never by `summary`. `blockedReason` is recorded but does not override the retry/repair ladder.

### `FixerResponse`

```json
{
  "schemaVersion": 1,
  "summary": "Fixed the failing assertion by correcting the parser state machine.",
  "rootCause": "The parser reset state on every token.",
  "changedFiles": ["src/parser.py"]
}
```

The fixer must not claim success; the spec gate and diff review decide.

### `PostMortemResponse`

```json
{
  "schemaVersion": 1,
  "rootCause": "The task plan assumed a module that the spec did not introduce.",
  "constraints": ["Do not assume src/lexer.py exists"],
  "markdown": "# Post-mortem: 001-foo\n..."
}
```

`markdown` is non-empty, at most 8,000 characters, and becomes `postmortems/<spec-id>.md`. `constraints` is passed verbatim to the Tier 2 planner.

### `DiffReviewResponse`

```json
{
  "schemaVersion": 1,
  "approved": false,
  "summary": "Tests were skipped to hide a regression.",
  "issues": [
    {
      "severity": "high",
      "targetId": "tests/test_parser.py",
      "summary": "Added @pytest.mark.skip to a previously passing test.",
      "suggestedFix": "Remove the skip and fix the regression."
    }
  ],
  "antiCheating": {
    "weakenedTests": true,
    "skippedTests": true,
    "typeOrLintBypass": false,
    "mockedCodeUnderTest": false
  }
}
```

Validation rule: `approved` may be `true` only when all four `antiCheating` flags are `false` and no `high` issue remains. The runner rejects an inconsistent response as `invalid-output`.

## Error and Recovery Mapping

| Condition | Recorded outcome | Effect |
|-----------|------------------|--------|
| Launch failure | `launch-error` | Consumes the applicable attempt/repair budget; ladder continues |
| Timeout | `timeout` | Attempt terminated and confirmed; consumes budget |
| Non-zero exit | `launch-error` | Same as launch failure |
| Invalid JSON/schema | `invalid-output` | One bounded correction for plans; otherwise consumes budget |
| Repo modified by read-only role | `invalid-output` + halt reason | Run halts; no merge |
| Worker stop unconfirmed | `ambiguous` | Run halts; resume needs acknowledgement |
| Valid response | role result | Control plane validates and proceeds |

Provider output is never executed, and no provider may specify a command that the runner runs as a check. Check commands come only from validated configuration or a validated task plan, and are executed without a shell.
