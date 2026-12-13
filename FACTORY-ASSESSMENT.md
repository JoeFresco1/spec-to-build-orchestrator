# Digital factory architecture review · 12 December 2026

## Decision

Use Spec-to-Build for supervised work on trusted repositories with independent acceptance tests. Keep a human at the integration branch. A green run means the configured checks and review accepted a particular change. An omitted E2E suite, a weak test oracle or a missed dependency can still leave the product wrong. The portfolio is suitable for staged pilots. It lacks evidence for unattended release or sensitive employee-data processing.

The biggest improvement is to make an incorrect green result harder to obtain. The next investment should be independent examples of correct behavior, especially across module boundaries. Additional agents cannot compensate for a missing expected result.

**Final evidence.** The last live trial completed one small feature on its first attempt in 217 seconds. All six checks and 1,849 independent input pairs passed. Two earlier trials required intervention and one failed in planning. [Trial records](specs/007-acceptance-integrity/pilot-evidence.json) and the validation section below show why this supports a supervised pilot only.

## Readiness and ownership

Links below use the current sibling workspace layout. Each decision record contains design rationale, failure cases, limits and the next acceptance tests. The seven secondary projects received documentation and diagram changes only. Their runtime claims are limited to source inspection and the two contract probes described below.

| Capability and decision record | Existing evidence and purpose | Next investment and stopping point |
| --- | --- | --- |
| [Spec-to-Build](specs/007-acceptance-integrity/spec.md) | Python workflow with a CLI, local state, real Git recovery tests and OpenCode adapter. Owns implementation and bounded local repair. | Pilot small, testable changes under human review. Require a separate product oracle before increasing scope. |
| [Code Review](../Code%20Review%20Orchestrator/docs/architecture/review-decisions.md) | Partial Python engine, including specialist and verifier execution. The CLI exposes help and version. Independent defect discovery ends at a report. | Integrate one pinned diff path. Keep 17 analytical dimensions in six conditional lenses. Test the source-only suppression gap before relying on it as a gate. |
| [System Design](../System%20Design%20Orchestration/DESIGN_DECISIONS.md) | Design only. Owns shared entities, operations, policy references, decisions and approval. | Ready for a validator prototype. Give it a payroll export with no owner, then one with a valid policy reference that permits the wrong tenant. Only the latter needs behavioral judgment. |
| [UX](../ux%20orchestrator/DESIGN-DECISIONS.md) | Specified, no product runtime. Owns approved journeys and actual browser observations. A schema probe rejected zero-pass inconclusive preflight and accepted fail without a blocker or SHA. | Correct report semantics before release use. Pilot a wrong-record handoff across two sessions. Preserve all 14 dimensions in five applicable passes. |
| [Contract Drift](../Spec%20Contract%20Dift%20Orchestrator/DESIGN_DECISIONS.md) | Design only. Owns comparing current behavior to the approved baseline. Editing a document in the same PR establishes no clause correspondence. | Pilot read-only detection on pinned ranges including deletions. Mark unknown mappings incomplete. Defer draft publication until owner approval and reconciliation work. |
| [Forensics](../Forensic%20Debugging%20Orchestrator/DESIGN_DECISIONS.md) | Design only. A repeatable symptom can be delivered without a causal conclusion. | Ready for isolated, synthetic incident fixtures. Require two matching failures on the real path. A bad fixture, flaky rerun or missing isolation prevents verification. |
| [PR Review Loop](../PR%20Review%20Loop%20Orchestrator/pr-review-decisions.md) | Design only. Owns current remote checks, feedback and publication receipts. The previous diagram connected failed verification to publication. | Specify observation first. Prove isolation, trusted publishers, conditional publication and uncertain delivery recovery before enabling writes. |
| [Advanced Analytics](../Analytics_orchestration/DESIGN-DECISIONS.md) | Partial nested implementation with profiling, schemas, Worker, sandbox code and model adapter. A direct schema probe accepted PASS with a many-to-many join blocker. | Continue with synthetic known answers. Correct review validation and demonstrate confinement and data minimization before employee data. A valid number can still describe the wrong population. |

## What the original DAG teaches

In the local [Flow 3 runner](../../lightweight-dag/src/flow3/runner.ts), the orchestration around lines 195–257 combines interrupted-run recovery, worktree salvage, reopening producers, enlarging waves and final review recovery. The completion logic around lines 293–305 combines several success conditions. These are concrete examples of coupled recovery decisions. They support the maintenance concern without establishing what caused every historical incident or how much each mechanism cost.

| Historical failure | What v2 buys | What remains |
| --- | --- | --- |
| Parallel agents build against different assumptions | One integration tip, one spec branch at a time, deterministic task order and just-in-time planning | A missing dependency is still invisible to sorting. A later change may break an earlier consumer when configured tests are shallow. |
| Restart causes duplicated work or spend | Persisted repair reservations, operation intents, attempt evidence and reconciliation against Git | An ambiguous attempt can stop the run. A reservation can be spent before useful work begins. Manual recovery is safer than replaying an unknown writer. |
| Repeated calls without learning | Local, tactical, rebuild and final budgets. Revised planners now see their subject and retrying workers see failure evidence. | A prompt with fresh evidence does not guarantee a new strategy. Local attempts can still repeat a patch. |
| Recovery mechanisms obscure product quality | Separate spec status, final gate, retained branches and unresolved errors | The old tactical shortcut could skip a task. An E2E-only final fix could regress a green build. Both have executable regressions below. |
| Context growth and slow execution | Per-spec planning avoids generating downstream tasks against speculative code. | Long handoffs, prior patches and repeated scans can still dominate. Independent reviewer roles can share the same model bias. |

Do not import wave scheduling, general producer reopening, recurring monitor agents or another recovery queue. Each creates more combinations of ownership, replay and acceptance to reason about. Serial mutation has a real latency cost and a straightforward recovery story. Measure waiting time before introducing concurrency.

## Spec-to-Build execution audit

### Intent, planning and dependency errors

[Spec selection and planning](src/dag/planning/spec_plan.py) read selected spec.md files, lock IDs, directories and text digests and request order and coverage reviews. [Task planning](src/dag/planning/task_plan.py) sees one spec, conventions, a repository summary, accumulated handoff and a post-mortem on rebuild. The planner revises once and receives one additional targeted correction for invalid structure. The read-only guard now covers raw draft reviews too. The original separate invalid-draft branch lacked that guard.

Both planners previously received revision comments in a fresh provider call without the actual proposed graph. The revision now receives previousPlan, and the correction receives the failed revision. A regression deliberately introduces an unknown edge on both levels and checks the precise input to every call. The additional input is one prior response per replacement request. No new round is needed.

[Graph validation](src/dag/graph/validate.py) and [stable sorting](src/dag/graph/topo.py) reject missing referenced IDs, cycles and uncheckable tasks. They cannot detect an omitted edge. Plan reviews are advisory after revision. The final validator receives an empty issue list, so resolution of a reviewer's high finding is not independently proven. Reusing every original objection as a permanent veto would also reject a valid revision. Keep high-risk requirements observable in acceptance tests and inspect material unresolved concerns at plan review. Do not infer coverage from task count.

Example failure to seed next. A producer switches to employee IDs while a consumer still joins on email. Both unit suites pass. A cross-module fixture with two employees sharing a historical address must return exactly the intended employee. Pin that expected record outside the generated code. If the fixture is absent, an approving reviewer and a valid graph can still ship the mistake.

### Execution, retries and repair

[Scheduling](src/dag/scheduler.py) selects the first pending spec whose dependencies are done. [Runner](src/dag/runner.py) prioritizes interrupted work. A contained failure blocks downstream specs and leaves independent work eligible. [Task execution](src/dag/execution/tasks.py) stages changes, saves attempt evidence, runs local argv checks and commits successful changes. A build task needs a diff. A verify task needs evidence. A nonempty diff or descriptive summary alone cannot demonstrate that the feature works.

The tactical path formerly jumped from a fixer directly to the spec gate. A broad passing command and an approving model could accept an exhausted task and every untouched successor. A changed tactical repair now re-enters the existing task loop, checks the failed task again, persists the passing commit and executes successors. A repair without changes cannot clear it. The prior failed attempt remains visible. A blocked coder's incidental edits cannot count as success. Retrying workers receive up to 3,500 characters from the last failure, including up to 3,000 from local evidence. No additional budget is granted. The feedback is process-local and may be absent on restart.

The [repair ladder](src/dag/repair/ladder.py) permits at most two tactical calls and one clean rebuild per spec with the default settings. A rebuild uses a post-mortem, resets the isolated spec branch to integration and replans. Exhaustion parks the branch. The final run has one separate fix. Keep failed checks, explicit product rejection, invalid reviewer output and ambiguous process termination distinct. A malformed diff opinion now halts before product repair. A valid rejection can still trigger repair. A planning provider failure can still contain the spec without attempting implementation.

### Integration, trust and evidence

Selected UTF-8 text digests are checked at planning and acceptance boundaries, including other selected specs. A missing, unreadable or changed spec stops the run. This covers spec.md only. Supporting files, tests and external acceptance criteria still need trusted ownership. The [review guard](src/dag/review/diff_review.py) also observes branch and HEAD, so a clean reviewer commit is detectable. Ignored files and changes outside the checkout are outside the digest. A comparison after a call is not process isolation.

The [spec gate](src/dag/execution/gate.py) runs current tests, build, typecheck and prior tests, with one repeat on failure. The separate [final gate](src/dag/execution/final_gate.py) may be omitted when unconfigured or nothing merged. Two E2E failures can authorize one fresh temporary branch. Review now receives actual merged requirements. A candidate must pass each distinct resolved command for the merged specs, then E2E once. Identical argv under the same checkout and timeout share a result for this final pass. A failed candidate stays available with evidence. Existing foreign branches are refused. No automatic merge to the original user branch occurs.

The supplied project configuration points spec and prior tests to the same full suite. Ordinary gates therefore do duplicate work. Keep these separate until their evidence semantics can be preserved for projects with different suites. The supplied E2E selector previously collected zero tests. The new [CLI test](tests/integration/test_cli_e2e.py) exercises a real subprocess, scripted responses, product behavior, report and Git isolation. Its product check is independent of the scripted coder. It does not measure live coding quality. The default fake response file still describes plan-only behavior for the first feature.

Treat this runner as trusted local automation. A model-proposed command is executable even when passed as argv with no shell. OpenCode receives environment and filesystem access. Keep production credentials and employee data out of pilot checkouts and logs. Passing type checks and prompts asking a model to stay in scope do not establish confinement.

### Recovery, observability and cost

[Reconciliation](src/dag/state/reconcile.py) reconciles merge evidence, open operations, task commits, ambiguous attempts and Git identity. The tests cover interrupted task commits, interrupted handoff, Tier 2 reset and resume, controller contention and retained Git changes. The controller refuses a corrupt primary snapshot instead of restoring a potentially older budget. The [earlier audit](AUDIT-TODO.md) and its [scheduler](specs/006-audit-hardening/evidence/scheduler/REPORT.md) and [recovery](specs/006-audit-hardening/evidence/recovery/REPORT.md) EveryState reports concern bounded models. I did not re-run those models or use them to certify the new paths.

Three recovery costs remain material.

- An interrupted takeover can leave a manual guard. Stale-owner inspection costs operator time but avoids racing a replacement owner.
- A Tier 2 reservation can precede a crash before reset intent. The rebuild can be consumed without running. A crash between a successful tactical commit and the recheck can likewise require inspection or further budget. Do not refund automatically after an unknown outcome.
- A nonterminal attempt blocks automatic replay. Even acknowledgement of process stoppage does not establish its result. Inspect HEAD, attempt patch, evidence, journal and persisted task state. Preserve the branch when uncertain. Resume tests exercise specific crash points, not every write interleaving.

The [watchdog](src/dag/process/watchdog.py) separates idle and wall time. The [OpenCode adapter](src/dag/providers/opencode.py) relays nested activity. Quiet valid tools can hit the idle limit, while verbose unproductive work can continue to the wall limit. Under the supplied configuration those limits are 300/1,800 seconds for nonworkers and 600/3,600 for workers. A stream of output only proves activity. Logs, attempts, stdout, stderr, review records and the run report give useful evidence. A planning call without a completion receipt can still be difficult to diagnose from the journal alone. Per-call token cost and meaningful forward progress are not measured comprehensively.

For a normal successful run with S specs and T total tasks, expect 4 + 5S + T provider requests. The four are initial planning, two reviews and revision. Each spec repeats those four and adds diff review. A single one-task feature therefore needs ten requests before internal tool turns. Corrections, local retries, re-review, post-mortems and rebuilds add more. With 60 tasks and three coder attempts each, a full initial pass and a full rebuild could consume up to 360 coder calls for one spec, assuming each task succeeds on its last try and a later gate forces the rebuild. This is a conditional bound on coder work within those two plans, not a prediction or total spend cap.

For trivial work, use a direct change with tests. For the pilot, compare the existing two reviews against a single focused review on the same pinned fixtures before dropping either. Measure correct solutions per wall hour, provider requests and tokens per independently accepted solution, repeated identical patches, false approvals and operator minutes. Count failures and rework in the denominator. Avoid adding a dashboard or monitor model until missing evidence prevents a specific decision.

### Change record and adversarial evidence

[Feature 007](specs/007-acceptance-integrity/plan.md) preserves the [previous diagram](specs/007-acceptance-integrity/architecture-v2.mmd) and updates [v2.1](mermaid%20diagram.md.txt). [Regression tests](tests/integration/test_acceptance_integrity.py) use real temporary Git repositories and injected provider behavior. The first nine cases all failed against the earlier implementation, including four malformed or contradictory payloads. The initial final-fix test subsequently exposed an incorrect test reference to a literal integration branch. It now inspects the actual branch recorded by the run.

| Challenge | Required evidence |
| --- | --- |
| Local check remains red despite a green outer suite | No successful run and no dependent dispatch |
| Tactical repair makes local check green | Two original attempts, then exactly one dependent task and a successful run |
| Blocked worker leaves incidental changes | A fresh attempt receives the blocker |
| Coder rewrites acceptance text | Halt before diff approval, preserve evidence |
| Missing flags, string approval or approval with high severity | Typed provider failure |
| Reviewer commits an edit or returns incomplete approval | Halt without invoking a product fixer |
| Final fixer makes E2E green by breaking build | Exit 5, parked fix, original integration tree excludes the patch |
| Existing final branch | No fixer invocation and foreign tip unchanged |
| Stateless planner revises and corrects both DAG levels | Each request receives the actual previous graph |
| CLI builds a synthetic leave feature | Behavior checked on integration, report passes, main unchanged |

## Portfolio decisions

Use the smallest combination appropriate to the work. For example, changing leave approval policy can require System Design to specify tenant and role boundaries, UX to specify the requester and approver journey, and Build to implement a reviewed feature spec. A new conditional access branch merits Code Review. A regression that cannot be explained merits Forensics. Drift should identify disagreement with the approved policy even if a README changed. PR Review Loop only becomes relevant when remote feedback exists. Analytics can examine completion rates on approved data but cannot certify an authorization rule. This is a worked example of ownership, not an automated workflow.

Keep individual evidence formats. Where a human or a future caller transfers results, verify the repository, exact revision or dataset identity, approved input version, executed scope, unresolved gaps and relevant receipts. A revision hash identifies content. It does not establish who approved it. System Design and UX use different field names. Build does not automatically validate either sealed package or consume external QA and Code Review reports as its own diff verdict. The proposed arrows in older handoffs must not imply interoperability.

### Alternatives and complexity

| Rejected approach | Reason and simpler choice |
| --- | --- |
| Shared orchestration runtime, automatic routing or nested fixer calls | Broader failure ownership and multiplying budgets. Keep explicit human-controlled handoffs. |
| One reviewer per dimension or one generalist for all changes | The first repeats context, the second obscures coverage. Keep the six lens groupings, selective routing and evidence-based candidate verification. |
| Automatic recovery from every crash | A writer may still own a worktree or a remote action may have completed. Reconcile observable effects and stop on unresolved ambiguity. |
| Fresh model review after every correction | Adds serial calls and still cannot demonstrate an actual consumer outcome. Use the current review and object-level tests. |
| Treat every historical edge case as a new feature | Require a reproducible failure, a material plausible consequence or an explicit contract before expanding the runner. |
| Replacing all workflows with static DAGs | Stable build dependencies fit graphs. An incident investigation or analytic question can change direction with evidence. Bound those investigations directly. |

The primary changes add checks to existing boundaries, no new roles, services, dependencies, persistent states or budget types. Removing duplicate task-review code decreases one maintenance burden. Rechecking digests adds file reads. Read-only guards perform extra Git lookups. Revision inputs and final review use more context. A final repair can require up to four commands per merged spec before deduplication, plus E2E. Strict payload checks can reject useful but malformed responses. These costs buy explicit failure evidence and fewer paths to false success in the demonstrated cases. There is no measured net speedup.

The seven design changes trade some extra local evidence for less speculative work. Source activation avoids universal review fan-out. Failed PR batches cannot proceed to publication. Drift and UX can report missing coverage. Forensics can finish with a useful reproduction and no invented cause. System Design binds approval to actual content. Analytics retains three roles and requires independent review for stronger claims. All eight current Mermaid flows parsed with Mermaid 11 in a temporary tool directory. Parsing validates syntax only.

### Investment order

1. Prove Build on a small multi-spec repository with a held-out integration oracle, one missing edge and a mid-run interruption. Compare recovery and validated output to a direct implementation. Reject a green run with incorrect behavior.
2. Complete the read-only Code Review CLI path and test the six lenses against seeded defects and clean controls. In parallel, prototype the System Design validator and resolve the UX report contradictions if the next product is interactive.
3. Pilot Forensics and Drift on real recurring failure classes with sanitized fixtures. Start PR observation when trusted publisher identities are available. Delay writes until remote reconciliation is demonstrated.
4. Keep Analytics on a separate synthetic pilot until its review, lineage and execution environment are proven. Do not make employee data the first isolation test.

## Validation record

The supplied selector `python -m pytest -q -m e2e` initially selected zero cases out of 172. After adding the CLI fixture it passed independently. The [test suite](tests/integration/test_acceptance_integrity.py) also covers a foreign branch, invalid reviews and stateless planner revisions. A single-process full run after correcting the new tests and adding revision context passed 176 tests with one opt-in skip. The subsequent reviewer-permission change added two tests.

### Live DeepSeek trial

I used isolated temporary Git repositories, OpenCode v2.4.1 and opencode-go/deepseek-v4.1-flash#high. The CLI rejected a separate --variant flag before the first model call. Each measured trial used a fresh checkout and the same tiny synthetic requirement. Implement a typed remaining-leave function with a floor of zero, reject negative inputs and include unittest coverage. The harness compiled leave.py, ran strict mypy, ran the named test module and unittest discovery, and checked two examples in a separate E2E command. The independent product check covers every pair of integers from -2 through 40 inclusive. Negative inputs must raise ValueError. All other results must equal max(0, granted minus used). These checks do not represent a full HR product.

1. The first run stopped during task review after 250.76 seconds. Four issues lacked suggestedFix. The controller parked the spec with no product repair spend, left integration at the base and omitted E2E. Seven sessions consumed 80,688 input, 5,315 output and 11,118 reasoning tokens, with 235,264 cache-read tokens reported separately. This is development time and model work with no delivered feature.
2. The next trial included explicit required issue keys and the previous draft in revision calls. The ordering reviewer inspected its peer's saved report and looked outside the synthetic checkout at earlier examples and the orchestrator source. The reviewer's objections about zero-test discovery and omitted negative coverage were relevant. Its independence was compromised. The reviewer took about 291 seconds including tool activity, without triggering the idle watchdog. The plan split a single function into two build and two verify calls. I subsequently clarified FR-017 to pair small changes with their tests and require a distinct cross-task outcome for separate verification. The drafts in trials two and three predate that wording. The effect on actual decomposition remains unmeasured.
3. I restricted spec and task review to the supplied plan evidence. The adapter removes automatic approval and sets the selected agent's tool permissions to deny in child configuration only. The installed CLI's debug agent listing showed the override. This preserves the two analytical roles while excluding unsolicited scans. It also limits their ability to discover missing repository context. The planner and diff reviewer retain repository access. An agent permission setting is not a sandbox.

The following measurements use OpenCode's session metadata, with tool counts derived from tool entries in sanitized exports. Keep input, reasoning, output and cache fields separate. No money estimate, extrapolated success rate or causal speedup is supported by these development trials. Session times exclude some process startup and controller work. The project-level rollup excludes separate CLI smoke tests.

**First three trials, four plan review sessions per trial** including both spec reviews and both task reviews. These are the first four plan reviews in each trial and exclude planners, coding, diff review and any rebuild.

| Trial | Tool entries | Input | Output | Reasoning | Cache reads | Sum of session seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial | 19 | 48,705 | 2,819 | 9,837 | 211,584 | 170.86 |
| Explicit fields and revision context | 35 | 84,238 | 4,337 | 25,852 | 477,952 | 370.50 |
| Restricted review tools | 0 | 11,006 | 715 | 10,145 | 1,024 | 127.58 |

The restricted ordering reviewer still flagged that a passing test command could prove nothing about discovery. Its peer approved coverage. This is a concrete reason to keep the two perspectives for now. Independence here means no observed reviewer tool use in these sessions. The two roles still used the same model and could share blind spots. Review effort remained substantial even without tools.

### What the live runs exposed

**A bad check can be more costly than a product defect.** In the second trial the planner required exactly one test class, exactly four methods and a particular set of integer literals inside a negative-input test. The original feature requested outcomes only. The generated check collected integer ast.Constant values and required the set to include -1 and 0. Parsing (-1, 0) produced a unary minus applied to the constant 1 and the constant 0. The observed set was {0, 1}. The check failed and the worker reported a blocker. I stopped this disposable trial during the next local retry and confirmed the controller and child processes exited. There is no final verdict for this trial. This was operator intervention, not automatic detection or successful recovery.

Keep the ordinary behavior oracle independent. The updated planning guidance groups small features with tests. It does not prevent a planner from generating arbitrary structural conditions. If repeated pilot failures point to bad commands, prefer using the existing rebuild path with the failed command and evidence. Do not add an AST-specific exception, silently weaken the check, or assume a worker claiming a bad check is right.

In the third trial the planner produced five tasks, two building and three verifying. I exported leave.py and test_leave.py from task commit 86bd8a2614ecafa6e1d7dc61a974e769d80374a2 into a separate clean temporary directory. All five unit tests, strict mypy and 1,849 independent input pairs passed there. That establishes behavior for this sample at this commit, separately from the workflow verdict. The cost of three additional verify workers deserves attention. Before replacing them with command-only checks, establish which checks already cover the intended cross-component behavior and which verify tasks actually require interpretation or new test code.

The third trial's last verify task expected two untracked files from earlier tasks. Git showed a clean status and exactly the two expected additions when comparing main to HEAD. The worker flagged the invalid assumption. I stopped the isolated run during the retry and confirmed its child processes exited. This was correct sample behavior with an incomplete workflow. Neither interrupted trial reached integration. No credit for end-to-end success is assigned to either.

**Planning change after those trials.** A single instruction now explains the staging and commit order to both task planners and reviewers. It calls for direct behavior checks and named test commands and discourages invented source layout, fixed test counts, and duplicate checks. This adds no calls. It may still fail on unusual repositories. For the last synthetic trial only, I set local retries, tactical repairs and clean rebuilds to zero. That tests the new plan on its first execution without spending more cycles on a bad oracle. Production limits are unchanged. This trial exercised first-attempt execution. The deterministic suite covers controlled repair and interruption scenarios.

### Final trial and acceptance

Both task reviewers rejected the redundant verification task and the unprovable Git condition before execution. The revised plan paired implementation and tests in one task. OpenCode recorded ten sessions, including four planning reviews with zero tool entries. Total reported usage was 78,072 input, 4,564 output, 5,917 reasoning and 99,840 cache-read tokens. A single feature still incurred eight planning and plan-review calls. This is expensive for such a small change.

The controller completed in 217.00 seconds with no retries or repairs, one merged task on integration/run-007 and an unchanged main branch in the temporary repository. The task check, spec tests, compilation, strict mypy, prior tests and final E2E passed. The generated unittest module contained five cases. A separate run of 1,849 held-out input pairs against integration passed. The [trial evidence](specs/007-acceptance-integrity/pilot-evidence.json) records the exact requirement, task and session summaries, interrupted attempts and available check results. The live runs used synthetic repositories only. No project commit or push was performed.

The last project verification used the local virtual environment. Compilation with python -m compileall -q src, mypy src on 53 files and ruff check . passed. Pytest collected 179 tests. Four disjoint runs covered every contract, integration and unit test with 4, 16, 18 and 140 passes respectively. The sole skip was the opt-in live plan-only test. The four actual OpenCode pilots above were run separately. No sibling implementation, release or external publication was tested.
