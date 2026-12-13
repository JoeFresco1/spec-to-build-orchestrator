---- MODULE Containment ----
\* Abstract model of Tier-3 containment in src/dag/repair/ladder.py
\* (contain_spec -> block_dependents) and src/dag/graph/containment.py.
\*
\* Graph: A -> B -> C, with independent D.
\*   A fails  => B and C must become blocked; D must be unaffected.
\*
\* PartialBlocking = TRUE is a deliberate mutation: it blocks only direct
\* dependents, the failure mode the transitive closure prevents.

EXTENDS Naturals

CONSTANT PartialBlocking

Specs == {"A", "B", "C", "D"}

Deps == [A |-> {}, B |-> {"A"}, C |-> {"B"}, D |-> {}]
DirectDependents == [A |-> {"B"}, B |-> {"C"}, C |-> {}, D |-> {}]
TransitiveDependents == [A |-> {"B", "C"}, B |-> {"C"}, C |-> {}, D |-> {}]
Ancestors == [A |-> {}, B |-> {"A"}, C |-> {"A", "B"}, D |-> {}]

VARIABLES status, everDone

vars == <<status, everDone>>

Init ==
  /\ status = [s \in Specs |-> "pending"]
  /\ everDone = {}

Start(s) ==
  /\ status[s] = "pending"
  /\ \A d \in Deps[s]: status[d] = "done"
  /\ status' = [status EXCEPT ![s] = "running"]
  /\ UNCHANGED everDone

Complete(s) ==
  /\ status[s] = "running"
  /\ status' = [status EXCEPT ![s] = "done"]
  /\ everDone' = everDone \cup {s}

\* contain_spec: mark the failed spec and all transitive dependents blocked,
\* preserving already-done work.
Contain(s) ==
  LET blocked == IF PartialBlocking THEN DirectDependents[s] ELSE TransitiveDependents[s]
  IN /\ status[s] = "running"
     /\ status' = [t \in Specs |->
                      IF t = s THEN "failed"
                      ELSE IF t \in blocked /\ status[t] /= "done" THEN "blocked"
                      ELSE status[t]]
     /\ UNCHANGED everDone

Next == \E s \in Specs: Start(s) \/ Complete(s) \/ Contain(s)

Spec == Init /\ [][Next]_vars

TypeOK ==
  /\ \A s \in Specs: status[s] \in {"pending", "running", "done", "failed", "blocked"}
  /\ everDone \subseteq Specs

\* Completed work is never converted to blocked or failed.
DonePreserved ==
  everDone = {s \in Specs: status[s] = "done"}

FailedNotDone ==
  \A s \in Specs: status[s] = "failed" => s \notin everDone

\* A spec only starts after all dependencies are done; completed dependencies
\* never become undone, so this is stable.
RunnableDepsDone ==
  \A s \in Specs:
    status[s] \in {"running", "done"} => \A d \in Deps[s]: status[d] = "done"

\* Every failed spec's transitive dependents are blocked.
FailedBlocksTransitive ==
  \A s \in Specs:
    status[s] = "failed" =>
      \A t \in TransitiveDependents[s]: status[t] = "blocked"

\* Every blocked spec is caused by some failed ancestor.
BlockedHasFailedAncestor ==
  \A s \in Specs:
    status[s] = "blocked" =>
      \E a \in Ancestors[s]: status[a] = "failed"

\* The independent peer is never blocked by A's failure.
IndependentUnaffected ==
  status["A"] = "failed" => status["D"] /= "blocked"

\* Blocked specs are never running.
BlockedNeverRuns ==
  \A s \in Specs: status[s] = "blocked" => status[s] /= "running"

====
