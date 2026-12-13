---- MODULE GitRecovery ----
\* Abstract model of the per-spec Git transaction and run-state persistence in
\* src/dag/runner.py (_build_spec, _merge_and_finish), src/dag/git/branches.py,
\* src/dag/git/merge.py, and src/dag/state/reconcile.py.
\*
\* Commits:
\*   0 = base commit / initial integration head
\*   1 = one passing task commit on the spec branch
\*   2 = the merge commit on the integration branch (parents 0 and 1)
\*
\* Code mapping:
\*   StartTask        task execution + per-task commit + save_state
\*   MergeIntent      journal operation merge-spec / state intent
\*   MergeCommit      merge_spec: verified checkout + merge --no-ff
\*   RecordApplied    journal operation merge-spec / state applied
\*   PersistDone      spec.status=done, mergeCommitSha, integrationHead, save_state
\*   AppendHandoff    append_handoff with marker
\*   Tier2Reset       reset_for_tier2: git reset --hard integration
\*   Crash            process death at any point
\*   Resume           reconcile(): applied merges, open intents, task commits, git
\*
\* The model omits task retries, checks, model calls, conflict paths, and
\* configured branch prefixes. It checks merge durability and resume recovery.

EXTENDS Naturals

VARIABLES
  specStatus, diskStatus,          \* in-memory vs persisted run-state status
  branchHead,                      \* durable Git ref spec/<id>
  integrationHead, maxIntegration, \* durable integration ref / history high-water
  integrationLog,                  \* integration commits ever created
  diskCommit, diskLastPassing,     \* persisted spec.commitSha / lastPassingCommitSha
  lastPassing,                     \* in-memory last passing commit
  diskMergeSha, stateMergeSha,
  journalOp, journalExpected, journalPost, journalPre,
  handoffCount, taskCommits, mergeCommits,
  everTier2Reset, recovered,
  pc

vars == <<specStatus, diskStatus, branchHead, integrationHead, maxIntegration,
          integrationLog, diskCommit, diskLastPassing, lastPassing,
          diskMergeSha, stateMergeSha, journalOp, journalExpected, journalPost,
          journalPre, handoffCount, taskCommits, mergeCommits,
          everTier2Reset, recovered, pc>>

Parents(c) == CASE c = 0 -> {}
                  [] c = 1 -> {0}
                  [] c = 2 -> {0, 1}
                  [] OTHER -> {}

Ancestor(a, b) == (a = b) \/ (a \in Parents(b))

Init ==
  /\ specStatus = "pending"
  /\ diskStatus = "pending"
  /\ branchHead = 0
  /\ integrationHead = 0
  /\ maxIntegration = 0
  /\ integrationLog = {0}
  /\ diskCommit = 0
  /\ diskLastPassing = 0
  /\ lastPassing = 0
  /\ diskMergeSha = 3
  /\ stateMergeSha = 3
  /\ journalOp = "none"
  /\ journalExpected = 3
  /\ journalPost = 3
  /\ journalPre = 3
  /\ handoffCount = 0
  /\ taskCommits = 0
  /\ mergeCommits = 0
  /\ everTier2Reset = FALSE
  /\ recovered = FALSE
  /\ pc = "idle"

StartTask ==
  /\ pc = "idle"
  /\ branchHead' = 1
  /\ diskCommit' = 1
  /\ diskLastPassing' = 1
  /\ lastPassing' = 1
  /\ taskCommits' = 1
  /\ specStatus' = "running"
  /\ diskStatus' = "running"
  /\ pc' = "task_done"
  /\ UNCHANGED <<integrationHead, maxIntegration, integrationLog, diskMergeSha,
                 stateMergeSha, journalOp, journalExpected, journalPost,
                 journalPre, handoffCount, mergeCommits, everTier2Reset,
                 recovered>>

MergeIntent ==
  /\ pc = "task_done"
  /\ journalOp' = "merge-intent"
  /\ journalExpected' = integrationHead
  /\ journalPost' = 3
  /\ journalPre' = branchHead
  /\ pc' = "merge_intent"
  /\ UNCHANGED <<specStatus, diskStatus, branchHead, integrationHead,
                 maxIntegration, integrationLog, diskCommit, diskLastPassing,
                 lastPassing, diskMergeSha, stateMergeSha, handoffCount,
                 taskCommits, mergeCommits, everTier2Reset, recovered>>

\* merge_spec: checkout integration at the recorded head, merge --no-ff.
MergeCommit ==
  /\ pc = "merge_intent"
  /\ integrationHead = 0
  /\ branchHead = 1
  /\ mergeCommits = 0
  /\ integrationHead' = 2
  /\ maxIntegration' = 2
  /\ integrationLog' = integrationLog \cup {2}
  /\ mergeCommits' = 1
  /\ pc' = "merged"
  /\ UNCHANGED <<specStatus, diskStatus, branchHead, diskCommit,
                 diskLastPassing, lastPassing, diskMergeSha, stateMergeSha,
                 journalOp, journalExpected, journalPost, journalPre,
                 handoffCount, taskCommits, everTier2Reset, recovered>>

RecordApplied ==
  /\ pc = "merged"
  /\ journalOp = "merge-intent"
  /\ journalOp' = "merge-applied"
  /\ journalPost' = 2
  /\ pc' = "applied"
  /\ UNCHANGED <<specStatus, diskStatus, branchHead, integrationHead,
                 maxIntegration, integrationLog, diskCommit, diskLastPassing,
                 lastPassing, diskMergeSha, stateMergeSha, journalExpected,
                 journalPre, handoffCount, taskCommits, mergeCommits,
                 everTier2Reset, recovered>>

\* spec.status=done, mergeCommitSha, integrationHead, save_state.
PersistDone ==
  /\ pc = "applied"
  /\ specStatus' = "done"
  /\ diskStatus' = "done"
  /\ stateMergeSha' = 2
  /\ diskMergeSha' = 2
  /\ diskCommit' = 1
  /\ integrationHead' = 2
  /\ maxIntegration' = 2
  /\ pc' = "done_state"
  /\ UNCHANGED <<branchHead, integrationLog, diskLastPassing, lastPassing,
                 journalOp, journalExpected, journalPost, journalPre,
                 handoffCount, taskCommits, mergeCommits, everTier2Reset,
                 recovered>>

AppendHandoff ==
  /\ pc \in {"done_state", "done"}
  /\ handoffCount = 0
  /\ handoffCount' = 1
  /\ pc' = "done"
  /\ UNCHANGED <<specStatus, diskStatus, branchHead, integrationHead,
                 maxIntegration, integrationLog, diskCommit, diskLastPassing,
                 lastPassing, diskMergeSha, stateMergeSha, journalOp,
                 journalExpected, journalPost, journalPre, taskCommits,
                 mergeCommits, everTier2Reset, recovered>>

\* Tier 2 clean-slate reset. The Git ref moves to integration; run-state's
\* lastPassingCommitSha and commitSha are NOT updated by reset_for_tier2.
Tier2Reset ==
  /\ pc = "task_done"
  /\ branchHead' = 0
  /\ everTier2Reset' = TRUE
  /\ pc' = "tier2_reset"
  /\ UNCHANGED <<specStatus, diskStatus, integrationHead, maxIntegration,
                 integrationLog, diskCommit, diskLastPassing, lastPassing,
                 diskMergeSha, stateMergeSha, journalOp, journalExpected,
                 journalPost, journalPre, handoffCount, taskCommits,
                 mergeCommits, recovered>>

\* Process death. Git refs, journal, handoff file, and persisted run-state
\* survive; unsaved in-memory fields revert to disk.
Crash ==
  /\ pc \in {"idle", "task_done", "merge_intent", "merged", "applied",
             "tier2_reset", "done_state", "done"}
  /\ specStatus' = diskStatus
  /\ stateMergeSha' = diskMergeSha
  /\ lastPassing' = diskLastPassing
  /\ pc' = "crashed"
  /\ UNCHANGED <<diskStatus, branchHead, integrationHead, maxIntegration,
                 integrationLog, diskCommit, diskLastPassing, diskMergeSha,
                 journalOp, journalExpected, journalPost, journalPre,
                 handoffCount, taskCommits, mergeCommits, everTier2Reset,
                 recovered>>

\* Resume. Reconcile order in src/dag/state/reconcile.py:
\*   1. applied merges (_reconcile_applied_merges)
\*   2. open intents (_reconcile_open_intents / _finish_merge)
\*   3. task commits
\*   4. ambiguous attempts
\*   5. Git: running spec must retain lastPassing as an ancestor of its branch
\*
\* The cases are mutually exclusive. Case "halt" is the observed outcome when
\* a Tier-2 reset happened before the interruption and no new task commit
\* advanced lastPassing past the reset.
Resume ==
  /\ pc = "crashed"
  /\ (
       \* A: persisted done state; only handoff may be missing.
       \/ /\ diskStatus = "done"
          /\ specStatus' = "done"
          /\ stateMergeSha' = diskMergeSha
          /\ pc' = "done_state"
          /\ recovered' = TRUE
          /\ UNCHANGED <<diskStatus, branchHead, integrationHead,
                         maxIntegration, integrationLog, diskCommit,
                         diskLastPassing, lastPassing, diskMergeSha,
                         journalOp, journalExpected, journalPost, journalPre,
                         handoffCount, taskCommits, mergeCommits,
                         everTier2Reset>>

       \* B: journal has an applied merge; finish it from the recorded postHead.
       \/ /\ diskStatus = "running"
          /\ journalOp = "merge-applied"
          /\ integrationHead = 2
          /\ journalPost = 2
          /\ Ancestor(diskCommit, integrationHead)
          /\ specStatus' = "done"
          /\ diskStatus' = "done"
          /\ stateMergeSha' = 2
          /\ diskMergeSha' = 2
          /\ diskCommit' = 1
          /\ pc' = "done_state"
          /\ recovered' = TRUE
          /\ UNCHANGED <<branchHead, integrationHead, maxIntegration,
                         integrationLog, diskLastPassing, lastPassing,
                         journalOp, journalExpected, journalPost, journalPre,
                         handoffCount, taskCommits, mergeCommits,
                         everTier2Reset>>

       \* C: open merge intent, but the merge commit already exists; the merge
       \* commit's second parent is the spec commit.
       \/ /\ diskStatus = "running"
          /\ journalOp = "merge-intent"
          /\ integrationHead = 2
          /\ journalPost = 3
          /\ Ancestor(diskCommit, integrationHead)
          /\ diskCommit \in Parents(integrationHead)
          /\ specStatus' = "done"
          /\ diskStatus' = "done"
          /\ stateMergeSha' = 2
          /\ diskMergeSha' = 2
          /\ diskCommit' = 1
          /\ journalOp' = "merge-applied"
          /\ journalPost' = 2
          /\ pc' = "done_state"
          /\ recovered' = TRUE
          /\ UNCHANGED <<branchHead, integrationHead, maxIntegration,
                         integrationLog, diskLastPassing, lastPassing,
                         journalExpected, journalPre, handoffCount,
                         taskCommits, mergeCommits, everTier2Reset>>

       \* D: open merge intent that never became a merge commit. The journal is
       \* marked failed and the spec may try again, provided Git is consistent.
       \/ /\ diskStatus = "running"
          /\ journalOp = "merge-intent"
          /\ integrationHead = 0
          /\ Ancestor(diskLastPassing, branchHead)
          /\ specStatus' = "running"
          /\ journalOp' = "merge-failed"
          /\ journalPost' = 3
          /\ pc' = "task_done"
          /\ recovered' = TRUE
          /\ UNCHANGED <<diskStatus, branchHead, integrationHead,
                         maxIntegration, integrationLog, diskCommit,
                         diskLastPassing, lastPassing, diskMergeSha,
                         stateMergeSha, journalExpected, journalPre,
                         handoffCount, taskCommits, mergeCommits,
                         everTier2Reset>>

       \* E: no merge transaction in flight; resume the task-complete spec.
       \/ /\ diskStatus = "running"
          /\ journalOp \in {"none", "merge-failed"}
          /\ Ancestor(diskLastPassing, branchHead)
          /\ specStatus' = "running"
          /\ pc' = "task_done"
          /\ recovered' = TRUE
          /\ UNCHANGED <<diskStatus, branchHead, integrationHead,
                         maxIntegration, integrationLog, diskCommit,
                         diskLastPassing, lastPassing, diskMergeSha,
                         stateMergeSha, journalOp, journalExpected,
                         journalPost, journalPre, handoffCount, taskCommits,
                         mergeCommits, everTier2Reset>>

       \* F: Git refuses the resumed run: the spec branch lost its recorded
       \* last passing commit (this is what happens after a Tier-2 reset).
       \/ /\ diskStatus = "running"
          /\ ~Ancestor(diskLastPassing, branchHead)
          /\ specStatus' = "halted"
          /\ pc' = "halted"
          /\ recovered' = TRUE
          /\ UNCHANGED <<diskStatus, branchHead, integrationHead,
                         maxIntegration, integrationLog, diskCommit,
                         diskLastPassing, lastPassing, diskMergeSha,
                         stateMergeSha, journalOp, journalExpected,
                         journalPost, journalPre, handoffCount, taskCommits,
                         mergeCommits, everTier2Reset>>

       \* G: crash before the spec ever started.
       \/ /\ diskStatus = "pending"
          /\ specStatus' = "pending"
          /\ pc' = "idle"
          /\ recovered' = TRUE
          /\ UNCHANGED <<diskStatus, branchHead, integrationHead,
                         maxIntegration, integrationLog, diskCommit,
                         diskLastPassing, lastPassing, diskMergeSha,
                         stateMergeSha, journalOp, journalExpected,
                         journalPost, journalPre, handoffCount, taskCommits,
                         mergeCommits, everTier2Reset>>
     )

Next ==
  \/ StartTask \/ MergeIntent \/ MergeCommit \/ RecordApplied \/ PersistDone
  \/ AppendHandoff \/ Tier2Reset \/ Crash \/ Resume

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety invariants                                                       *)
(***************************************************************************)

TypeOK ==
  /\ specStatus \in {"pending", "running", "done", "halted"}
  /\ diskStatus \in {"pending", "running", "done"}
  /\ branchHead \in 0..1
  /\ diskCommit \in 0..1
  /\ diskLastPassing \in 0..1
  /\ lastPassing \in 0..1
  /\ integrationHead \in 0..2
  /\ maxIntegration \in 0..2
  /\ integrationLog \subseteq {0, 2}
  /\ diskMergeSha \in 0..3
  /\ stateMergeSha \in 0..3
  /\ journalOp \in {"none", "merge-intent", "merge-applied", "merge-failed"}
  /\ journalExpected \in 0..3
  /\ journalPost \in 0..3
  /\ journalPre \in 0..3
  /\ handoffCount \in 0..1
  /\ taskCommits \in 0..1
  /\ mergeCommits \in 0..1
  /\ pc \in {"idle", "task_done", "merge_intent", "merged", "applied",
             "tier2_reset", "done_state", "done", "crashed", "halted"}

\* Integration only moves forward; a crash or resume never rewinds it.
NoRollback ==
  integrationHead = maxIntegration

MergedCommitNeverLost ==
  maxIntegration = 2 => integrationHead = 2

AppliedMergeVisible ==
  journalOp = "merge-applied" => integrationLog = {0, 2}

\* An applied merge is either in the pre-state-save window or already resolved
\* to done. A resumed applied merge must be done; crash is the only exception.
AppliedMergeResolved ==
  /\ journalOp = "merge-applied"
  /\ pc /= "crashed"
  => (pc = "applied" \/ specStatus = "done")

DoneImpliesIntegration ==
  specStatus = "done" =>
    /\ integrationHead = 2
    /\ stateMergeSha = 2
    /\ diskMergeSha = 2
    /\ branchHead = 1
    /\ mergeCommits = 1
    /\ 2 \in integrationLog

DoneNeverRerun ==
  specStatus = "done" => (taskCommits = 1 /\ mergeCommits = 1)

MergeAtMostOnce ==
  mergeCommits <= 1

TaskCommitAtMostOnce ==
  taskCommits <= 1

HandoffAtMostOnce ==
  handoffCount <= 1

\* A task commit survives a crash unless a deliberate Tier-2 reset discarded it.
RecoveredTaskCommitKept ==
  recovered /\ taskCommits = 1 /\ ~everTier2Reset => branchHead = 1

ResetOnlyAfterTaskCommit ==
  everTier2Reset => taskCommits = 1

\* Without a Tier-2 reset, the persisted last passing commit is always still on
\* the spec branch while the spec is running or done.
LastPassingPreserved ==
  /\ ~everTier2Reset
  /\ taskCommits = 1
  /\ specStatus \in {"running", "done"}
  => Ancestor(diskLastPassing, branchHead)

\* Expected progress property: the controller's own Tier-2 reset followed by an
\* interruption must not make resume halt on the branch it reset itself.
ResumeAfterTier2ResetDoesNotHalt ==
  recovered /\ everTier2Reset => specStatus /= "halted"

====
