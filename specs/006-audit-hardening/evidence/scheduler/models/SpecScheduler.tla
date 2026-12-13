---- MODULE SpecScheduler ----
\* Formal model of src/dag/scheduler.py, the per-spec loop in src/dag/runner.py,
\* and the state invariants in src/dag/models/run_state.py.
\*
\* Scope/assumptions:
\*   * Three spec nodes a, b, c with the fixed acyclic graph a -> b -> c.
\*   * Order is the locked state.specs list order.  The model deliberately allows
\*     a non-topological order (Reverse = TRUE), because RunState only requires
\*     acyclicity.
\*   * Git, LLM calls and the final E2E gate are abstracted away.  A spec that
\*     starts is assumed either to merge (done) or to fail (failed/parked).
\*   * InitialFailed models a schema-valid run-state.json loaded by `dag resume`:
\*     the node is failed with parkedBranch and blockingCause, while its
\*     dependents are still pending.
EXTENDS Naturals, Sequences, FiniteSets

CONSTANT Specs, Reverse, InitialFailed

Order == IF Reverse THEN <<"c", "b", "a">> ELSE <<"a", "b", "c">>

Deps == [s \in Specs |->
          IF s = "a" THEN {}
          ELSE IF s = "b" THEN {"a"}
          ELSE IF s = "c" THEN {"b"}
          ELSE {}]

Dependents(x) == {n \in Specs : x \in Deps[n]}

\* Three-node transitive closure; adequate for this model's acyclic chains.
TransDependents(x) ==
  LET D1 == Dependents(x)
      D2 == {n \in Specs : \E m \in D1 : m \in Deps[n]}
      D3 == {n \in Specs : \E m \in D2 : m \in Deps[n]}
  IN D1 \cup D2 \cup D3

Ancestors(x) ==
  LET A1 == Deps[x]
      A2 == {n \in Specs : \E m \in A1 : n \in Deps[m]}
      A3 == {n \in Specs : \E m \in A2 : n \in Deps[m]}
  IN A1 \cup A2 \cup A3

VARIABLES status, hasCommit, hasMerge, hasParked, hasCause, blockedBy,
          runStatus, scanning, scan

vars == <<status, hasCommit, hasMerge, hasParked, hasCause, blockedBy,
          runStatus, scanning, scan>>

Init ==
  /\ status = [s \in Specs |-> IF s \in InitialFailed THEN "failed" ELSE "pending"]
  /\ hasCommit = [s \in Specs |-> FALSE]
  /\ hasMerge = [s \in Specs |-> FALSE]
  /\ hasParked = [s \in Specs |-> s \in InitialFailed]
  /\ hasCause = [s \in Specs |-> s \in InitialFailed]
  /\ blockedBy = [s \in Specs |-> {}]
  /\ runStatus = "running"
  /\ scanning = TRUE          \* the resume loop begins with propagate_pending_containment
  /\ scan = 1

Start(s) ==
  /\ runStatus \in {"planned", "running"}
  /\ ~scanning
  /\ \A r \in Specs : status[r] # "running"
  /\ status[s] = "pending"
  /\ \A d \in Deps[s] : status[d] = "done"
  /\ status' = [u \in Specs |-> IF u = s THEN "running" ELSE status[u]]
  /\ UNCHANGED <<hasCommit, hasMerge, hasParked, hasCause, blockedBy,
                 runStatus, scanning, scan>>

Complete(s) ==
  /\ runStatus \in {"planned", "running"}
  /\ ~scanning
  /\ status[s] = "running"
  /\ status' = [u \in Specs |-> IF u = s THEN "done" ELSE status[u]]
  /\ hasCommit' = [u \in Specs |-> IF u = s THEN TRUE ELSE hasCommit[u]]
  /\ hasMerge' = [u \in Specs |-> IF u = s THEN TRUE ELSE hasMerge[u]]
  /\ hasParked' = [u \in Specs |-> IF u = s THEN FALSE ELSE hasParked[u]]
  /\ hasCause' = [u \in Specs |-> IF u = s THEN FALSE ELSE hasCause[u]]
  /\ UNCHANGED <<blockedBy, runStatus, scanning, scan>>

\* src/dag/repair/ladder.py:contain_spec -> graph/containment.py:block_dependents
Contain(s) ==
  /\ runStatus \in {"planned", "running"}
  /\ ~scanning
  /\ status[s] = "running"
  /\ LET blocked == {u \in TransDependents(s) : status[u] # "done"} IN
       /\ status' = [u \in Specs |->
                       IF u = s THEN "failed"
                       ELSE IF u \in blocked THEN "blocked"
                       ELSE status[u]]
       /\ hasParked' = [u \in Specs |-> IF u = s THEN TRUE ELSE hasParked[u]]
       /\ hasCause' = [u \in Specs |->
                         IF u = s \/ u \in blocked THEN TRUE ELSE hasCause[u]]
       /\ blockedBy' = [u \in Specs |->
                          IF u \in blocked THEN blockedBy[u] \cup {s}
                          ELSE blockedBy[u]]
  /\ UNCHANGED <<hasCommit, hasMerge, runStatus, scanning, scan>>

\* scheduler.py:propagate_pending_containment, one full pass over state.specs.
BeginPropagation ==
  /\ runStatus \in {"planned", "running"}
  /\ ~scanning
  /\ scanning' = TRUE
  /\ scan' = 1
  /\ UNCHANGED <<status, hasCommit, hasMerge, hasParked, hasCause, blockedBy,
                 runStatus>>

PropagateOne ==
  /\ runStatus \in {"planned", "running"}
  /\ scanning
  /\ scan <= Len(Order)
  /\ LET s == Order[scan] IN
       IF status[s] = "pending"
          /\ (\E d \in Deps[s] : status[d] \in {"failed", "blocked"})
       THEN \E d \in Deps[s] :
              /\ status[d] \in {"failed", "blocked"}
              /\ status' = [u \in Specs |-> IF u = s THEN "blocked" ELSE status[u]]
              /\ blockedBy' = [u \in Specs |-> IF u = s THEN {d} ELSE blockedBy[u]]
              /\ hasCause' = [u \in Specs |-> IF u = s THEN TRUE ELSE hasCause[u]]
       ELSE /\ status' = status
            /\ blockedBy' = blockedBy
            /\ hasCause' = hasCause
  /\ UNCHANGED <<hasCommit, hasMerge, hasParked, runStatus, scanning>>
  /\ scan' = scan + 1

EndPropagation ==
  /\ runStatus \in {"planned", "running"}
  /\ scanning
  /\ scan = Len(Order) + 1
  /\ scanning' = FALSE
  /\ UNCHANGED <<status, hasCommit, hasMerge, hasParked, hasCause, blockedBy,
                 runStatus, scan>>

\* runner.py:_run_loop break + _finish_run (final gate abstracted away).
FinishRun ==
  /\ runStatus \in {"planned", "running"}
  /\ ~scanning
  /\ \A s \in Specs : status[s] # "running"
  /\ \A s \in Specs : ~(status[s] = "pending"
                        /\ (\A d \in Deps[s] : status[d] = "done"))
  /\ runStatus' = IF \A s \in Specs : status[s] = "done" THEN "completed" ELSE "failed"
  /\ UNCHANGED <<status, hasCommit, hasMerge, hasParked, hasCause, blockedBy,
                 scanning, scan>>

Next ==
  \/ \E s \in Specs : Start(s) \/ Complete(s) \/ Contain(s)
  \/ BeginPropagation
  \/ PropagateOne
  \/ EndPropagation
  \/ FinishRun

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Invariants                                                                *)
(***************************************************************************)

TypeOK ==
  /\ status \in [Specs -> {"pending", "running", "done", "blocked", "failed"}]
  /\ hasCommit \in [Specs -> BOOLEAN]
  /\ hasMerge \in [Specs -> BOOLEAN]
  /\ hasParked \in [Specs -> BOOLEAN]
  /\ hasCause \in [Specs -> BOOLEAN]
  /\ blockedBy \in [Specs -> SUBSET Specs]
  /\ runStatus \in {"planned", "running", "completed", "failed"}
  /\ scanning \in BOOLEAN
  /\ scan \in 1..(Len(Order) + 1)

DoneCoherent ==
  \A s \in Specs : status[s] = "done" => (hasCommit[s] /\ hasMerge[s] /\ ~hasParked[s])

FailedCoherent ==
  \A s \in Specs : status[s] = "failed" => (hasParked[s] /\ hasCause[s])

BlockedCoherent ==
  \A s \in Specs : status[s] = "blocked" => (blockedBy[s] # {} /\ hasCause[s])

RunningDepsDone ==
  \A s \in Specs : status[s] = "running" =>
    (\A d \in Deps[s] : status[d] = "done")

AtMostOneRunning ==
  \A s, t \in Specs : (status[s] = "running" /\ status[t] = "running") => s = t

\* No pending node may sit below a failed/blocked ancestor once a propagation
\* pass has completed.  This is the closure promise of Tier 3 containment.
NoPendingBelowContainment ==
  ~scanning =>
    (\A s \in Specs :
       status[s] = "pending" =>
         (\A a \in Ancestors(s) : status[a] # "failed" /\ status[a] # "blocked"))

FinishedAllTerminal ==
  runStatus \in {"completed", "failed"} =>
    (\A s \in Specs : status[s] \in {"done", "failed", "blocked"})

CompletedAllDone ==
  runStatus = "completed" => (\A s \in Specs : status[s] = "done")

====
