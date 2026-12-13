# Configuration Contract

Configuration is TOML loaded from, in precedence order:

1. `--config <path>`
2. `DAG_CONFIG` environment variable
3. `./.dag/config.toml`
4. Built-in defaults for optional keys

Required command keys have no built-in defaults. A missing required key is a configuration error (exit 2) before any planning or Git mutation. CLI flags override individual values where documented (for example the integration branch).

## Schema

```toml
[run]
integration_branch_prefix = "integration"  # branch = "<prefix>/<run-id>"
spec_branch_prefix = "spec"                # branch = "<prefix>/<spec-id>"
max_tier1_fixes = 2                        # fixed at 2 by the spec
max_tier2_rebuilds = 1                     # fixed at 1 by the spec
max_task_retries = 2                       # fixed at 2 by the spec
handoff_bullets_min = 4
handoff_bullets_max = 6

[checks]
global_build = ["python", "-m", "compileall", "-q", "src"]
typecheck = ["mypy", "src"]
spec_tests = ["pytest", "-q"]
prior_spec_tests = ["pytest", "-q", "tests"]
# e2e is optional; omit to skip the final suite.
e2e = ["pytest", "-q", "-m", "e2e"]

[timeouts]
model_idle_seconds = 300
model_wall_seconds = 1800
worker_idle_seconds = 600
worker_wall_seconds = 3600
check_seconds = 1800
e2e_seconds = 7200
terminate_grace_seconds = 15
terminate_confirm_seconds = 5

[provider]
kind = "command"                 # "command", "fake", or "opencode"
command = ["python", "-m", "my_provider_adapter"]
cwd = "repo"                     # "repo" or "spec"
# fake only:
# fixture = "tests/fixtures/provider_responses.json"
# opencode only (all optional):
# model = "opencode-go/deepseek-v4.1-flash"   # or DAG_OPENCODE_MODEL
# binary = "opencode"                        # or DAG_OPENCODE_BIN
# read_only_agent = "plan"
# mutating_agent = "build"
# extra_args = ["--thinking"]

[retention]
keep_task_graphs = false

[logging]
level = "info"                   # "debug" | "info" | "warning" | "error"
```

## Key Rules

### `[run]`

- `integration_branch_prefix` and `spec_branch_prefix` must be valid Git ref components: no whitespace, `..`, `~`, `^`, `:`, `?`, `*`, `[`, `\`, leading `-`/`.`, or trailing `/`/`.`. The resolved branch must not equal the operator's current branch.
- `max_tier1_fixes`, `max_tier2_rebuilds`, and `max_task_retries` are safety limits and may only be lowered, never raised above 2/1/2. A configured value above the limit is a configuration error.
- `handoff_bullets_min` and `handoff_bullets_max` must satisfy `4 <= min <= max <= 6`.

### `[checks]`

- Values are non-empty lists of strings, executed directly with `shell=False`.
- `global_build`, `typecheck`, `spec_tests`, and `prior_spec_tests` are required.
- `e2e` is optional. Absence means "not configured", not "empty command".
- Placeholders `{spec_dir}` and `{spec_id}` are allowed only in `spec_tests`. Each placeholder must occupy all or part of a single argv element; it is replaced literally, never re-parsed.
- An empty list is invalid. To intentionally run no prior suite, the operator must configure a command that succeeds (for example `["python", "-c", "pass"]`) and accept that trade-off explicitly.
- Task-local checks come from the validated task plan, not this file.

### `[timeouts]`

| Key | Default | Must satisfy |
|-----|---------|--------------|
| `model_idle_seconds` | 300 | `> 0` and `< model_wall_seconds` |
| `model_wall_seconds` | 1800 | `> model_idle_seconds` |
| `worker_idle_seconds` | 600 | `> 0` and `< worker_wall_seconds` |
| `worker_wall_seconds` | 3600 | `> worker_idle_seconds` |
| `check_seconds` | 1800 | `> 0` |
| `e2e_seconds` | 7200 | `> 0` |
| `terminate_grace_seconds` | 15 | `> 0` |
| `terminate_confirm_seconds` | 5 | `> 0` |

Effective values are frozen at run creation in `effective-config.json` and identified by `configDigest` in `run-state.json`; the final report cites both. A resume whose effective config digest differs halts and requires an explicit new run, unless the only change is `logging.level`.

### `[provider]`

- `kind = "command"`: `command` must be a non-empty argv list and `cwd` must be `"repo"` or `"spec"`. The adapter is described in [provider-adapter.md](./provider-adapter.md).
- `kind = "fake"`: `fixture` must point to a readable JSON fixture. Used for tests and dry runs; never silently selected in production.
- `kind = "opencode"`: the runner constructs `python -m dag.providers.opencode` behind the same command-provider contract. `model` defaults to `DAG_OPENCODE_MODEL` when the key is omitted, then to `opencode-go/deepseek-v4.1-flash`; an explicit `provider.model` wins. The model is never forced: set `provider.model` to any other `provider/model` value. `binary` follows the same pattern with `DAG_OPENCODE_BIN` and defaults to `opencode`. `read_only_agent` defaults to `plan`; `mutating_agent` defaults to `build`. `extra_args` are forwarded to the OpenCode `run` command one item at a time. The adapter is described in [provider-adapter.md](./provider-adapter.md).
- Provider model calls use `model_*` timeouts. Coder, fixer, and other repo-mutating roles use `worker_*` timeouts.

### `[retention]`

- `keep_task_graphs = false` (default): after a successful merge, the ephemeral task plan and per-task attempt detail are summarized and removed. Failed/blocked specs always retain them.
- `keep_task_graphs = true` retains them for diagnosis; the report still references the plan.

### `[logging]`

- `level` is one of `debug`, `info`, `warning`, `error`. Log records are written under the run directory; secrets are never logged. `debug` may include full prompts but must redact configured secret environment variables.

## Configuration Digest

The runner canonicalizes the effective configuration (sorted keys, normalized paths, resolved defaults) and computes a SHA-256 digest recorded as `configDigest`. Two configurations with the same effective values have the same digest. The digest excludes volatile values such as the run ID, timestamps, and absolute checkout paths.

## Validation Errors

Configuration errors are reported before any model call or Git mutation with exit code 2 and a message naming the key, the invalid value, and the expected form. Examples:

- `checks.global_build is required; configure an argv list in .dag/config.toml`
- `timeouts.model_idle_seconds (4000) must be less than timeouts.model_wall_seconds (1800)`
- `run.max_tier1_fixes may not exceed 2`
- `checks.spec_tests placeholder {spec_dir} must be inside one argv element`

## Example: This Repository

`.dag/config.toml` for this project (real OpenCode adapter):

```toml
[checks]
global_build = ["python", "-m", "compileall", "-q", "src"]
typecheck = ["mypy", "src"]
spec_tests = ["pytest", "-q"]
prior_spec_tests = ["pytest", "-q", "tests"]
e2e = ["pytest", "-q", "-m", "e2e"]

[provider]
kind = "opencode"
model = "opencode-go/deepseek-v4.1-flash"
```

`.dag/config.fake.toml` keeps the deterministic scripted provider for tests and dry runs:

```toml
[provider]
kind = "fake"
fixture = "tests/fixtures/provider_responses.json"
```
