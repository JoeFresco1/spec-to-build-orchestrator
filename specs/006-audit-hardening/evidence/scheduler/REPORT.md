# Independent formal-model audit: scheduler DAG and execution-state invariants

Date: 2026-12-11
Project: `C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator`
Audit root: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit`
Report path: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\REPORT.md`

## 1. Verdict

The bounded TLA+ models exhaustively checked by EveryState found:

1. The normal-path safety invariants hold in the modeled scope:
   - spec status coherence (`done` has commit + merge and no parked branch; `failed` has parked branch + cause; `blocked` has `blockedBy` + cause);
   - a spec starts only when all dependencies are `done`;
   - at most one spec is `running`;
   - a run cannot finish `completed` with a non-`done` spec;
   - task attempts stay within the configured bound, passed tasks stay passed, tasks run in topological/sequential order, and no later task starts after exhaustion;
   - tier-1/tier-2 hard bounds, reservation-before-use, and non-decreasing budget counters hold on the runner path.

2. One scheduler counterexample was found in the modeled resume input domain:
   - `propagate_pending_containment` is a single forward pass over `state.specs`.
   - If a schema-valid `run-state.json` contains a failed spec and pending transitive dependents, and `state.specs` is not topologically ordered, the pass blocks only the direct dependent. A deeper pending dependent remains `pending`.
   - When no other executable spec exists, `_run_loop` exits with that pending spec, and `_finish_run` records the run as `failed` with a spec still `pending` instead of `blocked`.
   - EveryState produced witnesses for `NoPendingBelowContainment` and `FinishedAllTerminal`; a Python probe against the project code reproduced the same state transition.
   - This is a resume/robustness gap, not a demonstrated normal-run emission: `contain_spec` calls `block_dependents`, which does block transitive dependents in the normal failure path. The counterexample relies on a state file that `read_state` accepts but that the current normal transition set is not shown to produce. The run is still recorded `failed` (exit 4 for unresolved specs, or 5 if the final gate also fails); it does not false-report success.

3. One budget API-surface counterexample was found:
   - `reserve_tier1`/`reserve_tier2` hard-code the caps 2/1 and do not consult `config.run.max_tier1_fixes`/`max_tier2_rebuilds`.
   - The runner guards these calls with `tier1_available`/`tier2_available`, so the runner path respects the config caps. A direct caller that bypasses the guards can exceed a lower config cap (though not the hard 2/1 caps). The model produced a witness with `maxTier2 = 0` and `Reserve2Raw`.

No claim is made that the models prove the Python code. EveryState exhaustively checked only the finite TLA+ transition systems; the Python probes and selected unit tests ground the models against the current working tree.

## 2. Scope and assumptions

### Modeled

- Spec DAG: three nodes `a -> b -> c`, acyclic; `state.specs` order may be topological `<<a,b,c>>` or reverse `<<c,b,a>>`.
- Spec statuses: `pending`, `running`, `done`, `blocked`, `failed`.
- Transitions modeled from:
  - `scheduler.py:next_ready_spec`, `ready_specs`, `propagate_pending_containment`;
  - `runner.py:_next_executable`, `_run_loop`, `_merge_and_finish`, `_finish_run`;
  - `repair/ladder.py:contain_spec` and `graph/containment.py:block_dependents`.
- State coherence invariants from `models/run_state.py:SpecNode._status_invariants` and `RunState._invariants`.
- Task execution: three tasks `t1 -> t2 -> t3`, topological execution order, attempts 0..`MaxAttempts` for `MaxAttempts` in {1,3}.
- Repair budgets: tier 1 in 0..2, tier 2 in 0..1, config caps, reservation/use ghosts, and `merge_budgets` max-merge.

### Explicitly abstracted away / not modeled

- Git operations: branch creation, merge, reset, park, commit recovery, ancestry checks, crash windows, and atomic file writes.
- `state/reconcile.py` journal/open-intent reconciliation, ambiguous attempts, worker-stop acknowledgement, and lock takeover.
- Spec gate, diff review, final E2E gate, check execution, timeouts, and LLM/provider output validation.
- Concurrency beyond the single-controller loop; the model enforces one running spec.
- Halt paths (`run_status = "halted"`), including Git failures and unconfirmed worker stops. The `halted => haltReason` schema rule is therefore not checked.
- Graphs with more than three nodes, diamonds, multiple roots, duplicate dependency entries, longer chains, and cycles. Acyclicity is assumed for the scheduler/task models; the Python probe separately cross-checks the validator/topological sort over all 512 directed 3-node graphs.
- Liveness/fairness. Only safety invariants were checked.

### Important caveat on reachability

The scheduler counterexample starts from a state that `RunState` validation accepts and `read_state` accepts, but the current normal runner is not shown to emit it. It represents a resumed/foreign/older/manually repaired `run-state.json`, or a future code path that persists a failed node without transitive blocking. The model does not claim the normal `contain_spec` path is broken.

## 3. Tool and environment

- EveryState: v0.4.9, installed locally (not globally) with `npm install everystate` in the audit work directory.
- Node: v24.11.1; npm: 11.6.2.
- Python: project `.venv`, Python 3.14.0.
- Project HEAD: `24b546b9047d6d2a6222a27aa8c9e356f39fa391` (`Initial commit`). `git status` reports the project files as untracked in this checkout, so the audit reflects the working tree, not a committed snapshot.
- No project files were modified. Probes wrote only under the audit temp root. Pytest used `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`.

### Installation commands

```powershell
$base = Join-Path $env:TEMP 'everystate-dag-audit'
New-Item -ItemType Directory -Force -Path $base | Out-Null
git clone --depth 1 https://github.com/mattzcarey/everystate (Join-Path $base 'everystate')
$work = Join-Path $base 'work'
New-Item -ItemType Directory -Force -Path $work | Out-Null
Set-Location $work
npm init -y
npm install everystate --no-audit --no-fund
.\node_modules\.bin\everystate.cmd --version   # everystate 0.4.9
```

## 4. Source grounding

| Concern | Source read | What the model uses |
|---|---|---|
| Ready-spec selection | `src/dag/scheduler.py` 9-25 | first pending spec in `state.specs` order whose direct deps are all `done` |
| Containment propagation | `src/dag/scheduler.py` 28-45 | one forward pass over `state.specs`; blocks a pending spec if a direct dep is `failed`/`blocked` |
| Loop/terminal behavior | `src/dag/runner.py` 367-391, 870-922 | running spec first; else next ready; break when none; finish failed if any failed/blocked/pending/running |
| Merge/done transition | `src/dag/runner.py` 744-868 | running -> done, commit + merge set, parked/cause cleared |
| Transitive dependent blocking | `src/dag/graph/containment.py` 16-50 | reverse reachability, skip `done`, append source to `blockedBy`, set cause |
| Spec state schema | `src/dag/models/run_state.py` 16-52, 55-92, 104-121 | done/failed/blocked coherence, unique IDs, known deps, no self-dep, acyclicity |
| Task execution | `src/dag/execution/tasks.py` 268-532 | topological order, skip passed, max attempts = 1 + retries, fail after exhaustion, stop later tasks |
| Task state schema | `src/dag/models/plan.py` 72-106 | status, attempts 0..3, plan DAG invariants |
| Budget reservation | `src/dag/repair/ladder.py` 40-111 | tier1 < min(2, config), tier2 < min(1, config); reserve increments before fixer |
| Containment action | `src/dag/repair/ladder.py` 390-425 | failed + parked + cause, block transitive dependents |
| Budget merge | `src/dag/state/reconcile.py` 104-124 | max() with journal events/attempt records, skip done specs |
| Topological sort | `src/dag/graph/topo.py` 12-48 | stable Kahn sort; used by task execution |
| Graph validation | `src/dag/graph/validate.py` 56-71, 82-107 | duplicate/self/unknown/cycle checks and task-plan validation |
| Config bounds | `src/dag/config.py` 38-40 | max tier1 0..2, max tier2 0..1, max task retries 0..2 |

Architecture/instructions read: `AGENTS.md`, `agent_rules_engineering_guardrails.md`, `v2_architecture_handoff_brief.md`, `v2_data_schemas_llm_role_contracts.md`, `.specify/memory/constitution.md`.

## 5. Models

All model files are under:

`C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\models`

### 5.1 `SpecScheduler.tla`

Variables: `status`, `hasCommit`, `hasMerge`, `hasParked`, `hasCause`, `blockedBy`, `runStatus`, `scanning`, `scan`.

Transitions:

- `Start(s)`: no running spec, `s` pending, all direct deps done -> running.
- `Complete(s)`: running -> done with commit/merge, clears parked/cause.
- `Contain(s)`: running -> failed/parked/cause and blocks all transitive dependents not done (models `contain_spec`/`block_dependents`).
- `BeginPropagation` / `PropagateOne` / `EndPropagation`: one sequential pass over `Order`, exactly the `propagate_pending_containment` scan (mutations visible to later entries).
- `FinishRun`: no running spec and no ready pending spec -> `completed` iff all specs done, else `failed`.

Invariants:

- `TypeOK`
- `DoneCoherent`, `FailedCoherent`, `BlockedCoherent`
- `RunningDepsDone`
- `AtMostOneRunning`
- `NoPendingBelowContainment` (once a propagation pass is complete, no pending spec has a failed/blocked ancestor)
- `FinishedAllTerminal` (a finished run has no pending/running specs)
- `CompletedAllDone`

Configs and results:

| Config | Order | Initial failed | Result | Generated / distinct | Depth |
|---|---|---|---|---|---|
| `SpecScheduler.topo.cfg` | a,b,c | none | `ok` | 64 / 54 | 15 |
| `SpecScheduler.reverse.cfg` | c,b,a | none | `ok` | 64 / 54 | 15 |
| `SpecScheduler.resume-topo.cfg` | a,b,c | a | `ok` | 10 / 9 | 8 |
| `SpecScheduler.resume-reverse.cfg` | c,b,a | a | **invariant `NoPendingBelowContainment` violated** | 5 / 5 | 5 |
| `SpecScheduler.resume-reverse.finish.cfg` | c,b,a | a | **invariant `FinishedAllTerminal` violated** | 7 / 7 | 6 |

The reverse order with no initial failure passes, which isolates the counterexample to the combination of (a) a persisted failed node with unsettled dependents and (b) non-topological list order.

### 5.2 `TaskExecution.tla`

Variables: `status`, `attempts`, `exhausted`, `everPassed` (ghost for pass stability).

Transitions: `Start(t)`, `Pass(t)`, `Fail(t)`, with `CanStart(t)` requiring no exhaustion, all deps passed, all earlier tasks in topological order passed, and `attempts < MaxAttempts`. A failure at `MaxAttempts` sets `exhausted`, after which no task can start.

Invariants: `TypeOK`, `AttemptsBound`, `PassedStable`, `RunningDepsPassed`, `SequentialOrder`, `NoRunningAfterExhaust`, `ExhaustMeansFinalFailure`, `ProgressOrExhausted`.

| Config | MaxAttempts | Result | Generated / distinct | Depth |
|---|---|---|---|---|
| `TaskExecution.cfg` | 3 | `ok` | 118 / 118 | 19 |
| `TaskExecution.one-attempt.cfg` | 1 | `ok` | 10 / 10 | 7 |

### 5.3 `RepairBudget.tla`

Variables: `tier1`, `tier2`, `applied1`, `applied2` (ghosts for actual fixer use), `maxSeen1`, `maxSeen2` (monotonicity witnesses).

Transitions: `Reserve1`, `Reserve2` (runner path, capped by config), `Reserve1Raw`, `Reserve2Raw` (direct API path, hard-coded 2/1), `Use1`, `Use2` (only after reservation), `Merge` (models `merge_budgets` with max over evidence).

Invariants: `TypeOK`, `HardBounds`, `ConfigBounds`, `AppliedWithinReserved`, `Tier1Monotone`, `Tier2Monotone`.

| Config | Caps | Raw reserve | Result | Generated / distinct | Depth |
|---|---|---|---|---|---|
| `RepairBudget.runner.cfg` | 2 / 1 | off | `ok` | 139 / 18 | 5 |
| `RepairBudget.raw.cfg` | 1 / 0 | on | **invariant `ConfigBounds` violated** | 4 / 3 | 2 |

## 6. Counterexample 1: one-pass containment propagation at resume

### Modeled initial state

```
state.specs = [c, b, a]
dependsOn: c -> b -> a
status:   c=pending, b=pending, a=failed
a: parkedBranch="spec/a", blockingCause="boom"
runStatus = running
```

This payload is accepted by `RunState`/`read_state`; it is schema-valid.

### Single pass

`propagate_pending_containment` scans in list order:

1. `c`: dep `b` is `pending` -> no change.
2. `b`: dep `a` is `failed` -> `b` becomes `blocked`, `blockedBy=["a"]`.
3. `a`: not pending -> skip.

After the pass: `a=failed`, `b=blocked`, `c=pending`.

`next_ready_spec` returns `None` because `c` is pending but its dep `b` is blocked. `_run_loop` breaks. `_finish_run` sees `c` in `pending` and sets `run_status="failed"` with `c` still pending. `all_terminal(state)` is `False`.

### EveryState witnesses

`SpecScheduler.resume-reverse.cfg` trace (abridged):

```
Init:             a=failed, b=pending, c=pending, scanning=TRUE
PropagateOne:     c checked, b still pending -> no change
PropagateOne:     b checked, dep a failed -> b=blocked, blockedBy={a}
PropagateOne:     c checked, dep b still pending at scan time -> no change
EndPropagation:   scanning=FALSE; c remains pending below failed a
=> NoPendingBelowContainment violated
```

`SpecScheduler.resume-reverse.finish.cfg` continues:

```
FinishRun:        runStatus=failed; status still c=pending, b=blocked, a=failed
=> FinishedAllTerminal violated
```

### Python ground-truth probe

Command (project venv, only temp writes):

```powershell
$env:PYTHONPATH='C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator\src'
$env:PYTHONDONTWRITEBYTECODE='1'
& 'C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator\.venv\Scripts\python.exe' `
  'C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\probes.py' `
  'C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\probe-root-repro'
```

Observed (full log: `work\logs\python-probes.txt`):

- Topological order `[a,b,c]`: one pass changes `["b","c"]`; final statuses `a=failed, b=blocked, c=blocked`; `all_terminal=True`.
- Reverse order `[c,b,a]`: one pass changes only `["b"]`; final statuses `a=failed, b=blocked, c=pending`; `next_ready=None`; `all_terminal=False`.

This is exactly the EveryState counterexample, reproduced against the project code.

### Why it matters and why it is bounded

- The containment contract is "park the failed spec and mark only it and its transitive dependents `blocked`." The final state leaves `c` pending, so the persisted state/report is not in the promised containment shape.
- The run still exits failed; there is no false success or auto-merge.
- `_run_loop` propagates at the start of every iteration, so if independent work remains, a later pass can block `c`. The violation becomes terminal when no executable work remains before closure. The minimal model has no independent work.
- The normal `contain_spec` path calls `block_dependents`, which computes transitive closure and would block `c` immediately. The witness is over the resume input domain, not a demonstrated normal-path emission.
- It is still relevant because `read_state` accepts the state, `reconcile` does not revalidate dependency statuses, and `_next_executable`/`_run_loop` trust the loaded statuses.

### Suggested remediation (not applied)

- Make `propagate_pending_containment` transitive or iterate to a fixed point, e.g. reuse `block_dependents` or repeat the pass until no change. Keep it deterministic.
- Or validate on load/reconcile that no `pending` spec has a `failed`/`blocked` ancestor, and either repair or halt.
- Add a regression test with `state.specs=[c,b,a]`, `a` failed, and `b,c` pending, asserting one call blocks both `b` and `c` (or that the run does not finish with a pending spec).
- Optionally lock `state.specs` in a topological order at plan time, but do not rely on order for correctness.

## 7. Counterexample 2: direct budget reservation bypasses config caps

`reserve_tier1` refuses only at `tier1 >= 2`; `reserve_tier2` refuses only at `tier2 >= 1`. The runner calls them only after `tier1_available`/`tier2_available`, which use `min(2, config...)`/`min(1, config...)`.

Modeled direct calls with `MaxTier1=1`, `MaxTier2=0`, `AllowRawReserve=TRUE` produced:

```
Init:           tier1=0, tier2=0
Reserve2Raw:    tier2=1
=> ConfigBounds violated (tier2 <= MaxTier2 = 0)
```

This is an API-contract gap, not a current runner bug: the production runner path (`Reserve1`/`Reserve2`) respects `ConfigBounds`, `HardBounds`, `AppliedWithinReserved`, and monotonicity in the model. It matters if a future caller, test, or recovery path calls `reserve_tier*` directly. Remediation: pass the config cap into the reserve functions or assert it there, or document/enforce that reservations go through the availability predicates.

## 8. Static checks and selected test suite

Python probe results (`work\logs\python-probes.txt`):

- 512 directed graphs on 3 nodes (including self-loops) checked against `validate_structure` and `topological_sort`: 0 sort errors. Whenever the validator accepted the graph, the sort returned a permutation respecting every dependency; whenever it rejected, the sort raised rather than silently accepting.
- `RunState` rejected: self-cycle, two-cycle, unknown dependency, duplicate ID, `done` missing merge, `failed` missing parked branch, `blocked` missing cause.
- `RunState` accepted the failed-reverse resume state, confirming the counterexample input is in the schema-valid domain.

Selected project tests (no cache, no bytecode):

```powershell
Set-Location 'C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator'
$env:PYTHONDONTWRITEBYTECODE='1'
& 'C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator\.venv\Scripts\python.exe' `
  -m pytest -q -p no:cacheprovider `
  --basetemp 'C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\pytest-tmp' `
  tests/unit/test_scheduler.py tests/unit/test_containment.py `
  tests/unit/test_graph_validation.py tests/unit/test_repair_budget.py `
  tests/unit/test_task_execution.py
```

Result: `21 passed` (5.41s on the first run, 5.81s on the final reproduction run).

## 9. Exact EveryState commands and results

Run from `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work`:

```powershell
.\node_modules\.bin\everystate.cmd .\models\SpecScheduler.tla -config .\models\SpecScheduler.topo.cfg -json
# {"status":"ok","generated":64,"distinct":54,"queue":0,"depth":15}

.\node_modules\.bin\everystate.cmd .\models\SpecScheduler.tla -config .\models\SpecScheduler.reverse.cfg -json
# {"status":"ok","generated":64,"distinct":54,"queue":0,"depth":15}

.\node_modules\.bin\everystate.cmd .\models\SpecScheduler.tla -config .\models\SpecScheduler.resume-topo.cfg -json
# {"status":"ok","generated":10,"distinct":9,"queue":0,"depth":8}

.\node_modules\.bin\everystate.cmd .\models\SpecScheduler.tla -config .\models\SpecScheduler.resume-reverse.cfg -json
# {"status":"invariant","name":"NoPendingBelowContainment",...}  exit 12

.\node_modules\.bin\everystate.cmd .\models\SpecScheduler.tla -config .\models\SpecScheduler.resume-reverse.finish.cfg -json
# {"status":"invariant","name":"FinishedAllTerminal",...}  exit 12

.\node_modules\.bin\everystate.cmd .\models\TaskExecution.tla -config .\models\TaskExecution.cfg -json
# {"status":"ok","generated":118,"distinct":118,"queue":0,"depth":19}

.\node_modules\.bin\everystate.cmd .\models\TaskExecution.tla -config .\models\TaskExecution.one-attempt.cfg -json
# {"status":"ok","generated":10,"distinct":10,"queue":0,"depth":7}

.\node_modules\.bin\everystate.cmd .\models\RepairBudget.tla -config .\models\RepairBudget.runner.cfg -json
# {"status":"ok","generated":139,"distinct":18,"queue":0,"depth":5}

.\node_modules\.bin\everystate.cmd .\models\RepairBudget.tla -config .\models\RepairBudget.raw.cfg -json
# {"status":"invariant","name":"ConfigBounds",...}  exit 12
```

Full JSON and exit codes are in `work\logs\everystate-*.txt`.

## 10. Artifacts

- Report: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\REPORT.md`
- Models: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\models\`
  - `SpecScheduler.tla` plus five `.cfg` files
  - `TaskExecution.tla` plus two `.cfg` files
  - `RepairBudget.tla` plus two `.cfg` files
- Python probe: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\probes.py`
- Logs: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\work\logs\`
- EveryState checkout and local install: `C:\Users\Fresc\AppData\Local\Temp\everystate-dag-audit\everystate`, `...\work\node_modules`

## 11. Limitations

This audit is a bounded model-checking exercise, not a proof of the implementation.

- EveryState explored all reachable states of the given TLA+ models. It did not execute Python.
- The models cover three spec/task nodes and a fixed chain; they do not cover arbitrary DAGs, diamonds, multiple roots, longer chains, duplicate dependency entries, or >3 nodes/tasks.
- Git, provider, filesystem, crash, lock, journal/reconcile, final-gate, and timeout behavior are abstracted or omitted. Invariants that depend on those layers are not checked.
- The spec model abstracts a started spec as either merging (`done`) or reaching containment (`failed`); it does not model the Tier 1/Tier 2 repair loop between the first failure and containment. The separate budget model covers only the counters and reservation protocol.
- `merge_budgets` intentionally skips `done` specs; the budget model covers the non-done merge path.
- The scheduler counterexample is over the resume input domain and is not shown reachable from the current normal transition set.
- The budget raw-call counterexample is an API-surface gap; the current runner path is guarded.
- No liveness properties were checked; only safety invariants.
- The model's `completed` means "all specs done"; the real `_finish_run` also requires the final gate not to fail. This abstraction cannot produce a false `CompletedAllDone` alarm, but it does not prove final-gate behavior.
- The project checkout has all implementation files untracked in Git; the audit reflects the working tree at the time of reading.
