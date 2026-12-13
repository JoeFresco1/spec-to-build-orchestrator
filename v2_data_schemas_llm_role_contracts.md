# V2 Contracts: Schemas, State, and LLM Roles

## v2.2 recovery and verification

The optional per-spec `regressionTests` object maps qualified unittest methods and pytest node IDs to SHA-256 digests of their original UTF-8 test modules. The modules live in `specs/<spec-id>/regressions/<digest>` under the run directory. After a rebuild the runner replays them on an isolated index export before diff review. The [README](README.md#v22-recovery-and-verification) describes discovery limits.

The task planner receives field bounds on every pass. The post-mortem receives up to 24 recent check summaries in time order including gate pass numbers and up to 800 characters from each output stream. Explicit constraints are saved with the markdown for replanning and resume. Exact gate matches on verify nodes run directly except inline programs containing a `-c` argument. Custom checks and build tasks keep the worker path.

## v2.1 runtime clarifications

The [provider models](src/dag/providers/base.py) and [review models](src/dag/models/review.py) define the executable response contract. Review approval and all four antiCheating flags require JSON booleans. Every diff review must supply all four flags. A high issue precludes approval. Each issue requires severity, targetId, summary and suggestedFix. Planner revision and correction inputs include previousPlan. Local retries may carry previousFailure. Worker blockedReason prevents success when nonempty. Final review uses the merged requirements. The original schema sketches below are explanatory.

## 1. Persisted Run Artifacts
Every run stores its state in a single run directory (e.g., `.dag/runs/<run-id>/`):
1. `run-state.json` — Locked Spec DAG, per-spec status, commit SHAs, and remaining repair budgets.
2. `shared-conventions.md` — 1-page architectural contract generated in Phase 1.
3. `handoff.md` — Append-only log (4–6 bullets appended per merged spec).
4. `postmortems/<spec-id>.md` — Written on Tier 2/Tier 3 failures for clean-slate replanning or human inspection.

---

## 2. `run-state.json` Schema

```python
from typing import Literal, NotRequired, TypedDict

SpecStatus = Literal["pending", "running", "done", "blocked", "failed"]

class SpecNode(TypedDict):
    id: str
    specDir: str
    dependsOn: list[str]
    status: SpecStatus
    commitSha: NotRequired[str]
    parkedBranch: NotRequired[str]
    blockedBy: NotRequired[list[str]]
    tier1FixesUsed: int  # Maximum 2, preserved on resume.
    tier2RebuildsUsed: int  # Maximum 1, preserved on resume.

class RunState(TypedDict):
    runId: str
    baseCommitSha: str
    integrationBranch: str
    createdAt: str
    specs: list[SpecNode]
    finalE2eFixUsed: int  # Maximum 1.
```

---

## 3. JIT Task Plan Schema (Ephemeral — Discarded After Spec Merge)

```python
from typing import Literal, NotRequired, TypedDict

class TaskNode(TypedDict):
    id: str
    type: Literal["build", "verify"]
    title: str
    description: str
    dependsOn: list[str]
    localCheckCmd: NotRequired[str]
    acceptanceCriteria: list[str]

class SpecTaskPlan(TypedDict):
    specId: str
    tasks: list[TaskNode]
```

---

## 4. Reviewer Output Schema (Used in Phase 1 & Phase 2)

```python
from typing import Literal, TypedDict

class ReviewIssue(TypedDict):
    severity: Literal["high", "medium", "low"]
    targetId: str
    summary: str
    suggestedFix: str

class PlanReviewReport(TypedDict):
    reviewerRole: Literal["spec-order", "spec-coverage", "task-ordering-testability"]
    approved: bool
    issues: list[ReviewIssue]
```

---

## 5. LLM Role Mandates

| Role | Inputs | Output | Hard Rules |
| :--- | :--- | :--- | :--- |
| **Spec Planner (Phase 1)** | All selected `spec.md` files | `list[SpecNode]` + `shared-conventions.md` | Order foundations first; keep conventions to ~1 page. |
| **Phase 1 Reviewers (x2)** | All specs + proposed `list[SpecNode]` + conventions | `PlanReviewReport` | Focus strictly on ordering and hard cross-spec contradictions (not single-spec nitpicks). |
| **JIT Task Planner (Phase 2)** | 1 spec + live repo + `shared-conventions.md` + `handoff.md` (+ post-mortem if Tier 2) | `SpecTaskPlan` | Prefer 10–30 vertical slices. Put cross-task acceptance criteria in explicit `type: "verify"` nodes. |
| **Phase 2 Reviewer A (Coverage)** | 1 spec + `SpecTaskPlan` | `PlanReviewReport` | Flag missing requirements or unmapped acceptance criteria. |
| **Phase 2 Reviewer B (Ordering)** | 1 spec + `SpecTaskPlan` | `PlanReviewReport` | For every task, verify its check can pass using *only* that task and its `dependsOn`. Flag forward references as `high`. |
| **Coder Worker** | 1 `TaskNode` + live repo on `spec/<id>` | Code changes + passing local check | Max 2 local retries per task. |
| **Diff Reviewer (Spec Gate)** | `spec.md` + `git diff integration..spec/<id>` | An object with `approved` (boolean) and `issues` (list of strings) | Explicitly reject weakened assertions, skipped tests, or bypassed lint/type checks. |
| **Tier 1 Fixer** | Failing logs + `git diff` + **prior attempt diffs** | Targeted patch on `spec/<id>` | Must fix root cause; may extend earlier spec interfaces if all prior spec tests remain green. |
| **Tier 2 Post-Mortem** | `spec.md` + `git diff` + failure logs | Concise markdown post-mortem | Diagnose *architectural/sequencing* root cause so clean-slate planner avoids repeating it. |
