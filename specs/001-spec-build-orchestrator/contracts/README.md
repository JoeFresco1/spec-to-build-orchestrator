# Contracts: Spec to Build Orchestrator

This directory defines the external and persisted interfaces of the `dag` CLI. Implementation must validate against these contracts at runtime; tests must assert them.

| Artifact | Interface |
|----------|-----------|
| [cli.md](./cli.md) | Commands, arguments, exit codes, and stdout/stderr behavior |
| [config.md](./config.md) | `.dag/config.toml` schema, precedence, and validation |
| [provider-adapter.md](./provider-adapter.md) | Model/worker adapter protocol and role payloads |
| [run-state.schema.json](./run-state.schema.json) | Durable run snapshot |
| [task-plan.schema.json](./task-plan.schema.json) | JIT task plan and execution state |
| [attempt.schema.json](./attempt.schema.json) | Durable attempt records |
| [check-result.schema.json](./check-result.schema.json) | Check execution evidence |
| [review-report.schema.json](./review-report.schema.json) | Plan and diff review records |
| [report.schema.json](./report.schema.json) | Final Markdown/JSON report |

## Conventions

- All persisted JSON uses camelCase keys and ISO-8601 UTC timestamps with `Z`.
- SHA values are 40- or 64-character lowercase hex strings.
- Paths inside artifacts are repository-relative with forward slashes. Absolute paths are rejected on read unless explicitly documented.
- Schemas use JSON Schema 2020-12. Unknown properties are rejected (`additionalProperties: false`) except where a documented extension map exists.
- `schemaVersion` is `1`. Readers halt on an unknown version rather than guessing.
- Evidence files referenced by a record must exist before the record is considered applied; a missing referenced file is a reconciliation failure.

## Compatibility

`v2_data_schemas_llm_role_contracts.md` is the baseline. This feature preserves its fields and adds the fields required by durable state, evidence, and recovery. The additive extensions are listed in [data-model.md](../data-model.md#13-relationship-to-supplied-contracts).
