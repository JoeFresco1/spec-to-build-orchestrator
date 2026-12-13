# Handoff: `lightweight-dag` v2 (Two-Level JIT Orchestrator)

**Current v2.2** adds [rebuild regression protection and direct verification](specs/008-rebuild-regressions/spec.md). The [v2.1 diagram](specs/008-rebuild-regressions/architecture-v2.1.mmd) is archived. The [previous v2 diagram](specs/007-acceptance-integrity/architecture-v2.mmd) remains available. The [root diagram](mermaid%20diagram.md.txt) is canonical. The historical phase plan below describes the original build sequence.

## 1. Objective
Refactor the spec-to-code build pipeline (`dag build --spec`) from the current flat-DAG Flow 3 engine into a **two-level Just-In-Time (JIT) orchestrator**.

### Choosing useful task checks

Prefer running a real consumer, behavior assertion or named test suite. Do not require method names, test counts, a particular syntax tree or literal spelling unless the spec makes that representation part of the contract. For discovery checks confirm that the intended tests ran. If the check itself is impossible, preserve the failing command and escalate the planning error. A product patch cannot fix a contradictory oracle. See the [measured trial](FACTORY-ASSESSMENT.md) for the remaining recovery limitation.

### Why We Are Doing This
- Upfront decomposition of 10–60 specs into 100–2,000 flat tasks causes planning-horizon collapse and cross-task dependency bugs (e.g., Task 57's acceptance criteria depending on Tasks 83 and 84).
- Flow 3 accumulated heavy defensive machinery (parallel worktrees, marker-only git conflict resolution, deferred composed checks, wave checkpoints, evidence identity freezing, producer reopening) to compensate for flat-DAG fragility.
- v2 replaces that with a **deterministic Python runner**, **per-spec JIT planning**, **ephemeral per-spec git branches**, and a **3-tier self-repair ladder**.

---

## 2. Core Architectural Shift
1. **Level 1 — Spec DAG (Planned Once Upfront):** Read all selected Spec Kit directories, produce a coarse dependency graph (1–60 spec nodes) + a 1-page `shared-conventions.md`, audit with 2 reviewers, validate acyclicity in code, and lock.
2. **Level 2 — Task DAG (Planned Just-In-Time, Per Spec):** For each ready spec, branch `spec/<id>` off `integration`, read the single spec + live repo + `shared-conventions.md` + `handoff.md`, plan independently testable vertical tasks (one with tests for small changes, 10-30 when warranted), audit with 2 specialized reviewers, topo-sort in code, execute sequentially with local checks, verify against the global build + all prior spec tests, run 1 diff review, merge to `integration`, append 4–6 bullets to `handoff.md`, and discard the task graph.
3. **3-Tier Self-Repair Ladder (Per Spec):**
   - **Tier 1 (Tactical Fix, max 2):** 1 deterministic flake re-run, then the fixer receives error logs and prior attempt diffs. Recheck a failed task after a changed patch, finish its successors and rerun the gate.
   - **Tier 2 (Clean-Slate Re-Plan, max 1):** Strong model writes a concise post-mortem from diff + logs; runner executes `git reset --hard integration`; JIT Planner rebuilds the spec fresh with the post-mortem as a hard constraint.
   - **Tier 3 (Contain & Continue):** Park `spec/<id>` + post-mortem, mark only this spec and its transitive dependents `blocked`, and continue building independent ready specs.

---

## 3. V2 Flow Diagram

```mermaid
%% Current v2.2 | previous version in specs/008-rebuild-regressions/architecture-v2.1.mmd
flowchart TD
    subgraph phase1["1. Upfront Spec Planning (Once)"]
        A["Select Spec Kit feature directories"] --> B["Spec Planner: order Spec DAG + write shared-conventions.md"]
        B --> C["2 Reviewers: audit spec order & hard cross-spec conflicts"]
        C --> D["Spec Planner revises once"]
        D --> E{"Code: valid acyclic Spec DAG?"}
        E -- "No" --> EB{"Correction available?"}
        EB -- "Yes" --> E1["Targeted graph syntax fix"]
        E1 --> E
        EB -- "No" --> X["Stop & report planning error"]
        E -- "Yes" --> F["Save run-state.json & lock Spec DAG"]
        F --> G{"Plan only?"}
        G -- "Yes" --> H["Return saved Spec DAG for inspection"]
        G -- "No" --> I["Create/reuse integration branch & handoff.md"]
    end

    subgraph phase2["2. Deterministic Per-Spec Loop (Pure Code Runner)"]
        I --> J{"Next ready spec in DAG?"}
        J -- "Yes" --> K["Check selected spec digests and checkout ephemeral branch spec/&lt;id&gt; off integration"]
        K --> L["JIT Planner: read 1 spec + live repo + conventions + handoff.md (+ post-mortem)"]
        L --> M["2 Specialized Reviewers: Spec Coverage & Ordering/Testability"]
        M --> N["JIT Planner revises once"]
        N --> O{"Code: valid topo-sorted Task DAG?"}
        O -- "No" --> OB{"Task plan correction available?"}
        OB -- "Yes" --> O1["Targeted task-graph fix"]
        O1 --> O
        O -- "Yes" --> P["Execute tasks sequentially on spec/&lt;id&gt;<br/>Configured verify commands run directly. Workers handle other tasks."]
        P --> Q{"All tasks passed?"}
        Q -- "Yes" --> S["Spec Gate: spec tests + global build/typecheck + prior spec tests"]
        S --> S1{"Tests pass?"}
        S1 -- "Fail" --> S2["1 deterministic flake re-run"]
        S2 --> S3{"Still failing?"}
        S3 -- "No" --> REPLAY
        S1 -- "Pass" --> REPLAY{"Tier 2 retained Python tests pass or none required?"}
        REPLAY -- "Yes" --> T["1 Diff Review: verify spec coverage & reject weakened tests/type bypasses"]
        T -- "Invalid output or repository mutation" --> HALT["Halt for inspection"]
        T --> T_OK{"Review passes?"}
        T_OK -- "Yes" --> U["Merge spec/&lt;id&gt; into integration;<br/>append 4-6 bullets to handoff.md;<br/>retain task evidence & mark done"]
        U --> J
    end

    subgraph repair["3-Tier Self-Repair Ladder (Per Spec)"]
        R_DEC{"Persisted budget left for this spec?<br/>No reset on resume or rebuild"}
        R_DEC -- "Tier 1: Tactical Fix (max 2)" --> T1["Strong Fixer: patch spec/&lt;id&gt; using error logs + prior attempt diffs"]
        T1 -- "No changes" --> R_DEC
        R_DEC -- "Tier 2: Clean-Slate (max 1)" --> T2A["Retain failing Python tests and provide recorded check history to post-mortem"]
        T2A --> T2B["git reset --hard integration (wipe tangled spec/&lt;id&gt;)"]
        R_DEC -- "Tier 3: Exhausted" --> T3["Park spec/&lt;id&gt; + post-mortem;<br/>fail spec and block transitive dependents"]
    end

    OB -- "No" --> T3
    Q -- "Task exhausted local retries" --> R_DEC
    S3 -- "Yes" --> R_DEC
    REPLAY -- "No" --> R_DEC
    T_OK -- "No" --> R_DEC
    T1 -- "Patch applied. Recheck failed task if any, then rerun gates" --> P
    T2B --> L
    T3 --> J

    subgraph phase3["3. Final Gate & Handoff (Once at End)"]
        J -- "No runnable specs left" --> V{"Merged specs > 0 & slow E2E configured?"}
        V -- "No" --> Z
        V -- "Yes" --> W["Run slow E2E suite"]
        W --> W1{"E2E passes?"}
        W1 -- "Pass" --> Z
        W1 -- "Fail" --> W2["1 deterministic flake re-run"]
        W2 --> W3{"Still failing?"}
        W3 -- "No" --> Z
        W3 -- "Yes" --> W4{"Final fix budget left (max 1)?"}
        W4 -- "Yes" --> W5["Strong Fixer on temp branch + 1 diff review"]
        W5 --> W7{"Review, distinct merged-spec checks and one E2E pass?"}
        W7 -- "Yes" --> W_OK["Merge verified temporary branch to integration"]
        W_OK --> Z
        W7 -- "No" --> W6
        W4 -- "No" --> W6["Keep failure logs and any parked fix branch"]
        W6 --> Z["Save final report (done / blocked / parked branches);<br/>retain integration branch for human merge"]
    end
```

---

## 4. What to Keep vs. Delete from Flow 3

### Keep / Reuse
- Spec Kit directory discovery and spec file reading behavior from the existing implementation.
- `--plan-only` CLI flag and non-auto-merging `integration` branch policy.
- Strict repair budgets that **never reset on resume**.
- Existing model/provider invocation behavior, adapted for Python and wrapped with a deterministic watchdog.

### Delete / Do Not Carry Forward
- Parallel worker worktrees and file-ownership prediction.
- Marker-only git conflict resolution.
- Deferred composed checks and authorized local check substitution.
- Wave checkpoints and wave-level repair injection.
- Evidence identity freezing, evidence revalidation, and producer reopening.
- Separate "implementation complete" vs. "scoped success" vs. "whole-product complete" state machines.

---

## 5. Phased Implementation Plan

1. **Phase A — Core State & Graph Utilities:**
   - Implement `run-state.json` persistence, deterministic DAG validation, cycle detection, topological sort, and transitive dependent blocking (`V2_CONTRACTS.md`).
   - Implement git helper module: create/reuse `integration`, checkout `spec/<id>`, commit per task, `git reset --hard integration`, merge to `integration`, park failed branches.
2. **Phase B — Deterministic Process Watchdog:**
   - Wrap worker/LLM calls with idle timeout, wall-clock timeout, exit-code inspection, and empty-diff/empty-output detection. No Monitor LLM.
3. **Phase C — Phase 1 (Upfront Spec Planning):**
   - Implement Spec Planner (`SpecDAG` + `shared-conventions.md`), 2-reviewer audit pass, single revision, code validation, and `--plan-only` exit.
4. **Phase D — Phase 2 (Per-Spec JIT Loop & 3-Tier Repair):**
   - Implement JIT Task Planner + 2 Specialized Reviewers (Coverage vs. Ordering/Testability).
   - Implement sequential task execution with per-task build/unit checks (max 2 local retries) and per-task commits.
   - Implement Spec Gate (spec tests + global build/typecheck + prior spec tests + 1 flake re-run + 1 Diff Review).
   - Implement Tier 1 (Tactical Fix with prior diffs), Tier 2 (Post-Mortem + clean-slate reset), and Tier 3 (Park + block dependents).
   - Implement `handoff.md` append on spec merge.
5. **Phase E — Phase 3 (Final E2E Gate & CLI Wiring):**
   - Wire optional slow E2E gate with 1 flake re-run + at most one reviewed fix on a fresh branch. Rerun distinct merged-spec checks and E2E before integration.
   - Wire `dag build --spec` and `dag resume` to the new v2 runner.

---

## 6. Definition of Done
- Single-spec and multi-spec (e.g., 10+ specs) runs execute through the exact same two-level pipeline.
- Interrupting a run mid-spec and resuming does not touch merged specs on `integration` and does not reset repair budgets.
- A simulated failing spec exercises Tier 1 (max 2), Tier 2 (clean-slate reset with post-mortem), and Tier 3 (parks branch, blocks dependents, continues independent specs).
- Unit tests cover DAG cycle detection, topo-sort, dependent blocking, budget persistence across resume, and git branch rollback.
