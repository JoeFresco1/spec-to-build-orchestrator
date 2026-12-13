# Feature Specification — v2.2 rebuild regression protection

## User Scenarios & Testing
### User Story 1 — Retain failing checks (P1)
A rebuild must not pass by rewriting the test that caused escalation. Given a failing Python test introduced in a spec, when the rebuilt implementation copies inputs and the replacement suite only checks equality, the original identity assertion must still block integration. A correct rebuild with different tests must pass both suites. Repeat after interruption at the reset boundary.
### User Story 2 — Accurate handoff (P1)
A planner sees the enforced field limits on initial, revision and correction requests. A post-mortem distinguishes successive failed assertions, reruns and unverified conclusions.
### User Story 3 — Avoid duplicate model sessions (P2)
A verification task repeating a configured gate runs its command with normal evidence, retry and repair rules and zero coder calls. Other tasks retain existing behavior.
### Edge Cases
Missing retained evidence must not authorize acceptance. Failed task edits can be rolled back before escalation. Spec directories and branch ownership remain unchanged. A failing replay consumes no additional repair budget.

## Requirements
### Functional Requirements
- FR1 Persist original test sources and failing commands before reset. Rerun against the rebuilt implementation before merge without replacing rebuilt tests in the working tree. Support named unittest failures from the benchmark and pytest failure IDs from the project gate. Replay all parameters of a failed pytest function. Fail closed on replay failure.
- FR2 Supply recorded check outcomes and bounded diagnostic excerpts to Tier 2. Require uncertainty when evidence is absent. Communicate existing field bounds to task planners.
- FR3 Run exact command-only verify matches through the deterministic check runner. Preserve gate, diff review, final acceptance and worker paths for custom tasks.
- FR4 Evaluate one combined reviewer against the existing three plan fixtures outside production. Keep dual review in production.
### Key Entities
Retained regression inputs belong to one spec and survive reset and resume.

## Success Criteria
### Measurable Outcomes
The copied-input defect fails, the corrected control passes, and the four benchmark verification commands require zero worker calls. Full offline suite, lint, type and build checks must pass.
## Assumptions
The benchmark uses root-level Python modules and stdlib tests. Custom commands may depend on repository-specific environment setup.
