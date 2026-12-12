---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-26-read-only-liveness-and-dispatch-admission
title: "Read-only liveness timeouts and admission control instead of fixed deadlines and one-at-a-time dispatch"
status: done
priority: high
task_type: design-and-staged-implementation
created_by: operator-directed-claude-code
created_at: 2026-11-26T01:30:00+00:00
updated_at: 2026-12-10
executor: codex
execution_mode: single-delivery
architecture: single-plus-verifier
architecture_rationale: "One implementing worker with deterministic tests, then independent cross-family review."
single_agent_baseline: "One qualified worker implements and tests against live repository evidence."
execution_host: lab
context_budget: medium
requires_remote_compute: false
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: false
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: medium
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: ""
allowed_paths:
  - src/lazy_usage_runtime.py
  - src/estate_router.py
  - src/estate_write_lane.py
  - core/database.py
  - tests/test_lazy_usage_runtime.py
  - tests/test_estate_execution_runtime.py
  - tests/test_estate_router.py
  - docs/runtime-work-packages/2026-11-26-liveness-and-admission.md
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*token*"
  - "**/*password*"
inputs:
  - AGENTS.md
  - docs/aoteru-model-host-routing-contract.md
result_path: docs/runtime-work-packages/2026-11-26-liveness-and-admission.md
verification_evidence:
  - result: pass
    commit_sha: 14d2e1901b88f90852d5e0492b57373f149097e5
    ref: "automation/review/2026-11-26-liveness-admission-handoff.md + docs/runtime-work-packages/2026-11-26-liveness-and-admission.md (design commit; controller check of 2026-11-26: files within allowed paths, Markdown only, all relative links resolve)"
    verified_by: "controller (claude-sonnet-5-5), deterministic link and scope check on the lab"
  - result: "pass"
    commit_sha: "9eb84548de2816541ef45c6c49506cde984fac81"
    ref: "lab suite at exactly this lab delivery commit (execution fb267795, pushed by the lab as PR #404): 11282 passed, 47 skipped, 5 xfailed, exit 0; after the Opus FIX at 882e5f9d: 11285 passed, exit 0; merged as cd69d44f"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
  - result: "pass"
    commit_sha: "6e5b46e9fd82cff7a47785d3102815535835dbc5"
    ref: "lab suite at exactly this lab delivery commit (execution e4145850, pushed by the lab as PR #412): 11318 passed, 47 skipped, 5 xfailed, exit 0; merged as 37c84c15 and deployed (deploy/dev-20261212a)"
    verified_by: "controller (claude-opus-5-5), 2026-12-12: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: approve
    reviewer_provider: claude-opus-5-5
    ref: "cross-family design review 2026-11-26, APPROVE_WITH_CONDITIONS; conditions recorded in docs/runtime-work-packages/2026-11-26-liveness-and-admission.md and below"
  - ref: "sol-lab-14d2e190-20261210"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "14d2e1901b88f90852d5e0492b57373f149097e5"
    execution_id: "19fc4b65-c6a4-49bb-b0b1-264c5a1863a6"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol review on 2026-12-10 of the lab delivery commit itself (design documents only, two files): stays design-only. Three P1 on the design as written: its dedicated-runner and cgroup text predates review condition 5 (setsid with boot_id/PID/start-time settlement); the ownership path also applies with the switch off, so switch-off checks must cover it; the absolute activation deadline sent to a remote worker needs a defined clock basis (plan steps 2-3, not this increment). One P2 on evidence labelling. The current increment below carries the first two into its done-when."
  - ref: "opus-acceptance-20261207"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "14d2e1901b88f90852d5e0492b57373f149097e5"
    execution_id: "19fc4b65-c6a4-49bb-b0b1-264c5a1863a6"
    verdict: "NOT_YET"
    summary: "Opus acceptance decision of 2026-12-07 on this delivery (reported in PR #372, recorded as the progress check below): NOT YET; its smallest next step was plan steps 2-4 and 6, staged as review condition 5 says."
  - ref: "sol-pr404-9eb84548-20261210"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "9eb84548de2816541ef45c6c49506cde984fac81"
    execution_id: "fb267795-75d4-4adf-a25a-5581ea06b0e8"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #404 head 9eb84548 (this commit), 2026-12-10: 2 P1 (a late-exiting group left the row running; launching committed before pipe/Popen could fail), fixed by the Opus FIX at 882e5f9d; the fix delta drew 2 narrower P1s that Opus ruled non-blocking and carried into the next step."
  - ref: "opus-pr404-20261210"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "9eb84548de2816541ef45c6c49506cde984fac81"
    execution_id: "fb267795-75d4-4adf-a25a-5581ea06b0e8"
    verdict: "NOT_YET"
    summary: "Opus decision 2026-12-10 on PR #404: MERGE after the FIX and a green full suite at 882e5f9d; acceptance NOT YET. The next step is the plan step 4 residuals, then stop."
  - ref: "sol-pr412-6e5b46e9-20261212"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "6e5b46e9fd82cff7a47785d3102815535835dbc5"
    execution_id: "e4145850-e5a8-43dd-b83d-57daa7c5b608"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #412 head 6e5b46e9: 2 P1, 4 P2. Opus adjudication: the procfs P1 is not upheld (session-based scan; hidepid=2 hides only other users; unfiltered single-uid procfs, kernel 6.8.0-149-generic; fail-closed independently); the evidence P1 was resolved by the exact-head green suite."
  - ref: "opus-pr412-20261212"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "6e5b46e9fd82cff7a47785d3102815535835dbc5"
    execution_id: "e4145850-e5a8-43dd-b83d-57daa7c5b608"
    verdict: "APPROVE"
    summary: "Opus decision 2026-12-12 on PR #412: MERGE. PostgreSQL remains explicitly unverified as item (3) allowed. Conditional follow-up: the review-condition-5 cgroup if a descendant leaves the session or the mount/uid model changes."
acceptance_decision:
  outcome: "not_yet"
  execution_id: "fb267795-75d4-4adf-a25a-5581ea06b0e8"
  commit_sha: "9eb84548de2816541ef45c6c49506cde984fac81"
  review_ref: "sol-pr404-9eb84548-20261210"
  judge_ref: "opus-pr404-20261210"
  next_step: "Plan step 4 residuals, then stop:\n(1) Write a fault test that drives `_call_owned_advisory` past its deadline with a hanging fake worker. The row is released, no numeric-id signal is sent, and the row settles on group exit.\n(2) Codex's MCP server leaves the provider's process group (see the timeout comment in estate_router.py). Show that settlement covers same-session descendants, or add the cgroup that review condition 5 reserves for this.\n(3) Exercise the PostgreSQL migration, or mark it unverified.\n(4) Let `settle_advisory_dispatch` settle a `launching` row whose dispatch started. This is safe: the `recorded` write requires `running` plus the exact `launching` record, and the gate opens only after it, so no backend ran or can run. Add a fault test that fails both the `recorded` and `not_launched` writes, and correct the liveness doc sentence.\n(5) In the `not_launched` branch, persist `succeeded` only when `dispatch.acknowledged`, with a test.\n(6) Add a late-exit test with a positive grace where the group empties on a later probe.\n(7) Settle an advisory that exited without a terminal result (observed live 2026-12-11: execution 933b32b6, a GLM advisory on a large approval-gated card, left run 2ef50d40 fenced with `usage_accounting_pending`, and an interrupted advisory never reports usage): after the deadline, mark the row released with no further charge (the dispatch charge already stands), and clear a stale serial `usage_accounting_pending` so a run is never fenced forever. Add a fault test for the no-result advisory and the fence clearing.\nAppend the results and run the full lab suite."
  next_step_paths:
    - "src/lazy_usage_runtime.py"
    - "src/estate_router.py"
    - "src/estate_write_lane.py"
    - "core/database.py"
    - "tests/test_lazy_usage_runtime.py"
    - "tests/test_estate_execution_runtime.py"
    - "tests/test_estate_router.py"
    - "docs/runtime-work-packages/2026-11-26-liveness-and-admission.md"
acceptance_evidence:
  - accepted_by: "Opus (claude-opus-5-5), 2026-12-12, under AGENTS.md Decision authority"
    ref: "Plan step 4 and its residuals (items 1-7) are delivered and verified: PR #404 (9eb84548, 11282; fixed head 882e5f9d, 11285) and PR #412 (6e5b46e9, 11318), both deployed. PostgreSQL remains explicitly unverified, as item (3) allowed. Writer model: Codex (GPT-6 family). Conditional follow-up, not a gate: the review-condition-5 cgroup if a descendant ever leaves the session or the procfs mount or uid model changes."
---

## Current increment (2026-12-10): explicit advisory ownership with its fault tests (plan step 4)

Source: the 2026-12-07 Opus NOT YET (PR #372) and a Sol (gpt-6.2-sol) consultation of 2026-12-10, applied by the controller. This increment supersedes the plan, the "Done when" list and the closing line "Start at plan step 2" below for this dispatch; they are kept as history. Public provenance for the design is PR #323; the delivery commit named in `acceptance_decision` is a lab commit, not a public one.

**Why this step first.** The parallel-dispatch card (`2026-11-21-lazyusage-parallel-window-aware-dispatch`) keeps concurrency above one off until this card's advisory-ownership fault tests pass. The design applies ownership to newly admitted activation advisory rows at the legacy timeout too, so this step does not need the liveness switch, the bounds function or the inactivity timer (plan steps 2-3).

**Goal.** A read-only (advisory) activation row is settled only after its backend process group is proven gone, and a restarted control plane can settle or clean up an orphaned row from recorded evidence instead of the shared control-plane PID.

**Steps.**
1. Row: add one nullable, additive ownership field to `estate_executions` (both the sqlite and the postgres migration helpers). It holds the host label, a stable machine identity, boot id, backend PID, process start ticks and process group id. A row is created with an explicit ownership-pending marker in the same transaction, so a NULL field means a legacy row and a pending marker means the launch crash window. Leave `worker_handle_json` NULL (a non-NULL handle routes the row to stage-6 worker observation) and leave `worker_attestation_json` as it is.
2. Launch: the advisory launch in `src/estate_router.py` already runs in its own session. Make the backend identity durable before the backend does provider work, and test a crash between launch and recording: the pending row stays unresolved and is never settled as gone, while NULL legacy rows keep the old reconciliation (the test asserts both outcomes).
3. Settlement: after the dispatch returns or raises, settle the row by conditional update (only if it is still `running`) once the process group is proven empty, even while the shared control-plane PID is alive. If that cannot be proven, leave the row unresolved with an explicit reason. Never signal a bare PID.
4. Reconciliation (`src/estate_write_lane.py`; the legacy-row reconciler is extended to read the new ownership record, and rows with a NULL field keep today's behaviour): after a control-plane restart, verify the recorded identity (host, boot id, PID and start ticks) and that the former controller no longer owns the call; then signal only through a binding to the verified group that survives group-id reuse (for example a handle that targets the verified group, not only its leader); if no such binding exists, never signal by numeric id and leave the row unresolved unless the group's exit is proven, in which case settle without signalling. Wait until the group is empty and only then record an interrupted run with unknown usage. If the group has already exited (same boot, before terminal persistence), record the interruption without signalling. A changed boot id settles without signalling, but only when the reconciler proves it is on the same machine (the host label and the machine identity both match the record); a reconciler on another machine, or one that cannot prove it, never settles or signals. Ambiguous identity never signals. A pending marker stays unresolved. A row with a NULL field behaves exactly as it does today.
5. Scope: Linux lab only. On any other host no ownership record is created and behaviour is unchanged; that is the only host gate, and the reconciliation safeguards above apply wherever an ownership record is read. No dedicated runner, cgroup or new principal binding (review condition 5); add a cgroup only if a test shows descendants escaping the process group.
6. Result document: append a stage-1 section with the findings, the fault-test output and the actual model from Codex's `model:` line. Keep the approved design text as it is.

**Done when.**
- Fault tests pass: once ownership is recorded, a killed backend leaves no `running` row after its process group is proven empty, including after an exception before terminal persistence and while the shared control-plane PID is alive; the settlement is a conditional update. A backend killed before ownership is recorded leaves its pending row unresolved, and no provider call started before ownership was durable.
- Replay of the same execution id is refused after an interruption, with no second provider launch.
- A control-plane restart in the middle of a run (not only a killed backend) is reconciled from the recorded identity: same boot, verified group cleaned and recorded as interrupted with unknown usage once it is empty; a group that already exited is recorded without a signal; a reused group id never permits a signal, and a surviving group without a verified group-scoped signal binding receives no signal; in both cases the row settles only on proof of the original group's exit and otherwise stays unresolved; changed boot id on the same machine settled without a signal; a reconciler on another host, or ambiguous identity, leaves the row unresolved and never signals.
- Switch-off regression: rows created before the new field, and synchronous advisory results on success and failure, keep their current behaviour and result shape; the legacy 180 s timeout is unchanged. The fault tests above run against a newly admitted advisory row at that legacy timeout. This is the review's second finding.
- Focused tests pass, then one full lab suite run is green. The result document records the actual model.

**Stops.** The long-read, silent-hang and bounds-agreement fault tests (plan step 3 and the Verification section below) are deferred to plan steps 2-3 for this dispatch. No liveness switch, bounds derivation, inactivity timer, HTTP submit or polling, idempotency key or activation-deadline propagation (plan steps 2-3; the Sol finding about the deadline's clock basis belongs there). No concurrency or admission change. No approval or delegation code. Never kill a process whose identity is not proven. Keep hostnames, boot ids, PIDs, usernames and absolute paths out of the repository text; the tests use synthetic values.

## Plan (written 2026-11-26 by the controller; step 0 is to verify it against HEAD)
**Goal in one line.** Replace the fixed read-only deadline with an inactivity timeout plus a ceiling that every layer agrees on, and settle advisory rows safely; admission control stays with the parallel-dispatch card.
**Already done / do not redo:** Write leases, host admission, provider pacing (src/provider_usage.py), `max_paid_calls`, failure backoff and stall detection already exist and stay. A raise to 900 s was reverted after review because it conflicted with the HTTP watchdog, the CLI default and transport headroom, and could leave advisory rows `running`. Do not repeat it. Admission control belongs to the ready card `2026-11-21-lazyusage-parallel-window-aware-dispatch`.
**Steps:**
0. Grep src/, routes/ and companion/ for the 180/210/240 s values, transport headroom, activation deadline, advisory-row persistence, replay fence and stall detection. Read the reverted change and check the 2026-11-21 card. Correct this plan.
1. Design (in the result doc): the inactivity window N, the absolute ceiling and each layer's bound. The layers are the HTTP watchdog (or a durable execution id the client polls), the CLI default, worker headroom including setup and cleanup, and the activation deadline recomputed after setup. Keep client bound > worker bound > setup + ceiling + cleanup. Get a cross-family design review before writing code.
2. One function derives all bounds from N and the ceiling, behind a switch that defaults off. Tests: the invariant holds across configurations; with the switch off, current values are unchanged.
3. Inactivity timer: backend output resets it, and the ceiling still applies. Fault tests (fake clock): a long read with continuous output completes past 180 s; a silent hang is killed after N.
4. Advisory rows: make ownership explicit. Settle a row only once the backend PID is proven gone, including after exceptions before terminal persistence, and keep the replay fence. Fault tests: a killed worker leaves no `running` row; replay is still refused.
5. Admission control (leases, per-host memory/GPU admission, provider pacing, failure backoff): write a design note under automation/review/ for the 2026-11-21 card; no implementation here.
6. Write docs/runtime-work-packages/2026-11-26-liveness-and-admission.md (findings, design, fault-test output, actual model). Run full pytest and stop with the switch off.
**Done when (original plan; this dispatch uses the current increment's done-when above):**
- The card's four fault tests and the switch-off regression test pass.
- No admission-control code duplicates the 2026-11-21 card.
- Full suite green.
**Risks and stops:**
- If the HTTP layer cannot be bounded consistently, use the durable-id poll and stop for review; never ship bounds that disagree.
- Remove none of the safety limits that are not deadlines; touch no approval or delegation code.
- If the 2026-11-21 card is already in progress, coordinate with it rather than fork it.
**Ordering note:** Needs nothing first. The 2026-11-21 card should follow it, because parallel dispatch multiplies the advisory-row risk. Unblocks long read-only runs.


## Design review conditions (binding; plan step 1 is done and approved with these)

1. Lost-acknowledgement recovery needs a CLIENT-generated idempotency key (UUIDv4) sent with the submit, stored unique on the execution row with a payload hash: same key and hash returns the existing row, same key with a different hash is 409, and a resubmission never charges `max_paid_calls` twice. Test it.
2. Polling is used only when the submit response explicitly says polling is supported; otherwise use the legacy bounds and never resubmit automatically (an older server or a rollback would otherwise spend twice). Roll back in this order: switch off, let in-flight ids reach a terminal state, then revert code. Schema changes are additive; test that the old reconciler leaves new-format rows alone.
3. N = 180 s is unproven for Codex: before opting Codex in, measure the longest silent gap between output events in real lab Codex runs, using the exact invocation through a pipe (not a pty), and set N above it with margin. Start with Codex only; GLM and Claude are refused before admission until a reviewed streaming adapter exists.
4. Cite the activation stall-detection threshold and add it to the ordering invariant: either it exceeds T, or it reads activity from the row. Do not repeat the conflict that got 365a6c76 reverted.
5. Stage it smaller for one lab host. Drop for stage 1: the dedicated runner, the cgroup, new principal binding. Instead run the provider in its own session (setsid); record host, boot_id, PID and /proc start time on the row; settle by conditional update in `finally` once the process group is empty; a restarted control plane's reconciler kills the orphaned group and records an interrupted run with unknown usage. A changed boot_id counts as proof the process is gone (otherwise unresolved rows hold occupancy forever and can deadlock the parallel-dispatch card). Existing route auth plus unguessable ids suffices. Add a cgroup only if a test shows descendants escaping the process group. Liveness mode is Linux lab only; the Windows home worker is refused before admission.
6. State what drives the run after submit returns (the control-plane thread holding the transport) and add a fault test that restarts the control plane mid-run, not only one that kills the runner.
7. Anchor the transport bound: the transport timeout is the remaining W measured from durable admission, plus 15 s. Keep the submit request short (30 s or less); H need not appear in the CLI formula.
8. Make the status claims evidence-backed: commit the bound-arithmetic script and its values or drop the claim; cite the file and function of the claim-or-abort and quiescence primitives or mark them unverified; record the author's actual model from Codex's `model:` line; reconcile the card showing `ready` while a lease and execution exist for it.

Start at plan step 2, staged smaller as condition 5 says, behind the default-off switch. (Historical: the current increment above takes plan step 4 first.)
---

# Liveness timeouts and admission control

## Why

The owner (2026-11-26): deadlines and time limits are not consequential and agents are ordered only by priority. A live run was cut off at the fixed 180 s read-only deadline while Codex was still reading a repository. A first attempt (raise it to 900 s) was reverted after independent review found it conflicts with the HTTP watchdog (210 s, plus the CLI's 240 s default), with worker transport headroom (catalogue lookups can use most of the headroom before inference starts, so transport can kill the worker during timeout cleanup), and with advisory-row reconciliation (an exception before terminal persistence leaves a row `running` while the backend PID lives).

## Outcome (design first, then implementation behind a switch)

1. Replace the fixed read-only deadline with an **inactivity timeout** (no output for N minutes) plus a generous absolute ceiling, applied end to end: the HTTP watchdog (or a durable execution id so a client can poll), the CLI default, the worker headroom including setup and cleanup, and the activation deadline carried to launch and recomputed after setup.
2. Make advisory ownership and completion explicit so a row is settled after proven quiescence and the replay fence is preserved.
3. **Admission control instead of "one in flight per run"**: parallel dispatch bounded only by safety, namely write leases (no two writers on overlapping paths), per-host memory and GPU admission, provider usage-window pacing and failure backoff. The existing ready card `2026-11-21-lazyusage-parallel-window-aware-dispatch` is the vehicle; reuse it, do not duplicate it.
4. Keep the safety limits that are not deadlines: write leases, host admission, provider pacing, `max_paid_calls`, failure backoff, stall detection.

## Verification

Fault tests: a long read that keeps producing output completes; a silent hang is killed and its row settled; the HTTP client and worker bounds agree; a killed worker leaves no `running` advisory row.

## Rules that apply to this card (owner standing rules, 2026-11-06 and 2026-11-26)

- Internal Odysseus work only, through the normal branch, test, independent-review and PR lane. Sol review first (labelled GLM only if Sol is unavailable). Merge decisions follow the owner's merge rule.
- No new accounts, credentials, API keys, paid services, third-party dependencies or external writes. If a stage needs one, stop and leave a precise owner debt (`protected_handoff`); never work around it.
- Priority order is the only ordering. Do not add deadlines, time-boxes or concurrency caps of your own.
- Never touch owner approval, delegation or card-approval code paths except where this card names them, and never widen what a model may approve.
- Record the actual model used in every verification record.

## Progress check (2026-12-07, historical: Opus acceptance decision NOT YET)

- Delivered so far: PR #323 merge 5498873c76c9932664c7ce18a5b006cfe3880c0e: design and handoff (plan step 1, step 5 note); Opus APPROVE_WITH_CONDITIONS.
- Unmet done-when criteria: the four fault tests and the switch-off regression test pass; full suite green. No implementation exists yet.
- Smallest next step as decided then (superseded for dispatch: the current increment above sequences step 4 first and is what the next dispatch does): plan steps 2-4 and 6, staged as review condition 5 says (Codex only, Linux lab only, setsid with boot_id/PID/start-time settlement, switch off by default), with the four fault tests, the switch-off regression test, the control-plane restart test (condition 6) and a full lab suite.

## Progress check (2026-12-10, historical): the #401 decision, spent by execution fb267795

- The 2026-12-07 Opus NOT YET was recorded as `acceptance_decision` (finding N; legacy ledger binding, finding S: the ledger entry has no delivery sha, so the unique owner_acceptance debt's commit is the bound commit). Sol reviewed the lab delivery commit itself on 2026-12-10 and asked for changes to the design text, carried into the increment's done-when. The controller (not the Opus decision) sequences plan step 4 first, because the parallel-dispatch card's steps 4-5 wait on its fault tests. The 2026-12-07 decision concerned this card's only owner_acceptance debt, execution 19fc4b65 at the delivery commit named above. The next dispatch implements only the recorded next step, inside `next_step_paths`; plan steps 2, 3 and the remaining part of step 6 follow after it is accepted.

## Progress check (2026-12-10, after #404)

- Plan step 4 (durable advisory ownership with fault tests) merged as #404 (cd69d44f). The `acceptance_decision` above supersedes the #401 decision (spent by execution fb267795) and carries the step 4 residuals.

## Progress check (2026-12-12, after #412)

- All seven residuals delivered, verified and accepted (#412, deployed deploy/dev-20261212a). The spent acceptance_decision is superseded by acceptance_evidence; the card is accepted and moves to done/.
