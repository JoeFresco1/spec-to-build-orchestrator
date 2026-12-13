---- MODULE TaskExecution ----
\* Formal model of src/dag/execution/tasks.py:execute_task_plan and
\* src/dag/models/plan.py:TaskExecutionState.
\*
\* Scope/assumptions:
\*   * Three tasks t1 -> t2 -> t3; Order is the order returned by
\*     graph/topo.py:topological_sort, so it is a valid topological order.
\*   * Provider calls, local checks and Git commits are abstracted into a
\*     nondeterministic Pass/Fail outcome.  A failed attempt without a commit
\*     resets to the previous passing head; that Git detail is not state here.
\*   * max_attempts = 1 + config.run.max_task_retries, which is 1..3.
EXTENDS Naturals, Sequences, FiniteSets

CONSTANT Tasks, MaxAttempts

Order == <<"t1", "t2", "t3">>

TaskDeps == [t \in Tasks |->
              IF t = "t1" THEN {}
              ELSE IF t = "t2" THEN {"t1"}
              ELSE IF t = "t3" THEN {"t2"}
              ELSE {}]

Pos(t) == CHOOSE i \in 1..Len(Order) : Order[i] = t

Earlier(t) == {u \in Tasks : Pos(u) < Pos(t)}

VARIABLES status, attempts, exhausted, everPassed

vars == <<status, attempts, exhausted, everPassed>>

Init ==
  /\ status = [t \in Tasks |-> "pending"]
  /\ attempts = [t \in Tasks |-> 0]
  /\ exhausted = FALSE
  /\ everPassed = {}

CanStart(t) ==
  /\ ~exhausted
  /\ status[t] # "running"
  /\ status[t] # "passed"
  /\ attempts[t] < MaxAttempts
  /\ \A d \in TaskDeps[t] : status[d] = "passed"
  /\ \A u \in Earlier(t) : status[u] = "passed"

Start(t) ==
  /\ CanStart(t)
  /\ status' = [u \in Tasks |-> IF u = t THEN "running" ELSE status[u]]
  /\ attempts' = [u \in Tasks |-> IF u = t THEN attempts[u] + 1 ELSE attempts[u]]
  /\ UNCHANGED <<exhausted, everPassed>>

Pass(t) ==
  /\ status[t] = "running"
  /\ status' = [u \in Tasks |-> IF u = t THEN "passed" ELSE status[u]]
  /\ everPassed' = everPassed \cup {t}
  /\ UNCHANGED <<attempts, exhausted>>

\* The worker/check failed.  At the third attempt the while loop exits with
\* status=failed and execute_task_plan raises TaskExhausted; no later task runs.
Fail(t) ==
  /\ status[t] = "running"
  /\ status' = [u \in Tasks |-> IF u = t THEN "failed" ELSE status[u]]
  /\ exhausted' = (exhausted \/ (attempts[t] = MaxAttempts))
  /\ UNCHANGED <<attempts, everPassed>>

Next == \E t \in Tasks : Start(t) \/ Pass(t) \/ Fail(t)

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Invariants                                                                *)
(***************************************************************************)

TypeOK ==
  /\ status \in [Tasks -> {"pending", "running", "passed", "failed"}]
  /\ attempts \in [Tasks -> 0..MaxAttempts]
  /\ exhausted \in BOOLEAN
  /\ everPassed \subseteq Tasks

AttemptsBound == \A t \in Tasks : attempts[t] <= MaxAttempts

PassedStable == \A t \in Tasks : (status[t] = "passed") <=> (t \in everPassed)

RunningDepsPassed ==
  \A t \in Tasks : status[t] = "running" =>
    (\A d \in TaskDeps[t] : status[d] = "passed")

SequentialOrder ==
  \A t \in Tasks : status[t] = "running" =>
    (\A u \in Earlier(t) : status[u] = "passed")

NoRunningAfterExhaust ==
  exhausted => (\A t \in Tasks : status[t] # "running")

ExhaustMeansFinalFailure ==
  exhausted => (\E t \in Tasks : status[t] = "failed" /\ attempts[t] = MaxAttempts)

\* If a plan is neither exhausted nor complete, the next task can start.
ProgressOrExhausted ==
  (~exhausted /\ (\E t \in Tasks : status[t] # "passed")) =>
    ((\E t \in Tasks : status[t] = "running") \/
     (\E t \in Tasks : CanStart(t)))

====
