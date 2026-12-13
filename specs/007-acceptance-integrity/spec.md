# 007 Acceptance integrity

As the operator I need the reviewed integration tree to satisfy the original selected specs even after repairs.

1. A selected spec.md that changes or disappears must stop the run before planning against it or merging changed intent. Keep the branch for diagnosis.
2. A blocked worker cannot pass on incidental edits. Give retries bounded prior failure evidence. Only a changed tactical repair with a green declared local check may clear an exhausted task. Run all remaining tasks. Never refresh budgets.
3. Reject contradictory approvals, coerced booleans and incomplete approval flags as provider errors. Detect clean reviewer commits as mutations.
4. A final fix must start from verified integration on a fresh branch, receive review against merged requirements, pass all distinct configured merged-spec gates and pass E2E before merge. Preserve a failed candidate and report the failed check.
5. Invalid spec diff review output must halt without dispatching product repair. The configured E2E selector must exercise a real CLI build, generated behavior, report and branch isolation.
6. Both planners must receive the exact draft being revised. Targeted graph corrections must include the invalid revision with its errors.
7. Review requests must enumerate every required issue field and preserve strict validation.
8. OpenCode spec and task reviewers must assess supplied materials independently. Disable their tools in the child process and withhold automatic permission approval. Leave actual planners, coders and diff reviewers unchanged.
9. Small, independently checkable changes should pair implementation with their tests. A separate verification task needs a distinct cross-task outcome and an executable check.
10. Task planners and task reviewers must know the actual check and commit order. Prefer observable outcomes over source-layout assertions unless the specification explicitly requires that layout.


No new roles, dependencies, automatic merges to the user branch or general-purpose retry system. Acceptance requires real Git failure scenarios, compilation, type checking, lint and the full deterministic suite.
