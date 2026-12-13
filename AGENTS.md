# Project instructions

Before architectural or implementation work, read:

- `agent_rules_engineering_guardrails.md`
- `v2_architecture_handoff_brief.md`
- `v2_data_schemas_llm_role_contracts.md`
- `.specify/memory/constitution.md`

## Architecture boundaries

- Whenever the architecture changes, preserve the existing Mermaid architecture diagram as a versioned historical copy before updating it. Keep `mermaid diagram.md.txt` as the current diagram, store the previous version in the changing feature's spec folder as `architecture-v<version>.mmd` and record what changed in the new version.
- Keep scheduling, DAG validation, topological sorting, retries, timeouts, state transitions, and Git operations deterministic Python code.
- Use LLMs only for bounded planning, review, coding, repair, and post-mortem tasks. Do not add an orchestrator or monitor LLM.
- Preserve the two-level workflow: plan the spec DAG once, then plan and execute one spec's task DAG just in time.
- Keep repair budgets in persisted run state; never reset them on resume.
- Keep completed work on the run's `integration` branch for human review. Never merge automatically to the user's branch.
- Do not reintroduce the Flow 3 mechanisms explicitly excluded in the architecture brief.

## Development workflow

- Start product changes from a Spec Kit feature spec. Keep its specification, plan, and tasks aligned before implementation.
- Keep code strictly typed and modules focused. Validate model output at runtime before using it.
- Add deterministic tests for graph behavior, state transitions, budget persistence, and Git recovery as those components are implemented.
- Do not weaken assertions or bypass type, lint, or test checks to pass a gate.
- Run the relevant checks for each change. Before a spec is accepted, run the full build/typecheck, linter, and required test suite, and report what ran.
- Do not commit or push unless the user asks.
