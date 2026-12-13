---- MODULE RepairBudget ----
\* Formal model of src/dag/repair/ladder.py reserve_tier1/reserve_tier2,
\* tier1_available/tier2_available, and state/reconcile.py:merge_budgets.
\*
\* Scope/assumptions:
\*   * tier1/tier2 are the persisted "used" counters.  A reservation is the
\*     code's unit of use: reserve_tier1 is called before invoke_tier1_fixer.
\*   * applied1/applied2 are ghost counters for actual fixer invocations; the
\*     production state does not store them.  They let the model state the
\*     reservation-before-use protocol as an invariant.
\*   * MaxTier1/MaxTier2 are config.run.max_tier1_fixes/max_tier2_rebuilds.
\*   * AllowRawReserve models a caller that invokes reserve_tier1/reserve_tier2
\*     directly instead of through tier1_available/tier2_available.
EXTENDS Naturals, FiniteSets

CONSTANT MaxTier1, MaxTier2, AllowRawReserve

VARIABLES tier1, tier2, applied1, applied2, maxSeen1, maxSeen2

vars == <<tier1, tier2, applied1, applied2, maxSeen1, maxSeen2>>

Max2(a, b) == IF a >= b THEN a ELSE b

Init ==
  /\ tier1 = 0 /\ tier2 = 0
  /\ applied1 = 0 /\ applied2 = 0
  /\ maxSeen1 = 0 /\ maxSeen2 = 0

\* runner.py checks tier1_available before calling reserve_tier1.
Reserve1 ==
  /\ tier1 < MaxTier1
  /\ tier1' = tier1 + 1
  /\ UNCHANGED <<tier2, applied1, applied2>>
  /\ maxSeen1' = Max2(maxSeen1, tier1')
  /\ maxSeen2' = Max2(maxSeen2, tier2')

\* A direct call of reserve_tier1: it only refuses at 2, not at the config cap.
Reserve1Raw ==
  /\ AllowRawReserve
  /\ tier1 < 2
  /\ tier1' = tier1 + 1
  /\ UNCHANGED <<tier2, applied1, applied2>>
  /\ maxSeen1' = Max2(maxSeen1, tier1')
  /\ maxSeen2' = Max2(maxSeen2, tier2')

Reserve2 ==
  /\ tier2 < MaxTier2
  /\ tier2' = tier2 + 1
  /\ UNCHANGED <<tier1, applied1, applied2>>
  /\ maxSeen1' = Max2(maxSeen1, tier1)
  /\ maxSeen2' = Max2(maxSeen2, tier2')

Reserve2Raw ==
  /\ AllowRawReserve
  /\ tier2 < 1
  /\ tier2' = tier2 + 1
  /\ UNCHANGED <<tier1, applied1, applied2>>
  /\ maxSeen1' = Max2(maxSeen1, tier1)
  /\ maxSeen2' = Max2(maxSeen2, tier2')

Use1 ==
  /\ applied1 < tier1
  /\ applied1' = applied1 + 1
  /\ UNCHANGED <<tier1, tier2, applied2, maxSeen1, maxSeen2>>

Use2 ==
  /\ applied2 < tier2
  /\ applied2' = applied2 + 1
  /\ UNCHANGED <<tier1, tier2, applied1, maxSeen1, maxSeen2>>

\* reconcile.py:merge_budgets reads reservation events and attempt records and
\* merges them with max(); j1/j2 overapproximate every evidence source.
Merge ==
  /\ \E j1 \in 0..2 :
       /\ \E j2 \in 0..1 :
            /\ tier1' = Max2(tier1, j1)
            /\ tier2' = Max2(tier2, j2)
  /\ UNCHANGED <<applied1, applied2>>
  /\ maxSeen1' = Max2(maxSeen1, tier1')
  /\ maxSeen2' = Max2(maxSeen2, tier2')

Next ==
  \/ Reserve1 \/ Reserve1Raw \/ Reserve2 \/ Reserve2Raw \/ Use1 \/ Use2 \/ Merge

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Invariants                                                                *)
(***************************************************************************)

TypeOK ==
  /\ tier1 \in 0..2 /\ tier2 \in 0..1
  /\ applied1 \in 0..2 /\ applied2 \in 0..1
  /\ maxSeen1 \in 0..2 /\ maxSeen2 \in 0..1

HardBounds == tier1 <= 2 /\ tier2 <= 1

ConfigBounds == tier1 <= MaxTier1 /\ tier2 <= MaxTier2

AppliedWithinReserved == applied1 <= tier1 /\ applied2 <= tier2

Tier1Monotone == tier1 = maxSeen1

Tier2Monotone == tier2 = maxSeen2

====
