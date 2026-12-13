# AGENTS.md — `lightweight-dag` Engineering Rules

Read `HANDOFF.md` and `V2_CONTRACTS.md` before making architectural changes.

## 1. Architectural Non-Negotiables
- **Control Plane = Python:** Scheduling, DAG validation, topo-sorting, dependency blocking, timeouts, heartbeats, retries, flake re-runs, and git operations MUST be deterministic Python code. Never introduce an "Orchestrator LLM" or "Monitor LLM."
- **LLMs = Bounded Judgment Calls Only:** Invoke models only for planning, reviewing, coding, diff review, tactical fixes, and post-mortem synthesis.
- **No Feature Creep Back to Flow 3:** Do NOT add parallel worktrees, git conflict resolvers, deferred composed checks, wave checkpoints, or dynamic mid-run spec replanning.
- **Never Auto-Merge to User Branch:** All completed work stays on the run's `integration` branch. Failed specs stay parked on `spec/<id>`.
- **Budgets Never Reset on Resume:** Persisted retry/repair counters in `run-state.json` are immutable across process restarts.

## 2. Git & Workspace Hygiene
- Never run tasks directly on `integration`. Always branch `spec/<id>` off `integration` and merge only after the Spec Gate and Diff Review pass.
- Commit after every passing task on `spec/<id>` so local failures can cleanly revert without losing earlier tasks.
- Tier 2 clean-slate recovery MUST execute `git reset --hard integration` on `spec/<id>` before re-planning.

## 3. Anti-Cheating & Verification Rules
- **Never weaken tests to make a gate pass.** Do not delete assertions, skip tests, mock out the code under test, or suppress type or lint errors to bypass checks.
- Always run the full global build/typecheck and previously committed spec tests at the Spec Gate before merging a spec.
- When implementing the Tier 1 Fixer prompt, always include prior attempt diffs and failure logs so the model does not oscillate.

## 4. Coding & Testing Standards
- Keep modules small, single-purpose, and type annotated; avoid unchecked `Any`.
- Validate all LLM JSON outputs with a strict runtime schema validator (e.g., Pydantic) before trusting them.
- Write deterministic unit tests for all graph math (cycle detection, topo-sort, transitive blocking), state transitions, and git-state recovery using mocked LLM adapters.
- Before finishing any task, run the project's typecheck, linter, and test suite, and report exact command results.
