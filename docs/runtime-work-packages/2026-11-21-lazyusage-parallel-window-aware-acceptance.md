# Parallel lazyUsage admission and acceptance evidence

## Disposition

The owner card remains `ready`. Steps 2, 3 and 6 merged through #395 and #399 with the WIP cap off by default. The current increment implements steps 4 and 5 and the inherited WIP release correction. Concurrency defaults to one. The two-slot candidate and disposable process canary are documented below. Independent verification, adjudication, merge, deployment and the live canary remain open. [Owning task](../../automation/review/agent-tasks/ready/2026-11-21-lazyusage-parallel-window-aware-dispatch.agent-task.md) · [Liveness card](../../automation/review/agent-tasks/ready/2026-11-26-read-only-liveness-and-dispatch-admission.agent-task.md)

## November baseline

The task checkout, lab deployment checkout `deploy/dev-20261126c`, and lab `origin/dev` tracking ref resolved to `5498873c76c9932664c7ce18a5b006cfe3880c0e` on November 26. Local `dev` was `75b24f72`. The deployment checkout establishes a source revision. Verification of the running service's loaded build was unavailable because the sandbox could neither reach the loopback HTTP port nor query the systemd bus. The live SQLite ledger and local worker health were readable.

The backend already admitted activation `c989e02b-1355-498a-b2ed-58b55054e2c9`, with a recorded owner and all three repositories in scope. It linked the exact owner card and digest `e209b71d617423e6ed0bfe884cdd7c52a04edd557779da08ea845f6f229462e2` to execution `7609c0a7-cacd-4e63-b480-a56a220bc095`. The worker reported that ID in flight. Lease `6ef737c5-567d-494f-9b73-805a1055ee5d` bound this Odysseus worktree and branch to the Lab. The execution was running and its worktree unresolved. The task used `estate-queue-priority-execution@v2` and this already admitted Codex write lane. The exact serving model was absent from the execution's available provenance during the capture. Controller retention was for `architecture_judgement` and `final_acceptance`. [Initialiser](../initialising-prompts/estate-queue-priority-execution-v2.md) · [Worker contract](../aoteru-model-host-routing-contract.md)

`aoteru` was absent and the bundled client had no configured backend. The canonical Python preflight used live Lab worker health and a temporary projection of the live DB's routing, lease and execution metadata. It confirmed the lease and denied an additional Codex launch because `launch outcome not recorded`. This is an in-flight launch marker. Lab was eligible, and the registered Home worker transport failed DNS resolution. Preflight recommended Lab deterministic compute with no model alias. GLM-Flash had a launcher, and the registered Lab worker and current preflight denied that reviewer route as unqualified. The available estate Claude route uses Sonnet and no live route attested Haiku or Terra for this review. Independent implementation review remains owed when there is a candidate diff and a qualified cross-family lane. [Preflight](../../src/delegation_preflight.py) · [Estate host registry](../../config/estate.yaml) · [Provider registry](../../config/models.yaml) · [Review model policy](../subscription-model-currency-policy.md)

## Stage 0 observations

Three child intervals were linked to the current activation at 03:31:55 UTC. Their peak observed overlap was one. The windows below use the backend timestamps in UTC and exclude the advisory coordinator from child occupancy.

| Execution | Repository and lane | Start | End at capture | Execution and worktree |
| --- | --- | --- | --- | --- |
| `19fc4b65-c6a4-49bb-b0b1-264c5a1863a6` | Odysseus, Codex write | 02:46:51.660 | 02:56:42.695 | Succeeded, finalised |
| `4cd3896f-f55d-4cef-b3ca-2babde6ea3df` | Odysseus, Codex write | 02:57:29.791 | 03:27:05.822 | Succeeded, finalised |
| `7609c0a7-cacd-4e63-b480-a56a220bc095` | Odysseus, Codex write | 03:27:47.099 | Still running | Worktree unresolved |

The UTC ledger timestamps have microsecond precision. They give gaps of 27.506454, 47.095985 and 41.276341 seconds, totalling 115.878780 seconds. Rounding each gap to milliseconds before summing gives the review's 115.878 seconds. Rounding only the total gives 115.879 seconds. Subtracting the rounded endpoints displayed above gives 27.507, 47.096 and 41.277 seconds, which sum to 115.880. The gaps may include planning, preparation, finalisation and observation. The checkpoint stores current reasons and bounded history, so the query cannot assign historical seconds to approval, quota, verification, lease conflict or lack of eligible work. Current skipped reasons were one `attempted_this_activation` and one `awaiting_owner_acceptance`. The current ledger held 13 approval, five verification, five independent-review and three owner-acceptance entries in `owed_reviews`. These count gate entries, and a card may carry several. The run counter included the three child dispatches and an advisory Sonnet coordinator call. The routing ledger records the Claude provider outcome at 02:46:44.431 UTC, and the coordinator charges one dispatch before calling its provider. Two successful worker intervals establish worker progress, with owner acceptance and any required shipping gates tracked independently. [Coordinator accounting](../../src/lazy_usage_coordinator.py#L370)

Over the preceding seven days, 18 recorded activations reported 45 paid dispatches in total. Twelve ended on a ceiling, five were stopped by the operator, and one was running. The ceiling reasons were `max_paid_calls` (7), `max_seconds` (2), `max_no_delivery_turns` (1), `max_repeat_failures` (1) and `max_tool_calls` (1). Historical skipped-state timestamps and eligible idle time were unavailable. The latest routing rows exposed a Codex launch marker and earlier successful Claude and GLM outcomes. At capture the single active lease was Odysseus's, with no current lease collision visible. The evidence does not establish a historical collision or provider refusal rate.

The Lab's three registered checkouts were available. Their Git metadata showed 25 Odysseus `ready` cards, 11 Misumi cards in its five execution and review buckets at `4e25918542ef6a11161c71b489e876273d2fbb0d`, and 24 PhD `running`, `ready` or `review` cards at `e5f3c282a5e4c63e2eba189c990cd2e540c09a23`. These are file counts. The backend supplied the live claim for the selected Odysseus card. Accepted backlog totals for the other owner queues remain unverified. [Repository registry](../../config/repositories.yaml) · [Queue layout](../../scripts/agentic_portfolio.py)

At 03:29:49 UTC, the trusted Codex usage reader returned unknown. Its non-billable CLI read closed the stream and the authorised rollout reader found no recent events. The Codex launch marker had an observation deadline of 04:12:47.920 UTC, which came from router bookkeeping. Claude and GLM published no headless allowance in the existing readers. All three therefore had unknown remaining five-hour and weekly allowance and unknown provider-stated reset in this capture. `glm` and `glm-flash` share the router's GLM reservation. No paid usage probe was run. [Usage reader](../../src/provider_usage.py) · [Provider launch admission](../../src/estate_router.py#L185)

### Read-only query provenance

The SQLite connection used `mode=ro`, with the capture window and activation ID bound as parameters. The query set used for the baseline follows. The interval query filters inherited execution references by the activation's start time. Its start and end timestamps measure worker occupancy where those timestamps exist.

```sql
SELECT id, state, started_at, json_extract(checkpoint, '$.phase'),
       json_extract(checkpoint, '$.in_flight_execution_id'),
       json_extract(counters, '$.paid_calls')
FROM lazy_usage_runs
WHERE state NOT IN ('completed', 'stopped', 'failed', 'budget_exhausted');

WITH ids(id) AS (
  SELECT json_extract(checkpoint, '$.in_flight_execution_id')
  FROM lazy_usage_runs WHERE id = :run_id
  UNION
  SELECT json_extract(j.value, '$.execution_id')
  FROM lazy_usage_runs r, json_each(r.checkpoint, '$.ledger') j
  WHERE r.id = :run_id
)
SELECT e.id, e.repo_id, e.provider, e.executor, e.lifecycle_state,
       e.started_at, e.finished_at, e.worktree_resolution
FROM ids JOIN estate_executions e USING (id)
WHERE e.submitted_at >= (SELECT started_at FROM lazy_usage_runs WHERE id = :run_id)
ORDER BY e.submitted_at;

SELECT j.value AS reason, count(*)
FROM lazy_usage_runs r, json_each(r.checkpoint, '$.skipped') j
WHERE r.id = :run_id GROUP BY reason;

SELECT json_extract(j.value, '$.gate') AS gate, count(*)
FROM lazy_usage_runs r, json_each(r.checkpoint, '$.owed_reviews') j
WHERE r.id = :run_id GROUP BY gate;

SELECT state, terminal_reason, count(*), sum(json_extract(counters, '$.paid_calls'))
FROM lazy_usage_runs
WHERE started_at >= datetime(:capture, '-7 days')
GROUP BY state, terminal_reason;

SELECT e.id, e.lifecycle_state, e.worktree_resolution, e.admission_head_sha,
       p.id, p.status, p.host_id, p.heartbeat_at,
       json_extract(r.checkpoint, '$.task_ref'), json_extract(r.checkpoint, '$.task_revision')
FROM estate_executions e JOIN park_leases p ON p.id = e.lease_id
JOIN lazy_usage_runs r ON json_extract(r.checkpoint, '$.in_flight_execution_id') = e.id
WHERE e.worktree_path = :worktree;

WITH ranked AS (
  SELECT executor, created_at, escalation_reason,
         row_number() OVER (PARTITION BY executor ORDER BY created_at DESC, id DESC) AS rank
  FROM routing_decisions WHERE task_class = 'provider_outcome'
)
SELECT executor, created_at, json_extract(escalation_reason, '$.provider_health.state'),
       json_extract(escalation_reason, '$.provider_health.retry_after'),
       json_extract(escalation_reason, '$.provider_health.retry_after_assumed')
FROM ranked WHERE rank = 1;
```

## Consequences for the implementation

- **Execution and stop.** `advance()` returns to observe one checkpointed execution and `_choose()` returns one feasible card. For a governed write, the lease transaction and activation guard run before the durable worker start. The status fence can abort a start the worker has yet to see, then observe the writer and finalisation units. An advisory row has `worker_pid=os.getpid()` and no durable worker handle. `_stop()` can only observe its synchronous caller. A restart or lost return may leave uncertainty about the paid child, and that PID supplies no proof of the child's quiescence. The first canary needs the reviewed handoff's durable per-advisory identity, launch fence and stop/restart observation. Recheck when that exact dependency has runtime and fault-test evidence. [Advance and advisory dispatch](../../src/lazy_usage_runtime.py#L1674) · [Current stop fence](../../src/lazy_usage_runtime.py#L1599) · [Governing write lane](../../src/estate_write_lane.py) · [Liveness review conditions](2026-11-26-liveness-and-admission.md#cross-family-design-review-2026-11-26)
- **Provider occupancy.** Codex read-only and Codex write share `_execute_codex_with_sandbox`. That function atomically reserves a provider launch outcome and clears it on an observed result. The next launch is refused while that outcome is pending, even when the new child has a different repository lease. The current qualified write lane is Codex only. Another repository, a second lease or a favourable window reading cannot establish capacity for the two-write test. Enable that phase only with qualified capacity and an independently verified change at the existing admission authority. [Shared provider reservation](../../src/estate_router.py#L185) · [Shared launch path](../../src/estate_router.py#L1503) · [Feasibility gate](../../src/lazy_usage_runtime.py#L788)
- **Owner WIP.** `/api/lazy-usage/start` resolves the request owner and `LazyUsageRun.created_by` persists it across clients. Opt-in requires a real authenticated owner because the shared route helper can return the `api-token` placeholder. Current `EstateExecution` rows lack a durable principal and canonical card binding. A generic estate run authorises a caller but its envelope lacks card identity. The cap needs a transactional reservation at the existing owner-card admission boundary, with compatibility checks for other authorised task clients that advance those same cards. A review debt row, a bucket move, or a generic `acceptance_evidence` entry is insufficient by itself to release a WIP reservation. Use exact-revision worker and owner evidence and require any merge or deployment evidence called for by that card. Establish a protected wait from recorded owner authority before allowing a parked item to free an active slot. No parking inference was made from the observed 26 debts. [Authenticated start and status](../../routes/lazy_usage_routes.py) · [Scope owner](../../routes/estate_routing_routes.py#L80) · [Durable execution and activation models](../../core/database.py#L958) · [Acceptance stages](../../src/lazy_usage_runtime.py#L1070)
- **Usage and status.** Activation accounting, advisor checkpoints, owner-ledger approvals, `ungrounded_local_executor` and repository lease protections already exist. The provider-stated window check is called by `advance()` immediately before dispatch. The router independently enforces launch health and the shared provider reservation. Concurrency must reserve headroom for each child and settle it once, including unknown-usage fences. The existing status response is displayed as JSON by `am lazy status`, so an owner-scoped backend status field can surface the cap, parked count, per-item stage and denial reason through the current client. [Window check](../../src/lazy_usage_runtime.py#L1830) · [Advisor](../../src/lazy_usage_advisor.py) · [Owner ledger](../../src/owner_ledger.py) · [Status client](../../companion/laptop_client/aoteru.py#L558)

## Acceptance and rollout debt

In a disposable SQLite fixture at HEAD, an `after_commit` hook invoked `stop_run()` from a separate session immediately after the advisory row became durable. The row had the controller PID and no worker handle. The recorded sequence was `stop committed: stopping`, then `router called: stopping`. Both the router call and worker observation were stubbed. This demonstrates an existing launch window after the committed stop. Widening advisory occupancy would carry that gap into both slots. [Advisory dispatch](../../src/lazy_usage_runtime.py#L1870) · [Stop](../../src/lazy_usage_runtime.py#L1599)

The November 21 review gate was rechecked against exact commit `129540ec5f6f4a55c061fffc3937eecc5a442a64`. That change removed the isolated `CLAUDE_CONFIG_DIR` with `disableAllHooks`, substituted `--safe-mode --restricted` and changed its test to require those flags. Historical CI reported 9,843 passing tests, and independent GLM-5.3 review rejected the change. The commit is outside `origin/dev` ancestry. HEAD still has the isolation and the assertion. This is historical independent evidence, and any implementation for this card will require its own head-pinned independent review. [Reliability acceptance record](2026-11-19-lazyusage-reliability-acceptance.md#activation-fda677a6-2026-11-21-a-delivery-the-independent-review-rejected) · [Current guard](../../src/estate_router.py#L1884) · [Guard test](../../tests/test_provider_usage.py#L294)

An isolated call to `evidence_stages()` with that exact rejecting review, a deterministic pass, successful finalisation and synthetic owner acceptance still returned `complete=false`. Eighteen focused baseline tests passed for stop, restart, activation races, provider launch reservation, accounting, Claude isolation and evidence gates. The 62 provider-window tests also passed in isolation. All seven SQL queries executed against the read-only backend and the relative source paths resolved. Full-suite and two-child verification are pending. This sandbox denies local socket-pair sends used by asyncio, and the live ledger shows an active writer on the Lab. [Runtime tests](../../tests/test_lazy_usage_runtime.py) · [Reliability tests](../../tests/test_lazy_usage_reliability.py) · [Provider window tests](../../tests/test_provider_usage_live.py) · [Suite isolation incident](2026-11-19-lazyusage-reliability-acceptance.md#controller-mistakes-and-learnings-2026-11-19-to-2026-11-21)

After the advisory ownership dependency is verified, compare equivalent disposable or read-only cards at concurrency one and two. Require two unique overlapping child IDs, at most two active owner cards, independent sibling settlement, and worker or process evidence for every abandoned or cancelled child. Exercise restart and stop with both occupied and verify no paid call replays. Record provider pool observations, elapsed time, false collisions, unresolved children and exact evidence debts. Advance to distinct-repo low-risk writes only with qualified provider capacity, passing deterministic checks, independent review and the normal owner gates. Rollback for an implemented canary lowers concurrency to one for new admissions and lets existing child IDs reconcile under their original fences before any code revert.

## Concurrency-one implementation evidence (2026-12-10)

The WIP reservation uses the authenticated `LazyUsageRun.created_by` and the repository's card ID. A bucket move, a new card revision and a fix round on the same owner card reuse its slot. Admission is enforced only in LazyUsage `advance()`, before lease preparation. Selection prioritises active cards and eligible returning parked cards over new work. Generic estate requests have no canonical card binding and are outside this admission boundary. The cap stays at zero or unset pending acceptance of this step. The start API preserves explicit settings across activations for identified owners. The shared `api-token` placeholder cannot opt in. First opt-in reserves open cards with a pending debt or recorded ledger attempt across the owner's run history, including debts whose ledger entry has aged out and attempts without an execution ID. An unresolved historical card blocks opt-in. [Reservation and reconciliation](../../src/lazy_usage_runtime.py) · [Database models](../../core/database.py)

The owner can park an active card through `POST /api/lazy-usage/wip/park` with its current `task_ref`, evidence and next step. The card must evidence a recognised protected gate and its execution and lease must be settled. The record retains the blocker, evidence, owner, card revision and clearance trigger. Parking a third unfinished card requires an explicit rationale, stored with the operator exception. Status shows `wip.active_items`, `wip.cap`, `wip.parked_unfinished` and each item's stage. At the cap, admission denials include the reason, run ID and observation time. They clear below the cap. [Owner routes](../../routes/lazy_usage_routes.py)

Release requires the existing execution, verification, review and acceptance stages to complete on the bound delivery. The owner card's acceptance entry cites `ref`, `execution_id` and `task_revision`. For writes it also binds the finalised `commit_sha` and `merge_sha`. It cites `deployment_ref` for either `deployed_sha` or `deployment: not_required` where the owner contract permits. Terminal cards with only legacy free-text acceptance keep their slot and report `legacy_acceptance`. This change is local to the existing owner-card runtime. The canary and steps 4–5 await advisory ownership fault-test evidence. [Owner-card contract](../../automation/review/agent-tasks/ready/2026-11-21-lazyusage-parallel-window-aware-dispatch.agent-task.md)

The Lab deterministic run passed **436 tests**, including seven WIP cases, across `test_lazy_usage_{runtime,reliability,delivery,development,acceptance,coordinator}.py`, `test_provider_usage.py` and `test_provider_usage_live.py`. The cases cover the default-off path, account isolation, a third-card refusal before leasing, concurrent reservations, old-run inheritance, evidence bound to the delivery, protected parking, restart, readmission and the third-parking exception. The test process used disposable SQLite and a local OS pipe for asyncio's internal wake-up because this sandbox denies socket-pair sends. SQLite and PostgreSQL schema and reservation SQL compiled. The PostgreSQL check was compile-only. [WIP cases](../../tests/test_lazy_usage_runtime.py#L977)

The initial broader suite was stopped at 24% after five local socket permission failures. Targeted reruns of the affected CalDAV, Chroma and Docker modules reproduced the same five failures on that candidate and on a clean archive of its base revision, with 29 passes on each. The reported full-suite pass was on `4e8c984b2f2745f9538c1f3577c3afaf1dff372e` and applies to that revision. [CalDAV](../../tests/test_caldav_redirect_hardening.py) · [Chroma](../../tests/test_chroma_client.py) · [Docker access](../../tests/test_cookbook_docker_access.py)

The checked worktree is based on `eed24fb9ac8994611e537facf1868c8be0cec6af`. The SHA-256 of the Git diff over the four Python paths is `f44201a41fbf52e49572822f89e5002b086a4e2be6beef788a1446605f32f84e`. The Lab ledger binds this change to an existing Codex write execution and lease. Its concrete serving model is not attested in the record available to the worker. Preflight selected the Lab deterministic lane. A separate Codex review could not launch while the current launch outcome was pending, and the sandbox could not reach the estate HTTP endpoint. Independent Sol verification and Opus adjudication remain due on the controller-finalised head. Merge, deployment and owner acceptance remain pending. [Routing contract](../aoteru-model-host-routing-contract.md)

### Verification of the NOT YET correction

The correction is based on `4e8c984b`. The Python diff SHA-256 is `9993f911540fc5f04484ba30122296043654a87a08be035b7837d4aac09e7a6f`. The lazyUsage and provider suites and the Git checkout fixture passed 547 tests in a detached checkout, using an OS pipe for asyncio's wake-up in the sandbox. The 13 WIP cases cover aged-out debt, fail-closed opt-in, third-card refusal near a provider-stated reset, a fresh database session factory, the legacy acceptance stage, referenced deployment dispositions and clearing stale denials. They also check that inherited work without execution or run provenance cannot be parked as settled. [Runtime tests](../../tests/test_lazy_usage_runtime.py)

The full-suite attempt stopped at five failures. Five CalDAV, Chroma and Docker socket failures reproduced in targeted runs on both `4e8c984b` and the correction. The separate repository fixture that failed in the archive passed in a detached Git checkout. The full lab suite then passed on the correction at `3d840319` (11258 passed, 47 skipped, 5 xfailed).

The Lab ledger confirms the existing active Codex write lease for the correction and zero opted-in WIP policies. The serving model was absent from the available routing record. The estate preflight endpoint was unreachable from the worker sandbox, so deterministic checks ran on a detached snapshot of the leased worktree. Independent Sol verification and Opus adjudication remain due, followed by any required merge and deployment. [Routing contract](../aoteru-model-host-routing-contract.md)

## Cross-family review (2026-11-26)

Reviewer: claude-opus-5-5 (Claude family; the author is Codex, GPT family, so the review is independent). Verdict: **APPROVE_WITH_CONDITIONS**. The baseline is an honest, well-evidenced document that states its own limits; the conditions below correct its disposition and set the next dispatch:

1. The disposition is corrected: only enabling concurrency above 1 (plan steps 4-5) and the canary are blocked at the execution boundary, because each advisory child holds only the controller PID and has no worker handle (the liveness design, merged and reviewed, specifies the fix). The WIP reservation, the durable parked state and the status surface (plan steps 2, 3 and 6) do not touch advisory launch or stop and are useful with one execution at a time, so they are NOT blocked.
2. The shared Codex launch reservation rules out the two-write phase of the canary while Codex is the only qualified write lane. Rewrite the canary's write phase so it requires either a second qualified write lane or a separately reviewed per-child Codex reservation.
3. Evidence nits to fix when the document is next touched: state the timestamp precision used and reconcile the idle-gap totals (see Stage 0 above); explain why four paid dispatches were charged for three children; record the author's actual model (step 7 and the latest-model rule); file the launch-after-stop window seen in the document's own fixture test as a defect against the liveness work.
4. NEXT DISPATCH of this card: implement plan steps 2, 3 and 6 with the cap OFF by default. A transactional reservation keyed on `LazyUsageRun.created_by` plus canonical `repo_id/task_id`, taken at the existing card-admission boundary before the lease transaction; refuse opt-in when the principal is the `api-token` placeholder; release a slot only when `evidence_stages()` is complete at the exact revision; add the plan's tests and a status field. Leave steps 4-5 until advisory ownership has runtime and fault-test evidence.

Controller verification of this document commit (`ddb8226c`): the one changed file is inside the card's allowed paths, is Markdown only, and every relative link resolves at HEAD. This verifies the document only; no runtime behaviour changed.

## Two-slot implementation candidate (2026-12-10)

The worktree and the lab deployment checkout were both at `030c7fab`, which contains #404 at `cd69d44f`. The liveness card records 11,285 passing tests at the reviewed #404 correction, `882e5f9d`, including the advisory launch and restart fault cases. The read-only lab ledger confirmed active Codex write execution `bbd52537-44f2-4957-88f8-92680cdbd8d5` and its lease bound to this task and worktree. The deployed service's HTTP endpoint was unreachable from the worker sandbox. [Liveness evidence](../../automation/review/agent-tasks/ready/2026-11-26-read-only-liveness-and-dispatch-admission.agent-task.md) · [Liveness merge](https://github.com/tyecam1/odysseus/pull/404)

An authenticated owner can request `max_concurrent_executions: 2` on the existing start route with an enabled owner WIP cap. Status reports the limit, all occupied execution IDs and selection refusals. Each slot has a durable child record keyed to its execution ID and canonical card revision. The activation lock serializes child reservation, the owner WIP binding and dispatch charges. Advisories require the ownership-capable local Linux lab worker and start from the #404 ownership marker. The router rechecks the selected host and explicit provider. The second slot uses the existing activation and ranked frontier. A coordinator may plan before children start, and subsequent selections reuse the ranking while children hold reservations. [Runtime](../../src/lazy_usage_runtime.py) · [Route](../../routes/lazy_usage_routes.py) · [Child reservations](../../core/database.py)

Admissions check card identity, declared dependencies, repository write conflicts, host requirements, shared provider occupancy and verified usage windows. Token headroom includes a conservative reservation for each unsettled child. Actual worker usage replaces the reservation on settlement, and missing paid/tool totals fence further admissions. A paused or stopped activation can fence pending advisories through the ownership marker. Claimed advisories remain under observation until the liveness protocol proves quiescence. Writers retain their existing worker fences and exact-lease finalisation or recovery. Unresolved leases remain visible as debt. [Runtime and accounting](../../src/lazy_usage_runtime.py) · [Worker ownership and settlement](../../src/estate_write_lane.py)

An inherited WIP slot with an empty revision can release only on acceptance bound to its exact execution ID and, for a write, its finalised commit SHA. A recovered revision still has to match. Deterministic verification, independent review where required, owner acceptance and the applicable merge and deployment evidence remain required. [WIP reconciliation](../../src/lazy_usage_runtime.py) · [Regression tests](../../tests/test_lazy_usage_runtime.py)

### Canary and rollback

The disposable rehearsal runs comparable serial and two-slot activations with two read-only fixture cards in different repositories. Each child is a real local process started through the advisory ownership gate. SQLite, placement and the provider result are fixtures. The tests check distinct IDs, overlapping intervals only at two slots, one successful sibling despite a failure, and refusal of a third owner card with a worker slot free. The restart and control tests exercise lost responses and observation without a second paid launch. [Canary and fault tests](../../tests/test_lazy_usage_runtime.py)

| Slots | Synthetic execution ID | Start (s) | End (s) | Fixture outcome |
| --- | --- | ---: | ---: | --- |
| 1 | `002b282b-8a46-4503-9eee-a2a09dce6a0e` | 0.000000 | 0.018352 | Verified advisory |
| 1 | `3e74906f-518f-41e0-ab82-e185ed03709b` | 0.109044 | 0.127128 | Simulated provider refusal |
| 2 | `b7d6b5c9-ce0b-466a-aba9-fa83f8fb90e8` | 0.000000 | 0.194989 | Verified advisory |
| 2 | `a1f863a4-f001-4183-9898-9e8f6f8d3e97` | 0.098843 | 0.120016 | Simulated provider refusal |

Time is relative to the first process start in each run. The serial run had zero overlap and the two-slot run had 0.021173 seconds of overlap. Fixture barriers controlled exit timing. The live lead-time comparison and provider usage measurements remain open.

For the deployed canary, use two owner-authorised disposable read-only cards with independently qualified provider pools on the ownership-capable Lab. Place a self-contained Claude subscription evidence card first. The existing repository-task preflight still depends on Codex readiness for that lane, so check it before starting either call. Run the same work at one and two slots, with an operator WIP cap of two, and record execution IDs, worker start and finish, verification and acceptance, provider-stated window availability, and any refused, cancelled or unresolved child. The write phase requires two independently qualified write pools or a separately reviewed change to the shared Codex launch reservation. The current registry and routing evidence establish one qualified write pool. Roll back by stopping or draining the pilot through owner controls, proving both children settled, and starting a fresh activation with `max_concurrent_executions: 1` before any code rollback. [Canary requirements](../../automation/review/agent-tasks/ready/2026-11-21-lazyusage-parallel-window-aware-dispatch.agent-task.md) · [Provider routing](../../src/estate_router.py) · [Delegation preflight](../../src/delegation_preflight.py)

### Verification route

The bundled client had no configured backend and the loopback HTTP endpoint was unreachable. The canonical Python preflight on a read-only ledger snapshot selected the local Lab deterministic lane. A second Codex launch was fenced with `launch outcome not recorded`. The active lease and execution attest the Codex write lane, and the available record does not attest the concrete serving model. Remaining provider allowances and reset times were unknown. Controller responsibility is limited to cross-worker synthesis and final acceptance. Independent Sol verification and Opus adjudication are owed on the controller-finalised head under the existing decision authority. [Routing contract](../aoteru-model-host-routing-contract.md) · [Decision authority](../../AGENTS.md)

The candidate Python diff against `030c7fab` has SHA-256 `c962cb5691daa3425d500a5c470dcc4fbccd26a61a5bedd9c5002224bc4e1c9e`. The exact Python candidate passed 666 tests across lazyUsage, estate execution and routing, provider usage, and subscription model policy. The focused liveness, lifecycle and parallel run passed 44 tests. SQLite and PostgreSQL table and index definitions compiled. Runtime verification used disposable SQLite and an OS pipe for asyncio's internal wakeup. [Regression tests](../../tests/test_lazy_usage_runtime.py) · [Execution fault tests](../../tests/test_estate_execution_runtime.py) · [Routing tests](../../tests/test_estate_router.py)

The full-suite attempt reported 1,557 passes and one skip before stopping at five socket permission failures in CalDAV, Chroma and Docker tests. The three affected modules produced the same five failures and 29 passes in a clean archive of `030c7fab`. The complete Lab suite on the controller-finalised candidate remains due. [CalDAV](../../tests/test_caldav_redirect_hardening.py) · [Chroma](../../tests/test_chroma_client.py) · [Docker access](../../tests/test_cookbook_docker_access.py)
