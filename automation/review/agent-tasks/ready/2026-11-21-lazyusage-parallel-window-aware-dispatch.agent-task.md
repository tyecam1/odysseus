---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-21-lazyusage-parallel-window-aware-dispatch
title: "Enable bounded parallel lazyUsage execution with verified usage-window pacing and qualified local work"
status: ready
priority: high
task_type: runtime-orchestration-reliability
created_by: operator-directed-chatgpt
created_at: 2026-11-21
updated_at: 2026-11-21
executor: codex
execution_mode: staged-implementation-opt-in-canary
execution_host: lab
requires_remote_compute: true
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: false
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: high
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: dev
related_tasks:
  - 2026-11-09-lazyusage-bounded-persistent-continuation
  - 2026-11-21-cross-repository-development-observer
  - 2026-09-08-subscription-usage-attribution-for-continuous-system-improvement
inputs:
  - AGENTS.md
  - START-AGENTIC.md
  - src/lazy_usage_runtime.py
  - src/lazy_usage_coordinator.py
  - src/estate_router.py
  - src/estate_write_lane.py
  - src/park_lease_ops.py
  - core/database.py
  - config/routing.yaml
  - config/models.yaml
  - config/estate.yaml
  - .claude/skills/lazyUsage/SKILL.md
  - docs/runtime-work-packages/2026-11-19-lazyusage-reliability-acceptance.md
  - docs/aoteru-local-model-benchmark-routing-evidence.md
  - docs/subscription-model-currency-policy.md
allowed_paths:
  - src/**
  - core/**
  - scripts/**
  - tests/**
  - config/**
  - routes/**
  - docs/runtime-work-packages/**
  - .claude/skills/lazyUsage/**
  - automation/review/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*password*"
result_path: docs/runtime-work-packages/2026-11-21-lazyusage-parallel-window-aware-acceptance.md
verification_evidence:
  - result: pass
    commit_sha: ddb8226ca83fdeab64388faaa0dc9c20e1439105
    ref: "docs/runtime-work-packages/2026-11-21-lazyusage-parallel-window-aware-acceptance.md (baseline/disposition document commit; controller check of 2026-11-26: file within allowed paths, Markdown only, all relative links resolve)"
    verified_by: "controller (claude-sonnet-5-5), deterministic link and scope check on the lab"
  - result: "pass"
    commit_sha: "4e8c984b2f2745f9538c1f3577c3afaf1dff372e"
    ref: "lab suite at exactly this lab delivery commit (execution f6736fce, run 3dcea7aa; published tree-identical as PR #395 head e30804c0, merged 75ed333e): 11252 passed, 47 skipped, 5 xfailed, exit 0"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
  - result: "pass"
    commit_sha: "1035f01bb21e49591133ffb1faffe673f7a1c2d3"
    ref: "lab suite at exactly this lab delivery commit (execution 61474485): 11258 passed, 47 skipped, 5 xfailed, exit 0; cherry-picked unchanged onto dev as 3d840319 (11258; published as #399 head 43be1430), Opus FIX at lab b5e35d69 (published tree-identically as #399 head 0037024b, which Sol approved as the fix delta) (11259), merged as #399 (42170fc6)"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
  - result: "pass"
    commit_sha: "dbaf6fcf70fbd57f63121f77c6218c8602cf8917"
    ref: "lab suite at exactly this lab delivery commit (execution bbd52537, pushed by the lab as PR #407): 11303 passed, 47 skipped, 5 xfailed, exit 0; merged as 44125426"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: approve
    reviewer_provider: claude-opus-5-5
    ref: "cross-family review 2026-11-26, APPROVE_WITH_CONDITIONS; conditions recorded in docs/runtime-work-packages/2026-11-21-lazyusage-parallel-window-aware-acceptance.md and below"
  - ref: "sol-lab-ddb8226c-20261210"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "ddb8226ca83fdeab64388faaa0dc9c20e1439105"
    execution_id: "7609c0a7-cacd-4e63-b480-a56a220bc095"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol review on 2026-12-10 of the lab delivery commit itself (steps 0-1 document): within steps 0-1 and leaves steps 2-6 unclaimed; P1: steps 2, 3 and 6 can proceed at concurrency one, the document over-blocks them; two P2s on idle-total arithmetic and the two-write canary prerequisite."
  - ref: "opus-acceptance-20261207"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "ddb8226ca83fdeab64388faaa0dc9c20e1439105"
    execution_id: "7609c0a7-cacd-4e63-b480-a56a220bc095"
    verdict: "NOT_YET"
    summary: "Opus acceptance decision of 2026-12-07 on this delivery (merged via PR #324 after controller amendments): NOT YET; smallest next step is plan steps 2, 3 and 6 with the cap off, steps 4-5 waiting on the liveness card's advisory-ownership fault tests (see the 2026-12-07 progress check)."
  - ref: "sol-pr395-e30804c0"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "4e8c984b2f2745f9538c1f3577c3afaf1dff372e"
    execution_id: "f6736fce-f64f-42d7-9b77-db5000b15071"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #395 head e30804c0 (tree-identical to this commit), 2026-12-10: 3 P1 that apply after an operator opts in (_inherit_wip undercount; advance-only admission; deployment not_required trusted), 3 P2."
  - ref: "opus-pr395-20261210"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "4e8c984b2f2745f9538c1f3577c3afaf1dff372e"
    execution_id: "f6736fce-f64f-42d7-9b77-db5000b15071"
    verdict: "NOT_YET"
    summary: "Opus decision 2026-12-10 on PR #395: MERGE as a dormant feature (cap off by default); acceptance NOT YET. The next step fixes the opt-in issues before the cap may be enabled."
  - ref: "sol-pr399-20261210"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "1035f01bb21e49591133ffb1faffe673f7a1c2d3"
    execution_id: "61474485-0ea9-488e-84a8-68179ddfe60c"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #399 head 43be1430 (the cherry-pick of this commit onto dev; the code is identical, the trees differ only by #398's card edit), 2026-12-10: 2 P1, fixed by the Opus FIX; Sol APPROVE on the fix delta at 0037024b."
  - ref: "opus-pr399-20261210"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "1035f01bb21e49591133ffb1faffe673f7a1c2d3"
    execution_id: "61474485-0ea9-488e-84a8-68179ddfe60c"
    verdict: "NOT_YET"
    summary: "Opus decision 2026-12-10 on PR #399: FIX (last round), then merged with no further Opus round; the WIP step is accepted, card acceptance NOT YET; the next step is plan steps 4-5 and the two-slot canary after the liveness fault tests (merged in #404)."
  - verdict: "changes_required"
    reviewer_provider: "glm-5.3"
    commit_sha: "dbaf6fcf70fbd57f63121f77c6218c8602cf8917"
    ref: "GLM-5.3 read-only review on PR #407 head dbaf6fcf, 2026-12-10, substituting for the Sol step (Codex weekly pool 100% until 2026-12-14 12:37); same-family, not a Sol verdict: P1 non-atomic child settlement, P2 the advisory fence."
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "dbaf6fcf70fbd57f63121f77c6218c8602cf8917"
    ref: "Opus decision 2026-12-10 on PR #407: MERGE. GLM's P1 is not reproduced (every charge path runs under the run-row lock, admission is atomic under one lock); P2 is a false positive. No Sol re-run owed (owner fallback rule; no contract names Sol). Residuals: a possible lost tool_calls increment in finalize and recover; one test assertion."
acceptance_decision:
  outcome: "not_yet"
  execution_id: "61474485-0ea9-488e-84a8-68179ddfe60c"
  commit_sha: "1035f01bb21e49591133ffb1faffe673f7a1c2d3"
  review_ref: "sol-pr399-20261210"
  judge_ref: "opus-pr399-20261210"
  next_step: "Plan steps 4-5 and the two-slot canary, only after the liveness card's advisory-ownership fault tests pass. In the same dispatch, let acceptance evidence citing the exact execution_id (and commit_sha for a write) release an inherited WIP row with no recovered revision. Concurrency stays one until then. Condition from the Opus decision on #401 (2026-12-10): concurrency above one must not admit advisories on a host without ownership records (refuse such hosts there, or keep them at one)."
  next_step_paths:
    - "src/lazy_usage_runtime.py"
    - "routes/lazy_usage_routes.py"
    - "core/database.py"
    - "tests/test_lazy_usage_runtime.py"
    - "docs/runtime-work-packages/2026-11-21-lazyusage-parallel-window-aware-acceptance.md"
---

## Plan (written 2026-11-26 by the controller; step 0 is to verify it against HEAD)
**Goal in one line.** Add an opt-in change to the existing lazyUsage activation: two child executions in flight, under a separate operator work-in-progress (WIP) cap of two cards.
**Already done / do not redo:** provider-stated usage windows already gate dispatch (src/provider_usage.py, src/estate_router.py). Also in place: the advisor checkpoint, gate lifting through the owner ledger (src/owner_ledger.py), fail-closed handling of unknown usage, the `ungrounded_local_executor` rejection and repository write leases (src/estate_write_lane.py, src/park_lease_ops.py).
**Steps:**
0. Grep HEAD for `advance`, `_choose`, `_assess`, `in_flight_execution_id`, `EstateExecution` (core/database.py) and the lease and window-gate functions. Correct this plan and the already-done list.
1. Take a read-only baseline from the backend DB: serial dispatch, idle time by cause, and which usage pools are provider-stated or unknown. Proof: cited queries.
2. WIP reservation (core/database.py): a transactional reservation keyed on authenticated operator + canonical `repo_id/task_id`. `max_active_work_items_per_operator` is off by default and set to 2 for this operator. A card keeps its slot until its shipping gates pass. Tests: two workers on one card take one slot; a third card is refused even with an idle slot and expiring quota; restarts and parallel clients cannot oversubscribe; other operators are unaffected.
3. Add a durable parked-unfinished state (blocker, evidence, recheck trigger). Parking a third card needs a logged operator exception. Tests: only a proven protected wait parks; parked cards re-admit before new cards and within the cap.
4. Add `max_concurrent_executions` (default 1) in src/lazy_usage_runtime.py: per-child rows linked to the activation, and a unique `repo_id + task_id + revision` reservation persisted before any paid boundary. Tests: no double dispatch; a crash or restart with two children replays no paid call.
5. `advance()` fills free slots and reconciles each child. The coordinator plan stays advisory; stop/pause fences every child; admission against `max_paid_calls`, `max_tokens` and deadlines is atomic; one write lease per repository. Tests: the card's regression and accounting lists, including the 2026-11-21 guard-removal review gate.
6. The status surface (`am lazy status`; locate with grep) shows `active_items / cap`, parked count, stage and denial reason. Route test.
7. Write docs/runtime-work-packages/2026-11-21-lazyusage-parallel-window-aware-acceptance.md (baseline, design, model used, test evidence, canary plan with read-only tasks first and rollback by setting concurrency to 1). Run the full suite and stop.
**Done when:**
- With the flag off, the existing suite passes unchanged.
- All WIP and concurrency tests pass.
- Status reports the WIP count and denial reasons.
- The diff adds no scheduler, daemon, queue or activation type.
**Risks and stops:**
- If any change weakens the crash or stop fences, stop and report.
- If HEAD has no authenticated operator identity, record the gap; do not invent one.
- Do not touch approval/delegation code, owner-ledger semantics or local-routing guards. Canary and deploy are separate governed steps.
**Ordering note:** Follows the deployed 2026-11-19 reliability work. Unblocks the canary, adaptive pacing, grounded local work and the parking contract the owner-communication card relies on.


## Review conditions and the next dispatch (binding; the baseline stage is done)

1. The disposition is corrected: only enabling concurrency above 1 (plan steps 4-5) and the canary are blocked at the execution boundary, because each advisory child holds only the controller PID and has no worker handle (the liveness design, merged and reviewed, specifies the fix). The WIP reservation, the durable parked state and the status surface (plan steps 2, 3 and 6) do not touch advisory launch or stop and are useful with one execution at a time, so they are NOT blocked.
2. The shared Codex launch reservation rules out the two-write phase of the canary while Codex is the only qualified write lane. Rewrite the canary's write phase so it requires either a second qualified write lane or a separately reviewed per-child Codex reservation.
3. Evidence nits to fix when the document is next touched: state the timestamp precision used (displayed gaps subtract to 27.507 and 41.277, sum 115.878, not 115.879); explain why four paid dispatches were charged for three children; record the author's actual model (step 7 and the latest-model rule); file the launch-after-stop window seen in the document's own fixture test as a defect against the liveness work.
4. NEXT DISPATCH of this card: implement plan steps 2, 3 and 6 with the cap OFF by default. A transactional reservation keyed on `LazyUsageRun.created_by` plus canonical `repo_id/task_id`, taken at the existing card-admission boundary before the lease transaction; refuse opt-in when the principal is the `api-token` placeholder; release a slot only when `evidence_stages()` is complete at the exact revision; add the plan's tests and a status field. Leave steps 4-5 until advisory ownership has runtime and fault-test evidence.
---

# Parallel and window-aware /lazyUsage

## Problem and outcome

Current `lazy_usage_runtime.advance()` allows only one `in_flight_execution_id` per activation, and `_choose()` selects one card. The Sonnet/GLM coordinator's up-to-12-candidate plan is advisory and cannot create parallelism. Owner requests useful **concurrent** agents across the Odysseus, Misumi and PhD frontiers, making effective use of legitimately available five-hour subscription allowances before their verified resets and of qualified local models where adequate. The objective is **verified accepted deliveries per constrained resource**, not spend for its own sake. The operator also requires a separate **work-in-progress (WIP) limit on distinct unfinished agent-task cards**: more parallel workers must not cause more half-finished projects. A five-hour pool can be limited by a shared weekly pool; available quota, reset time, model qualifications and task adequacy must never be invented.

Extend the **existing** Odysseus bounded backend activation, router, lease authority and lifecycle. Do not create a second scheduler, daemon, task queue, model-routing policy or activation type. A larger coordinator model alone is not a solution: reserve Opus for evidenced consequential ambiguity, not routine job ordering.

## Stage 0: inspect real bottlenecks and evidence first

1. Reconcile live `dev` HEAD, deployed service version, active run/leases, worker processes, backend DB, current three-repo frontier, eligible hosts and model/provider qualification. Confirm serial dispatch and determine idle time due to admission, approval, quota, verification, or missing eligible work. Do not confuse Git-backed queue counts with live accepted tasks.
2. Inventory **authorised, non-secret, provider-stated** usage observations per account/pool, including five-hour and weekly limits, percent/remaining units when exposed, reset timestamp/time zone, observation time, source/confidence, and sharing across models/CLIs. `am usage` currently exposes trusted Codex rollout windows; laptop /lazyUsage collects provider-native evidence that the backend currently does not receive. Reuse the existing usage-attribution work item, do not introduce scraping, credential access or assumed quota. Unknown stays unknown; no guaranteed reset-aware optimisation for unknown sources.
3. Establish a concise baseline for dispatch throughput, concurrent occupied slots, execution/verification outcomes, time idle despite eligible qualified work, stale allowance when verifiably measurable, provider refusals and lease conflicts. Preserve per-provider accounting; never sum percentages or unrelated token units.

## Stage 1: smallest safe parallel implementation

1. Keep one explicitly operator-authorised bounded activation. Permit a configurable **maximum two child executions in flight for the first canary** (default one / disabled by default); later increase only on measured evidence. Use existing `EstateExecution` identity and durable activation linkage, or the smallest equivalent extension. Atomically reserve each distinct `repo_id + task_id + revision` before dispatch, with unique execution identity and per-child state, deadlines, cost reservation, lease, outcome and review debt. Persist before crossing paid/provider/worker boundaries. Never dispatch the same unchanged card concurrently.
2. Make `advance()` select/fill idle execution slots and independently observe/reconcile every in-flight child. Its row/claim locks, crash fences, preflight, owner card transitions, stop/pause, budget exhaustion, worker admission, leases and restart reconciliation must work with multiple children. Stop fencing applies to **all** admitted executions; never falsely mark an active writer quiescent or replay a paid call after crash/timeout. Do not discard a successful sibling because another child failed.
3. Honor existing repository write lease authority: **at most one write lease per repository** until stronger isolation is independently proven; allow simultaneous distinct-repository writes, and independent read-only work only when capability/lease checks permit. Serialize tasks with dependency or shared mutable-file conflicts, provider lane limits, exclusive GPU/local-model VRAM demand, or inability to verify work independently. Use host capacity/qualified executor checks and fair selection without starvation.
4. Keep the coordinator a bounded **advisory ranked batch**; deterministic gates assign independent tasks to available slots. Do not paste model-generated decompositions into worker objectives. Do not replace the queue, local execution authority or initialising prompt contract. When no candidate fits a slot, report the exact bottleneck rather than overdispatch.

## Operator-level work-in-progress cap (mandatory for parallel canary)

**Parallel workers are not parallel projects.** Implement two separately configured limits under the existing activation/owner authority:

- `max_concurrent_executions`: worker slots, initially **2** in the opt-in canary, default 1 until qualified.
- `max_active_work_items_per_operator`: distinct owner-task cards being advanced across **all three registered repositories and all activations/clients**, initially **2 for this operator**. This must be independent of execution slots and scoped to the authenticated operator/principal, not to a single activation, model, host, repository or session. Do not apply one person's preference to other operators without their opt-in. Use existing owner/run/task identities; avoid introducing a second work-item queue or hand-edited status registry.

Treat a work item as occupying a WIP slot from the **first admitted substantive execution** through deterministic verification, independent review, author corrections, finalisation, acceptance, merge and deployment **where required by its contract**. A writer finishing, a branch commit, a green test suite, a PR opened or a reviewer pending does **not** free the slot. Count all agents, substeps and verification calls contributing to the same card as **one work item**, even if two workers operate simultaneously on distinct scoped substeps. Never mistake an advisory planning call or passive observer for an additional WIP item.

**Admission and convergence:**

1. Before starting a **new distinct** card, first reserve a slot transactionally by authenticated operator + canonical `repo_id/task_id` (bucket moves and card revisions preserve identity). Reconcile existing in-progress work, execution records and pending acceptance/review debt before new admissions; do not reset the count on service restart, run completion, renewed activation or a new client. Another concurrent admission cannot race past the cap.
2. **Finish before starting:** when at the WIP limit, only admit execution, tests, review, corrections, reconciliation or completion work on those same active cards. Select tasks nearer verified completion where feasible; allow multiple qualified agents to collaborate on the **same** active item under independent scopes and existing write-lease/reviewer rules. Never open a third card merely because a worker slot is free or a provider's five-hour reset is approaching.
3. A card can leave **active WIP** only on (a) evidenced owner-authorised terminal outcome meeting its delivery contract, or (b) a documented **genuine external/protected wait** that cannot presently be advanced. In case (b), record a durable **parked unfinished** state with precise blocker, evidence, owner, recheck trigger and expected next step; preserve the fact that it is *unfinished*. Do not relabel waiting for routine tests, reviewer availability, quota reset, worker handoff or ordinary finalisation as externally blocked simply to free a slot. Re-admit parked cards ahead of unrelated new work when their blocker clears, subject to the cap.
4. Keep a visible count of **active WIP, parked started-but-unfinished items, verification/acceptance debt, and accepted-but-undelivered work**. Do not let unlimited parked items accumulate invisibly. Warn and require explicit operator exception before growing **parked started-but-unfinished items beyond 2**; log each exception and maintain finish-first priority. Avoid automatically claiming more work to consume expiring quotas.
5. Preserve the existing queue and status authority: a Git-backed `ready` card may already have delivery/PR evidence; a `blocked` card may be stale. Reconcile against actual history and exact card revision before counting, rather than assuming directory location equals WIP. Work already active at feature enablement is grandfathered without duplicate claims; if the effective WIP count exceeds the limit, **do not start new cards** until it falls below the cap.
6. Report `active_items / cap`, `parked_unfinished`, per-item completion stage and exact admission denial reason in `am lazy status`/existing status surface. If a provider has spare quota while the WIP cap is full, direct it to productive verification/correction on active items or leave the allowance unused. Do not overcommit, lower evidence standards, fabricate work or silently expand the cap.

**Tests:** two agents executing distinct safe substeps of one card consume **one** WIP slot; two independent cards consume two; a third new card is refused even with an idle worker and near-expiring quota; a completed/accepted card releases its slot only after all required shipping gates; unmerged/unverified work retains its slot; a proven protected wait parks durably, preserves debt and safely permits a new item; parked reactivation obeys the limit; parallel clients and service restart cannot oversubscribe; adding more providers/hosts never increases operator WIP implicitly; no other operator inherits this preference without explicit configuration.

## Stage 2: window-aware admission, not quota burning

1. Derive an **optional** provider/account-pool admission policy from verified allowed usage observations, cross-model shared pools, verified reset times, actual run-level budgets and calibrated per-task consumption/outcome costs. Record data age and confidence, explicitly distinguish provider-stated reset from router cooldown, and respect weekly/more restrictive limits. Refresh after a meaningful dispatch, stated reset, provider refusal or long inactivity; cap reading frequency.
2. Optimise **value-weighted, verified work completed before an expiring allowance**, with additional eligible parallel capacity only if tasks, host, lane, verification and operator authority permit. Avoid indiscriminate exhaustion, low-value busywork, paid calls to probe usage, and starvation of weekly headroom. Start from conservative fixed concurrency when telemetry is unknown; skip urgency-based choices rather than invent percentages. Provide an operator-configurable five-hour utilisation preference subordinate to quality, spend, weekly limits and stop gates.
3. Meter every child and coordinator call once, distinguishing measured/assumed usage and dispatch count. Aggregate atomically against bounded activation budgets so parallel starts cannot oversubscribe `max_paid_calls`, `max_tokens` or hard deadlines. Preserve the existing fail-closed unknown child-usage behavior.
4. Treat actual user account quotas as **shared** by relevant models/clients; do not multiply their pools by assigning separate workers. A provider's advertised five-hour reset is not a promise of capacity if weekly allowance is depleted.

## Stage 3: qualified local work

1. Reuse `config/models.yaml`, the LM1 benchmark corpus and real local host capabilities. Current `_assess()` rejects bare `executor == local` reconnaissance as `ungrounded_local_executor`, and deterministic route choice does not perform the task. Do **not** remove these protections.
2. First offer local models bounded, **grounded** tasks where the controller supplies explicit source snippets/structured evidence and where local output is independently checkable: metadata classification, task triage, log/test failure clustering, candidate extraction and cheap draft synthesis. Implement the smallest authenticated, least-privilege grounded-context interface using current router; never imply full repo access from text-only inference.
3. For local repository edits or independent review, require separate task-class benchmark qualification, permitted tool/worktree access, reproducibility, material quality floor and independent external verification where applicable. Document GPU memory occupancy/serial limits (existing lab RTX 3080 has 10 GiB) and never launch conflicting resident Ollama loads. Failed competence tests or missing deployable model mean retain a qualified paid route.

## Acceptance and rollout

- Regression tests: two eligible different-repo tasks progress concurrently within the operator WIP cap; one-repo write conflict is rejected; same card/revision never dispatches twice; dependency reservation works; provider and GPU capacity holds; deterministic ordering; crash/restart with two children; stop/pause cancels/fences or observes **both**; stale worker/dirty tree does not permit unsafe lease recovery; quota exhaustion blocks only the affected pool; sibling finishes independently.
- Accounting tests: concurrent budget admission cannot exceed caps, coordinator and child usage each charged once, missing usage fences continuation, five-hour versus weekly conflicts handled conservatively, unknown/stale reset never creates phantom headroom, no paid probe call.
- Quality tests: routing to local is grounded and task-class qualified, otherwise it fails closed; a green test suite alone cannot self-approve a write; independent cross-family review and owner acceptance remain separate. Reproduce the 2026-11-21 regression where 9,843 tests passed but independent review rejected guard removal, and preserve that gate.
- Canary: read-only or disposable independent tasks first with two execution slots and no more than two distinct operator-owned active work items, then two genuine different-repo governed low-risk writes only after tests and independent review. Document real simultaneous time intervals, unique execution IDs, before/after lead time, verified completions, quota telemetry availability, false collisions, missed reviews, orphaned children and cancellation. Compare to a serial baseline with comparable tasks; rollback via feature flag/max concurrency 1, no host reboot or unsafe live-unit test.
- Produce source-linked evidence in `result_path` and reconcile the existing owner cards and review debts. Merge/deploy only through normal gates; a PR or mock test does not count as deployed. Ship the smallest demonstrably useful concurrency slice before optional adaptive pacing. If no qualified work or reliable usage telemetry is available, report the limit precisely instead of manufacturing usage.

## Progress check (2026-12-07, Opus acceptance decision: NOT YET)

- Delivered so far: PR #324 merge bce2124693dabcb087369a4d9d4bd59ffcbe07d1: baseline and corrected disposition (steps 0-1); Opus APPROVE_WITH_CONDITIONS.
- Unmet done-when criteria: all WIP and concurrency tests pass; status reports the WIP count and denial reasons.
- Smallest next step (this is what the next dispatch of this card does): plan steps 2, 3 and 6 with the cap off (WIP reservation on LazyUsageRun.created_by plus repo_id/task_id, a durable parked state, a status field). Steps 4-5 wait for the liveness card's advisory-ownership fault tests.

## Progress check (2026-12-10, historical): the pilot decision, now spent

- The 2026-12-07 Opus NOT YET is recorded as `acceptance_decision` (finding N, #388; legacy ledger binding, finding S). Sol reviewed the lab delivery commit itself on 2026-12-10, citing the same next step. That dispatch (execution f6736fce) implemented only that step; the `acceptance_decision` now on this card, recorded after #395, supersedes it.

## Progress check (2026-12-10, after #395)

- Steps 2, 3 and 6 merged as #395 (75ed333e), dormant with the cap off, deployed on the lab (`deploy/dev-20261210f`; one advance shows `wip.cap: null` and no denials).
- The Opus decision records the next increment as `acceptance_decision` (bound to execution f6736fce and commit 4e8c984b); the cap stays off until that increment is accepted.

## Progress check (2026-12-10, after #399 and #404)

- Steps 2, 3 and 6 merged as #395 and #399; the WIP cap stays off by default. The liveness card's plan step 4 fault tests (launch crash, replay refusal, controller restart, legacy rows, not_launched and released settlement) merged in #404 and passed in the full lab suite at 882e5f9d (11285 passed, exit 0). The Opus decision on #404 states that plan steps 4-5 of this card may proceed after that merge and its deploy; the liveness card's remaining items are hardening residuals, recorded in its own next step. The `acceptance_decision` above supersedes the spent #398 decision.

## Progress check (2026-12-10, after #407)

- Plan steps 4-5 merged as #407 and deployed (`deploy/dev-20261210n`): opt-in two-slot dispatch with durable child reservations; concurrency defaults to one; two-slot advisories require an ownership-capable host.
- Next: the governed two-slot canary (enable `max_concurrent_executions: 2` for one observed activation). It is a controller step with its own Opus decision. Card acceptance stays NOT YET until the canary evidence exists.

## Progress check (2026-12-12)

- The liveness card's advisory-ownership fault tests (plan step 4 plus all residuals) are delivered, verified and accepted (#404, #412; deployed deploy/dev-20261212a), so the advisory-ownership precondition of the recorded next step is met. Plan steps 4-5 are already merged in #407; the canary has its own Opus decision, and still needs the am start pass-through flags and a second provider pool (the lab Claude lane is auth_failed).
