---- MODULE RepairBudget ----
\* Abstract model of the persisted Tier-1 / Tier-2 repair budget in
\* src/dag/repair/ladder.py and src/dag/state/reconcile.py.
\*
\* Code mapping:
\*   ReserveT1      reserve_tier1: increment spec.tier1_fixes_used, save_state
\*   SaveT1         save_state(paths, state) inside reserve_tier1
\*   JournalT1      Journal.append("budget-reserved", ...) after the snapshot
\*   StartFixer     invoke_tier1_fixer (model/provider call)
\*   FixerFails/Passes  attempt record + branch evaluation
\*   ReserveT2      reserve_tier2: increment spec.tier2_rebuilds_used, save_state
\*   SaveT2         save_state inside reserve_tier2
\*   JournalT2      Journal.append("budget-reserved", ...) after the snapshot
\*   StartRebuild   _tier2_rebuild: post-mortem, reset, re-plan
\*   CompleteRebuild  reset_for_tier2 + new task plan, then outer loop
\*   Contain        _contain_exhausted: both tiers unavailable
\*   Crash          process death; durable snapshot + journal + attempts survive
\*   Resume         reconcile + merge_budgets: max(snapshot, journal, attempts)
\*
\* The model is per-spec and intentionally omits task execution, Git, and the
\* model provider. It checks the budget protocol, not the whole runner.

EXTENDS Naturals

CONSTANTS MaxT1, MaxT2, LossyResume

VARIABLES
  memT1, memT2,              \* in-memory SpecNode counters
  diskT1, diskT2,            \* atomically replaced run-state.json snapshot
  journalT1, journalT2,      \* max counters recorded in budget-reserved events
  attemptT1, attemptT2,      \* any tier1-fix / tier2-rebuild attempt record
  fixesStarted, rebuildsStarted,
  everContained,
  pc

vars == <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
          attemptT1, attemptT2, fixesStarted, rebuildsStarted,
          everContained, pc>>

Max(a, b) == IF a > b THEN a ELSE b

Init ==
  /\ memT1 = 0 /\ memT2 = 0
  /\ diskT1 = 0 /\ diskT2 = 0
  /\ journalT1 = 0 /\ journalT2 = 0
  /\ attemptT1 = FALSE /\ attemptT2 = FALSE
  /\ fixesStarted = 0 /\ rebuildsStarted = 0
  /\ everContained = FALSE
  /\ pc = "failing"

\* tier1_available: spec.tier1_fixes_used < min(2, config.run.max_tier1_fixes)
ReserveT1 ==
  /\ pc = "failing"
  /\ memT1 < 2
  /\ memT1 < MaxT1
  /\ memT1' = memT1 + 1
  /\ pc' = "t1_reserved"
  /\ UNCHANGED <<memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

SaveT1 ==
  /\ pc = "t1_reserved"
  /\ diskT1' = memT1
  /\ pc' = "t1_saved"
  /\ UNCHANGED <<memT1, memT2, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

JournalT1 ==
  /\ pc = "t1_saved"
  /\ journalT1' = Max(journalT1, memT1)
  /\ pc' = "t1_ready"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

\* The fixer is only invoked after the reservation was written to disk.
StartFixer ==
  /\ pc = "t1_ready"
  /\ fixesStarted < memT1
  /\ fixesStarted' = fixesStarted + 1
  /\ pc' = "t1_running"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, rebuildsStarted, everContained>>

FixerFails ==
  /\ pc = "t1_running"
  /\ attemptT1' = TRUE
  /\ pc' = "failing"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT2, fixesStarted, rebuildsStarted, everContained>>

FixerPasses ==
  /\ pc = "t1_running"
  /\ attemptT1' = TRUE
  /\ pc' = "done"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT2, fixesStarted, rebuildsStarted, everContained>>

ReserveT2 ==
  /\ pc = "failing"
  /\ memT2 < 1
  /\ memT2 < MaxT2
  /\ memT2' = memT2 + 1
  /\ pc' = "t2_reserved"
  /\ UNCHANGED <<memT1, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

SaveT2 ==
  /\ pc = "t2_reserved"
  /\ diskT2' = memT2
  /\ pc' = "t2_saved"
  /\ UNCHANGED <<memT1, memT2, diskT1, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

JournalT2 ==
  /\ pc = "t2_saved"
  /\ journalT2' = Max(journalT2, memT2)
  /\ pc' = "t2_ready"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

StartRebuild ==
  /\ pc = "t2_ready"
  /\ rebuildsStarted < memT2
  /\ rebuildsStarted' = rebuildsStarted + 1
  /\ pc' = "t2_reset"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, everContained>>

CompleteRebuild ==
  /\ pc = "t2_reset"
  /\ attemptT2' = TRUE
  /\ pc' = "failing"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, fixesStarted, rebuildsStarted, everContained>>

\* _contain_exhausted is reached only when neither tier is available.
Contain ==
  /\ pc = "failing"
  /\ memT1 >= MaxT1
  /\ memT2 >= MaxT2
  /\ everContained' = TRUE
  /\ pc' = "contained"
  /\ UNCHANGED <<memT1, memT2, diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted>>

\* Process death: unsaved in-memory increments are lost; the snapshot, journal
\* events, and attempt records that reached durable storage survive.
Crash ==
  /\ pc \in {"failing", "t1_reserved", "t1_saved", "t1_ready", "t1_running",
             "t2_reserved", "t2_saved", "t2_ready", "t2_reset"}
  /\ memT1' = diskT1
  /\ memT2' = diskT2
  /\ pc' = "crashed"
  /\ UNCHANGED <<diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

\* reconcile.merge_budgets: max(snapshot, journal max, attempt floor).
\* LossyResume = TRUE is a deliberate mutation (reset budgets) for the
\* counterexample check; the real code never does this.
Resume ==
  /\ pc = "crashed"
  /\ memT1' = IF LossyResume
                THEN 0
                ELSE Max(diskT1, Max(journalT1, IF attemptT1 THEN 1 ELSE 0))
  /\ memT2' = IF LossyResume
                THEN 0
                ELSE Max(diskT2, Max(journalT2, IF attemptT2 THEN 1 ELSE 0))
  /\ pc' = "failing"
  /\ UNCHANGED <<diskT1, diskT2, journalT1, journalT2,
                 attemptT1, attemptT2, fixesStarted, rebuildsStarted, everContained>>

Next ==
  \/ ReserveT1 \/ SaveT1 \/ JournalT1 \/ StartFixer
  \/ FixerFails \/ FixerPasses
  \/ ReserveT2 \/ SaveT2 \/ JournalT2 \/ StartRebuild \/ CompleteRebuild
  \/ Contain \/ Crash \/ Resume

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety invariants                                                       *)
(***************************************************************************)

TypeOK ==
  /\ memT1 \in 0..2 /\ memT2 \in 0..1
  /\ diskT1 \in 0..2 /\ diskT2 \in 0..1
  /\ journalT1 \in 0..2 /\ journalT2 \in 0..1
  /\ fixesStarted \in 0..2 /\ rebuildsStarted \in 0..1
  /\ pc \in {"failing", "t1_reserved", "t1_saved", "t1_ready", "t1_running",
             "t2_reserved", "t2_saved", "t2_ready", "t2_reset",
             "crashed", "contained", "done"}

BudgetBounds ==
  /\ memT1 <= 2 /\ memT2 <= 1
  /\ fixesStarted <= 2 /\ rebuildsStarted <= 1
  /\ fixesStarted <= MaxT1 /\ rebuildsStarted <= MaxT2

\* No provider call can happen without a reservation already recorded in memory.
NoFixWithoutReservation ==
  /\ fixesStarted <= memT1
  /\ rebuildsStarted <= memT2

\* The in-memory counter never falls below the durable snapshot.
DurableBudgetNotAhead ==
  /\ memT1 >= diskT1
  /\ memT2 >= diskT2

\* A budget-reserved journal event is only appended after the snapshot.
JournalNotAhead ==
  /\ journalT1 <= memT1
  /\ journalT2 <= memT2

\* An attempt record is only written after the corresponding reservation.
AttemptsNotAhead ==
  /\ (attemptT1 => memT1 >= 1)
  /\ (attemptT2 => memT2 >= 1)

DiskBounded ==
  /\ diskT1 <= 2 /\ diskT2 <= 1

ContainedOnlyWhenExhausted ==
  everContained => (memT1 >= MaxT1 /\ memT2 >= MaxT2)

\* At containment time the consumed budgets are durable, not memory-only.
ContainedBudgetsDurable ==
  everContained => (memT1 <= diskT1 /\ memT2 <= diskT2)

\* A rebuild is never started before its reservation is on disk.
Tier2ReservationDurableBeforeUse ==
  rebuildsStarted = 1 => diskT2 = 1

\* At containment, a consumed Tier-2 reservation is durable even if the
\* interruption prevented the rebuild from starting.
Tier2ReservationSurvivesInterruption ==
  everContained /\ memT2 = 1 => diskT2 = 1

(***************************************************************************)
(* Progress-ish safety: a Tier-2 reservation that is never followed by a   *)
(* rebuild cannot be silently re-offered. It is consumed.                  *)
(***************************************************************************)
Tier2ConsumedOnce ==
  rebuildsStarted <= memT2

====
