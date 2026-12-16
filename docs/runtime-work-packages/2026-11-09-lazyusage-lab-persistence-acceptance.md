---
title: Durable lazy usage lab persistence acceptance
status: draft
owner: odysseus
task: 2026-11-09-lazyusage-bounded-persistent-continuation
updated_at: 2026-12-16
---

# Durable lazy usage lab persistence acceptance

## Purpose and status

Extend the existing Odysseus lab service with explicitly activated, bounded,
client-independent work. **Draft until live acceptance completes.** Disposable
fixtures establish local behavior only; they do not establish deployment or
real queued-task delivery. The owning task remains ready. Do not merge this
packet as part of this implementation session.

## Packet B authority and routing

Start HEAD: `308e655c`. Live source DB read confirmed the existing admitted
execution `9714754e-d6d9-486d-9269-4c196d7f8fd8`, active lease
`c951afdd-f371-4e9a-90ee-6372eb3f68f1`, and exact packet worktree/branch
`task/lazyusage-backend-persistence`. Packet A's earlier lease was already
released and was not reused. No lease was acquired and no second implementation
was dispatched by this worker.

The absent `aoteru` executable and unconfigured bundled client prevented HTTP
preflight. The backend Python preflight ran against a fresh read-only-source DB
snapshot copied to `/tmp` for the three bounded units (client, admin surface,
acceptance/docs). It confirmed the current write lease and eligible lab worker.
New Codex admission was unavailable because this admitted execution's launch
marker had no final outcome; this was not treated as additional quota or new
dispatch authority. Implementation continued inside that already-admitted
worker. Controller retention is final acceptance only
(`nondelegation_reason: final_acceptance`).

The initializer register was checked: active `estate-queue-priority-execution@v2`
is preserved as the backend policy reference. This bounded worker packet did
not invoke a new queue-selection initializer application. No application rating,
evolution event or independent-review verdict is invented. The central paid
provider registry lists Codex and GLM, with no qualified Haiku/Terra/GLM-Flash
review route demonstrated by this session; independent review remains owed.

## What was built

Packet A: `core/database.py` (`LazyUsageRun`), `src/lazy_usage_runtime.py`,
`routes/lazy_usage_routes.py`, and the existing service lifespan loop.
See [packet A evidence](2026-11-10-lazyusage-persistence-packet-a.md).

Packet B:

- `companion/laptop_client/aoteru.py`: checkout-free `am lazy` controls,
  S6 `am finalize`, and `am provider-health show/override`; JSON on stdout,
  compact run state, budget counters and owed-review count on stderr.
- `routes/lazy_usage_routes.py`: owned run lookup by optional `run_id`.
- `routes/estate_routing_routes.py`: provider-health read/admin override and
  S6 finalization HTTP adapters; finalization derives repo/host from the
  execution row and uses the existing control-plane authority checks.
- `src/estate_router.py`: serialized, append-only operator override evidence.
- `routes/api_token_routes.py`: dedicated `estate:admin` token scope.
- `.claude/skills/lazyUsage/SKILL.md`: backend entry-point wording only.
- `tests/test_lazy_usage_acceptance.py`: disposable DB, fixture delivery,
  disconnect, restart/single-dispatch and rollback assertions.
- `tests/test_estate_provider_override.py` and laptop-client tests: scope,
  identity, validation, audit, rate limit and request contracts.

## Activate, inspect and stop

Use the existing configured Odysseus service URL and bearer token; no new
configuration or secrets are stored. Mutating lazy verbs and finalization
require `estate:execute`; status/history require `estate:read` or
`estate:execute`. Runs are owner-scoped. Start without `--repo` selects the
existing registered three-repository scope. Budgets can only lower ceilings.

```sh
am lazy start --repo odysseus --budget max_paid_calls=2 --budget max_seconds=600
am lazy status
am lazy status RUN_ID
am lazy status --all
am lazy pause RUN_ID
am lazy resume RUN_ID
am lazy stop RUN_ID
am finalize EXECUTION_ID --message-file commit-message.txt
```

Omitting RUN_ID for pause/resume/stop selects the latest owned run. History
returns the backend's bounded default page (20 rows). Terminal budget exhaustion
requires a fresh explicit activation. A second non-terminal activation is refused.
Finalization is an explicit S6 commit/push operation on the recorded execution,
not a merge or permission to finalize unrelated work. Without a message file it
uses `Finalize governed estate execution`.

Provider state inspection and operator evidence:

```sh
am provider-health show codex
am provider-health override codex --reason 'Observed live lab Codex capacity; evidence reference ...'
```

Override requires an **`estate:admin` token owned by a current administrator**,
or the existing authenticated admin-session path. `estate:execute` alone is
insufficient, even for an admin owner. The row asserts operator-observed evidence;
it does not measure or fabricate capacity, qualify a worker/model, acquire a
lease, or bypass currency/permission checks. Only registered providers are
accepted. The reason is mandatory, bounded and audited with requesting identity
and token ID (never the bearer secret). Overrides append a `provider_outcome`
RoutingDecision with `ok`, no assumed reset, and the prefix
`operator-authorized override: `. A per-owner sliding window allows five
accepted attempts per minute. The existing audit history is retained; later
admitted launches and their outcomes govern subsequent gate decisions.

## Budget ceilings

| Budget key | Ceiling per activation |
| --- | --- |
| `max_seconds` | 14,400 seconds (4 hours) |
| `max_paid_calls` | 12 |
| `max_tool_calls` | 150 |
| `max_no_delivery_turns` | 8 consecutive turns |
| `max_repeat_failures` | 3 repeats |

Counters and deadlines survive restarts. Child usage must be reported; unknown
usage fences further dispatch rather than resetting spent-call accounting.
The initializer remains `estate-queue-priority-execution@v2` unchanged.

## Acceptance evidence

### Local scaffolding

Verified locally:

| Selection | Result |
| --- | --- |
| Separate `-m lazy_usage_acceptance tests/test_lazy_usage_acceptance.py` | 4 passed in 3.16s |
| Estate/laptop regression selection below | 427 passed in 76.12s |
| Final admin/auth selection after audit-identity hardening | 78 passed in 23.98s |
| Python syntax parsing and `git diff --check` | passed |

The regression command selected:

```sh
pytest -q tests/test_estate_provider_override.py tests/test_laptop_client.py \
  tests/test_lazy_usage_runtime.py tests/test_estate_routing_routes.py \
  tests/test_estate_router.py tests/test_estate_stage6_control.py \
  tests/test_provider_quota_health.py tests/test_delegation_preflight.py \
  tests/test_api_token_routes.py tests/test_api_token_user_route_gate.py
```

The final admin/auth rerun selected `test_estate_provider_override.py`,
`test_estate_routing_routes.py`, `test_api_token_routes.py` and
`test_api_token_user_route_gate.py`. Initial finalization-fixture failures
(missing required executor/provider fields) were corrected and rerun; no
test was skipped or deselected in these selections. Only existing SQLAlchemy
and Starlette deprecation warnings remain.

Execution used `/tmp/odysseus-glm-fallback-venv/bin/python`, explicit
`DATABASE_URL=sqlite:///:memory:` and isolated `ODYSSEUS_DATA_DIR` roots under
`/tmp`. As in packet A, sandbox socketpair writes prevent cross-thread asyncio
wakeup. The process-local launcher `/tmp/lazyusage-packet-b-pytest.py` caps
`selectors.EpollSelector.select` waits at 50ms before calling `pytest.main`;
application code and repository test policy are unchanged. The exact launcher
logic is:

```python
import selectors, sys, pytest
original_select = selectors.EpollSelector.select
def bounded_select(self, timeout=None):
    return original_select(self, 0.05 if timeout is None else min(timeout, 0.05))
selectors.EpollSelector.select = bounded_select
raise SystemExit(pytest.main(sys.argv[1:]))
```

The acceptance marker is `lazy_usage_acceptance`, run separately; no slow
designation is claimed without duration evidence. Fixture work really creates
and checks a disposable artifact and transitions its owner card. Its mocked
provider/host route is not production qualification. Restart coverage creates a
new service-loop task over the same DB, retaining one execution and cumulative
budgets. Live acceptance remains entirely outstanding below.

### Live results — required before accepting deployment

- TODO(live-delivery): real eligible low-risk owner task, preflight, lease,
  exact dispatch/model route, deterministic/independent verification, owner
  status transition and prompt-application trace.
- TODO(live-disconnect): client disconnect timestamps, independent continuation
  and actual delivered or advanced work/checkpoint.
- TODO(live-restart): controlled service restart, recovered checkpoint, retained
  budgets and proof of no duplicate mutation/tool/paid dispatch.
- TODO(live-governance): protected gate, stale approval metadata, unavailable
  reviewer while independent work proceeds, unqualified GLM write refusal,
  stale HEAD/lease collision rejection and correct provider/host selection.
- TODO(live-stop-cost): pause/resume, stop/cancel, all ceilings, empty frontier,
  repeating failure, process/transport interruption and no orphan workers.
- TODO(live-override): authenticated admin evidence, named-provider isolation,
  durable audit and renewed gate state; do not infer capacity from this doc.
- TODO(independent-review): qualified independent reviewer identity and verdict.
- TODO(deployment): normal release evidence, deployed commit/service version,
  health, activation state, actual worker route and task result.

## Rollback

Activation rollback: `POST /api/lazy-usage/stop` with `{"run_id":"RUN_ID"}`
(or `am lazy stop RUN_ID`), then observe status until the run row is terminal.
Keep the existing bounded cancellation, audit and unresolved-lease protections.

Code rollback: through the normal release process, `git revert -m 1 <merge-commit>`
for the merge commit, then `systemctl restart odysseus-aoteru-lab.service`.
Stop the activation and confirm its terminal run row before reverting code.
These are the activation and code rollback steps; no table deletion, record
rewrites, credential changes, forced lease release or second daemon is needed.

## Limitations and remaining debt

This packet is local implementation and acceptance scaffolding, unmerged and
undeployed. Mocked providers cannot prove real service restart safety, capacity,
independent review or live delivery. Loop recreation over the same disposable
DB simulates restart; it does not restart systemd. The existing service remains
opt-in, with no new daemon. Existing protected gates, qualification, write leases,
model currency, repository ownership and external publication gates still apply.

Commit finalization is an execution-environment dependency: `git add` was
refused with `Unable to create .../index.lock: Read-only file system` because
the sandbox exposes shared Git metadata read-only. Source changes are retained
in the packet worktree for the existing S6 controller finalization after this
execution is terminal. No branch ref, merge or deployment was changed here.

## Live acceptance evidence (2026-11-11, post-deployment e940e4f4)

Deployment: lab service `odysseus-aoteru-lab.service` on branch `deploy/dev-20261111`
at merged dev `e940e4f4` (PR #278, squash of task/lazyusage-backend-persistence
308e655c/​cc9bf999/​7ac1d11d/​ae4b2c6c). `systemctl restart` at 2026-11-11T00:37:15Z,
`GET /api/health` → 200, `GET /api/lazy-usage/status` live (default-off: `state: null`).

Activation `ac965b02-0dac-407a-8178-56de9ce0b209` (operator, 2026-11-11T00:38:20Z,
budget overrides max_paid_calls=2, max_seconds=3600; all other ceilings default):

- **Laptop-independent execution:** the run advanced under the service's own
  lifecycle loop with no controller process attached — every observation was a
  fresh connectionless HTTP GET. It refreshed the real three-repo frontier
  (digest bf38d600…), selected real queued task
  `odysseus:ready/2026-10-02-misumi-persona-growth-background-collaboration.agent-task.md`,
  ran delegation preflight, and — with the codex provider gate recording
  `quota_exhausted` until 2026-11-13T17:03Z (verbatim provider text: "try again
  at Nov 13th, 2026 5:03 PM") — correctly refused to reroute to an unqualified
  lane, parked the task (`delegation preflight has no qualified route`), and
  scheduled a bounded recheck (00:43:37Z). Counters at park: 0 paid calls,
  2 tool calls, 1 no-delivery turn. No spin: one frontier refresh per recheck.
- **Controlled service restart mid-run:** `systemctl restart` at 00:39:11Z while
  the run was active. After restart: service active, health 200, run row and
  checkpoint byte-identical (same `recheck_at` 2026-11-11T00:43:37.846924, same
  current task and frontier digest), counters unchanged (0 paid / 2 tool),
  `in_flight_execution_id` null — no duplicate dispatch, no paid call, no
  mutation. The loop resumed from durable state on its own.
- **Bounded recheck:** the parked recheck fired after its stated time and the
  run re-evaluated the frontier (single refresh), demonstrating event-based
  recheck rather than polling.
- **Controls:** `am lazy resume` and `am lazy stop` exercised (see below);
  second-activation refusal while a non-terminal run exists is covered by
  tests (`test_..._activation_conflict`) and by the API contract.

Known limitations / owed items (truthful, not blockers to the feature):

- **Real write-lane delivery through a live activation remains owed to the
  codex provider reset (2026-11-13T17:03Z):** the only queued tasks the current
  frontier offers require codex-class routes; the run correctly parked rather
  than dispatching unqualified. Fixture-level end-to-end delivery (frontier →
  preflight → dispatch → verify → status transition) is proven in
  `tests/test_lazy_usage_acceptance.py`.
- **Sol re-review of packet D owed 2026-11-13T17:03Z** (same provider limit);
  packet D delta carries labelled same-family GLM-5.3 corroboration
  (DELTA-APPROVE, quoted evidence) per the standing fallback rule.
- **Write-lane finalize-commit defect (packet C):** the runner's `git commit`
  step fails in the production service context only (disposable live-unit
  diagnostics pass); stderr instrumentation shipped in e940e4f4 — reproduce via
  the next governed codex-write execution after the reset and fix from the
  captured evidence. Until then controller commits after S6.2 recovery remain
  the documented workaround (four occurrences, each with an `Aoteru-Execution`
  trailer).

Rollback (verified steps): `POST /api/lazy-usage/stop` terminalizes any active
run; `git revert e940e4f4` on dev redeployed via the deploy branch plus
`systemctl restart` restores pre-feature behaviour; the `lazy_usage_runs` table
is additive (no destructive migration). Deployment rollback to
`deploy/dev-20261109` was left in place as the named prior deploy branch.

## Owning-task execution, 2026-11-20 (acceptance remains incomplete)

This section supersedes any earlier implication that fixture delivery or a
finalised commit discharges the owning task's live acceptance. **Not shipped.**
The owner card stays `ready`; this writer cannot edit owner cards or approve
itself. No unrelated task was started or closed.

Authority and current state:

- Admission/source HEAD and registered `origin/dev`: `b38d3388947d46c4e93ed66183c25c9ec23dc1c9`
  (includes #294). The registered deployment checkout is
  `deploy/dev-20261119f` at that SHA. This is checkout evidence, not a fresh
  observation of the running service's loaded version. The local `dev` ref is
  stale (`75b24f72`); it was not treated as the current upstream head.
- Explicit activation `f4b6f653-be3e-4e6c-a62b-f8f117bea279`, Odysseus only;
  current admitted worker `4bdbd84c-ba79-41f8-a0f3-5aa7c4a092b4`, `codex-write`,
  lab `hz2-workstation`; matching active lease
  `c687ee33-1b3a-4d50-bc46-fed358d8a5c8` binds this worktree and admission SHA.
  These were read from production SQLite with `mode=ro`. No lease was acquired,
  changed or released by this worker.
- `aoteru preflight` was attempted (binary absent); the bundled HTTP client was
  unconfigured. Real `delegation_preflight` on a fresh read-only-source SQLite
  backup under `/tmp` confirmed the lab, deterministic lane and active write
  authority. A new Codex admission was refused because the **existing running
  worker's** launch outcome is not yet recorded. Work continued inside that
  admitted worker; no nested paid launch or substitute router was used.
- The selected active initializer is `estate-queue-priority-execution@v2`,
  unchanged. Controller retention: `nondelegation_reason: final_acceptance`.
  Remaining subscription capacity is unknown. Provider health is not remaining
  quota: the snapshot reports GLM/Claude `ok` and Codex's in-flight launch
  `unknown`, with an observation deadline, not a provider-stated reset.

### Bounded correction and deterministic evidence

The deployed runtime used `worker_finalize_attested` as a verification pass:
committing in-scope changes substituted for deterministic checks, even when
no test result existed. Three new regressions first failed against the old
code (one positive-control check passed). The correction:

- Finalisation still commits through the existing lease/worker mechanism and
  releases a resolved lease, but never establishes deterministic verification.
  Scope/finalisation failures still fail closed; a recorded passing gate is
  required separately. A failed gate cannot be overridden by a successful commit.
- A successful unverified write keeps a verification evidence gap, plus any
  independent-review debt. Its checkpoint says `verification_pending` and its
  ledger says `unverified`. The next activation excludes an unchanged card as
  `awaiting_verification`, so it does not pay to repeat implementation while
  verification of the existing execution is owed.
- The legacy `verify_attempt` helper also rejects exit-zero success prose.
  Acceptance plus an independent review still cannot make an unchecked commit
  a complete delivery.
- Provider fixture tests now use a disposable home for lane settings/login-link
  paths. Seven wider-test failures had exposed their attempt to write the real
  host's read-only lane config; no credentials were read or changed.

Final runtime, delivery, reliability, coordinator, preflight, provider-health
and finalisation selection: **319 passed, 1 warning** (77.27s).
The **four disposable acceptance tests passed**, including disconnect, recreation
of the loop over durable state, single dispatch and rollback behavior. These
remain fixture evidence. API tests required a temporary test-runner-only 50ms
selector-wait cap because this sandbox cannot wake the asyncio selector through
its socket path; repository assertions were unchanged. Interrupted preliminary
runs are not counted as passes.

### Live acceptance ledger and exact remaining work

| Required evidence | Current conclusion / next qualifying event |
| --- | --- |
| Real queued delivery with owner acceptance, tests, independent verification and trace | Still owed. This activation genuinely dispatched the owning queued task under its lease, but this worker has not completed its owner acceptance, merge or deployment. A terminal worker result is not delivery. |
| Client disconnect and existing-service restart without duplication | Historical 2026-11-11 parked-run restart evidence above remains useful. No fresh write-in-flight systemd restart or real delivery after disconnect is proven here. Recheck after controlled deployment/service access. |
| Protected gate, stale approval metadata, quota isolation, GLM write refusal, stale HEAD/lease collision, correct host | Existing deterministic tests exercise governance boundaries. The full required live demonstration remains owed; do not promote fixture results to live evidence. |
| Stop/cost, interruptions, transport loss and no orphan processes | Disposable tests cover lifecycle boundaries. Runtime child accounting also needs acceptance: `estate_worker._execution_usage` currently counts the writer and finalize/push decision files, **not all tools/model calls inside the writer**. Those values cannot establish the required total-child 150-tool/12-paid-call ceilings. Recheck on authoritative child-usage enforcement/evidence; no unlimited activation is authorised. |
| Qualified independent V3 acceptance of this delta | Owed. No independent reviewer was invoked. The central router lacks a complete approved-economy reviewer selector; Claude's configured advisory alias is Sonnet, Codex's resolver selects premium implementations, and GLM-Flash's coordinator launcher is not by itself review/currency qualification. This sandbox also cannot write the authoritative dispatch DB. Do not use premium substitution or same-family self-approval. Recheck when the controller can admit an actually qualified Haiku/Terra/GLM-Flash review with scope/identity evidence. |
| Merge, deployment, service health/version, activation state and actual outcome | Owed for this delta and required to close the owning task. HTTP to `127.0.0.1:7001` is unavailable inside this sandbox; systemd bus access returns `Operation not permitted`. These are execution-environment constraints, not proof the service is down or a new human gate. Existing release/controller authority must perform the normal finalization/review/release path. |

This worker did not stop or renew the parent activation, change host policy,
copy credentials, install a harness, restart a service or modify task authority.
The existing backend observes this same execution; do not submit a duplicate
implementation while it is unresolved. No additional billable activation is
implied by returning a worker result.

Rollback for this delta: stop an active run through the existing controls before
a governed code rollback; revert this packet's eventual commit and deploy the
previous reviewed service revision through the normal release path. No schema
migration was added. Existing `owed_reviews` and ledger entries must be retained;
older code does not enforce the new `awaiting_verification` exclusion. Code
rollback does not make unchecked commits verified. Activation rollback remains
`POST /api/lazy-usage/stop` with the existing audit/cancellation/lease protections.

## Live acceptance recheck, 2026-11-30

**Acceptance remains open.** The deployed lab is running the reviewed runtime,
but its queue checkout is three commits behind `dev`. The owning plan's step 0
requires a matching deployed revision before live acceptance proceeds.

### Deployed revision and authority

- The lab unit `odysseus-aoteru-lab.service` uses the registered checkout on
  `deploy/dev-20261128` at `b87720ae6fc33c0b4be5c758a99e2bf0c1046884`. The checkout
  reflog records that revision at 2026-11-28 20:45:33 UTC. The unit journal records
  process `3356156` starting at 20:45:36 UTC, successful startup, and `/api/health`
  returning 200 at 20:49:23 UTC. The same process returned 200 for the activation
  and status requests on November 30.
- GitHub `dev` was `c324b77708c3dc771a5b2dfa1b756d9a003b70ff` at this check. The
  comparison shows three later commits and five changed owner queue cards,
  including three existing cards with new owner approval blocks. The lab and
  remote runtime files match. The queue difference matters to live selection.
  [GitHub comparison](https://github.com/tyecam1/odysseus/compare/b87720ae6fc33c0b4be5c758a99e2bf0c1046884...c324b77708c3dc771a5b2dfa1b756d9a003b70ff)
- GitHub and the deployed commit ancestry confirm #282, #283, and #285–#295
  merged to `dev` and are present on the lab. #284 remains open and proposes a
  separate usage-pool queue card. The November 28 Opus review approves the #295
  verification correction. The owner card records 10,969 passing lab tests on
  November 26. Those receipts cover the earlier code and test run. Independent
  V3 adjudication and owner acceptance for a completed live delivery remain due.
  [PR #284](https://github.com/tyecam1/odysseus/pull/284),
  [PR #295](https://github.com/tyecam1/odysseus/pull/295),
  [Independent review receipt](../../automation/review/agent-tasks/review-receipts/REVIEW-opus-4debts-20261128.md)
- The active registered initializer is `estate-queue-priority-execution@v2`.
  `aoteru preflight` was attempted and the executable was absent. The bundled
  client had no configured backend, loopback HTTP was unreachable from this
  worker, the registered tailnet HTTP and SSH hostname failed DNS resolution,
  and the systemd control bus returned `Operation not permitted`. The journal
  and a read-only query of the lab's durable state supplied the observations
  below. This is the already-admitted owning-task worker, with lease
  `01561f39-8f8f-4b53-a104-293ba7cfe7f3` bound to the worktree and deploy SHA.
  Evidence reconciliation uses `nondelegation_reason: final_acceptance`.

### Activation and delivery evidence

- `0e999131-6d31-4eb2-b476-47a1584bdd1a` ended at 2026-11-27 00:09:41 UTC as
  `budget_exhausted` (`max_repeat_failures`) after three `RepoNotClean` failures.
  Its terminal checkpoint calls for `fresh_activation`. A retained Codex usage
  entry lists 2026-11-27 04:38:30 UTC. The plan lists 21:13 GMT, and the actual
  weekly reset time remains unverified. A successful Codex launch in the
  November 30 activation began at 13:05:41 UTC and completed at 13:08:00 UTC.
  That is evidence of capacity for that call. Remaining Codex, Claude, and GLM
  capacity is unknown. The recent GLM
  outcome was an advisory success, and the latest recorded Claude provider
  outcome was `auth_failed`.
- The registered laptop's `POST /api/lazy-usage/start` returned 200 at
  2026-11-30 13:01:25 UTC, matching activation
  `a44c5389-1b0c-4033-b2d0-90ec7154ec27`. The lab selected the owning card for
  `codex-write` on `hz2-workstation`, with V3 review required, and started
  execution `28df000f-619b-47c6-873e-d172a3f8f8ff` at 13:08:47 UTC between
  laptop status requests at 13:06:34 and 13:11:35 UTC. This establishes backend
  progress between requests. A controlled laptop disconnect and a restart of
  this activation have yet to be demonstrated.
- This activation also admitted a write for Odysseus's system-one research
  decision-layer task (`57b5c0dd-cf38-4759-9b06-58e893104949`, `gpt-6.2-sol`).
  It exited successfully and released its lease. The recorded verification
  basis is `nothing_committed`. For the owning card, the current execution was
  still `running` at the recheck, and its inherited ledger row remained
  `unverified` with deterministic verification, independent review and owner
  acceptance owed. The ledger had 33 rows, including 16 `unverified`, one
  `delivered_pending_acceptance`, and zero shipped. There is no accepted task
  transition or completed delivery trace for this attempt. This worker did not attempt a second live admission: its lease was still held, and plan step 0 requires a matching queue revision.

### Live evidence and remaining acceptance gates

| Check | Observation and remaining evidence |
| --- | --- |
| Client independence and restart | The November 30 dispatch advanced between client requests. The [November 20 live record](2026-11-19-lazyusage-reliability-acceptance.md#live-findings-on-2026-11-20-activation-f4b6f653-first-successful-unattended-writes) records a detached writer surviving a service restart. For a qualifying delivery on the current revision, capture the explicit disconnect, the same run's checkpoint and execution IDs across restart, and pre/post ledger, mutation, tool and paid-call counts. |
| Protected gate and stale metadata | The live checkpoint skipped the PhD `branch-protection-main` card as `protected_handoff`. It retained the original ledger event at 2026-11-19 20:51:46 UTC with no execution ID. Stale `approval_required` metadata correction on the current revision still needs an event from the owning authority. |
| Provider isolation and lease fencing | The current run records lab `codex-write` admission and the observed lease. Historical Codex usage parking is recorded, but no same-run event here pairs Sol reviewer quota parking with independent work advancing. Live unqualified GLM write refusal, stale HEAD rejection, and a lease collision rejection still need their own recorded events. |
| Stop, interruptions and budgets | `0e999131` supplies live repeating-failure exhaustion evidence. The November 30 run showed 4 paid calls and 14 tool calls in its checkpoint. Its stored wall-clock cap is 604,800 seconds, whereas the owning contract specifies a four-hour initial default. An acceptance activation needs explicit matching limits and authoritative child accounting. Live stop, pause/resume, explicit cancellation, empty frontier, process/transport interruption and orphan checks remain to be tied to a controlled acceptance run. |
| Delivery and closeout | Recheck on a matching deployed queue revision and once the controller has reconciled the active execution and lease. Require a real low-risk WRITE-lane task, current preflight, an exact-head deterministic gate, a qualified independent V3 verdict, the owner's required acceptance and merge/deployment, and the controller's ledger-linked trace. The owning card remains `ready`. |

Checks behind this update: the pinned GitHub comparison (revision delta), read-only database queries of the run, execution and lease records, and `git diff --check` (formatting only). Service start, process and HTTP 200 observations come from the unit journal and checkout reflog (`journalctl -u odysseus-aoteru-lab.service _PID=3356156`, 2026-11-28 20:45-20:50 UTC and 2026-11-30 13:00-13:12 UTC) and are not reproduced here.

Rollback state at observation: the existing activation was still running with
its lease held. For an authorized activation rollback, use `am lazy stop RUN_ID`
and verify the terminal state and lease reconciliation. A code rollback would
use the normal release path and retain the durable ledger and review debt. This
recheck changed this evidence file only. The controller owns trace recording.

## Restart evidence recheck, 2026-12-16

The journal and ledger show **no recorded restart across a merged write** in
two of the three activations named by the December 9 NOT YET decision
(`ea747c19` and `f9653aa8`), within the observed journal window. For the third
(`b2551245`) the join names only the process that served the 13:57:09 resume
and gives no timestamp or process for the write's finalisation, so for that
activation the finding is limited to the observed resume and a restart before
finalisation is not excluded. The recheck ran
under `estate-queue-priority-execution@v2` with the canonical preflight, on an
in-memory copy of the read-only lab database. The bundled client had no
configured backend and loopback HTTP was unreachable from the worker.
Preflight confirmed the lab worker and controller retention
(`nondelegation_reason: final_acceptance`). The running execution
`10a98dfd-653b-4df7-adf1-cccbbf89f109` held the active worktree lease
`432eba5e-3561-4e43-ba6f-a2187cfa8d89` at `563db7db`. Fresh Codex dispatch
was unavailable while the launch outcome was pending. The lab checkout
reflog and journal place deployment of `563db7db` and service startup at
04:06:05 and 04:06:07 UTC on December 16.

### Journal and delivery ledger join

All times are UTC in 2026. In `journalctl -u odysseus-aoteru-lab.service`,
match each successful `POST /api/lazy-usage/start` and its server PID to the
`lazy_usage_runs` start and finish interval. Join the checkpoint ledger's
in-window delivery rows to `estate_executions` by execution ID, then match
the finalized SHA and the merge commit's `Aoteru-Execution` trailer. The
checkout reflog identifies the lab service revision at each process start.
The linked decision receipts record deterministic verification and
cross-family Opus review for the four merges.

| Activation and interval | Service process around the activation | Codex write execution and delivery |
| --- | --- | --- |
| `ea747c19-d410-4590-8f6e-fa0511393153` · Nov 28 21:06:07 to Nov 29 02:20:15 | PID `3356156` started Nov 28 20:45:36 on `b87720ae`. It shut down Dec 1 13:58:15, after the activation ended. | `4aa564f6-bcc3-498f-938e-ec479dbf70b0` finalized `b0769e72`, merged as `ad4b7f82`. `ca56dcd6-c016-4ebb-842c-e35e1a8aaa01` finalized `73f837ed`, merged as `96fbc089`. [#366](https://github.com/tyecam1/odysseus/pull/366#issuecomment-7500333909), [#367](https://github.com/tyecam1/odysseus/pull/367#issuecomment-7500191415) |
| `f9653aa8-76e9-4d85-ad71-24a464918e58` · Nov 30 13:17:32 to 13:41:22 | PID `3356156`, also between the Nov 28 start and Dec 1 shutdown. | `010f1554-061b-43b3-a22c-49ebe5aeff6e` finalized `84402945`, merged as `adab78e2`. [#364](https://github.com/tyecam1/odysseus/pull/364#issuecomment-7483278130) |
| `b2551245-6ca5-4ec2-8fed-6c75f48bfb96` · Dec 7 12:33:16 to 14:03:08 | PID `3914611` shut down at 12:31:44 and PID `4184716` started on `93f8d150` at 12:31:47, before activation. The 13:57:09 resume was served by PID `4184716`. | `910be686-55d2-4cc3-ae09-450c45453476` finalized `d98a6d2c`, merged as `f7c4d56c`. The separate sweep execution `825092ca-da52-4806-bd06-67233fa7576a` finalized `6e628b5b`, whose PRs closed unmerged. [#371](https://github.com/tyecam1/odysseus/pull/371#issuecomment-7483907647), [sweep disposition](../../automation/review/agent-tasks/done/2026-12-01-open-pr-reconciliation-sweep.agent-task.md) |

The Dec 1 replacement process started at 13:58:17 during activation
`5d540fd6-f8d1-4323-8e29-374ad617e31c`. Its recorded advisory attempt
`c06bd936` had already failed at 13:50:01. The later failed advisory
`b975f11d` was submitted at 14:06:03. That activation had no merged write
delivery and the records do not establish continuity of a single execution
across the restart. The three named runs retain terminal paid-call totals
of 5, 4 and 8 in table order. These totals supply no paired dispatch or
paid-call counts around a restart. Explicit client disconnect evidence for
a restart-surviving merged write is still owed.

### Governance and wall-clock authority

- The protected branch change remained a `protected_handoff` with no
  execution ID. The first two runs inherited the Nov 19 20:51:46 event.
  `b2551245` recorded it again on Dec 7 at 13:24:47, along with a second
  protected handoff at 13:24:53 that also had no execution ID.
- `b2551245` recorded `quota_parked` at 13:33:53 for Codex write
  `5656d761-7e58-4084-8ee9-3ea2f72fde21`, with a provider retry time of
  17:37 UTC. A GLM advisory completed in the same activation at 14:03:08
  and reached `awaiting_approval`. This demonstrates write-quota parking
  with independent advisory progress. The required Sol reviewer-quota
  event is still owed.
- The `b2551245` checkpoint retained five `repo_lease_held` skips and a
  `worktree_not_clean` recovery debt on the parked write at 13:33:53.
  A stale-HEAD or lease-collision admission rejection, unqualified GLM write
  refusal and correction of stale approval metadata still need live events.
- The ledger records `budget_exhausted` with `max_paid_calls` as the terminal
  reason for all three runs, with `fresh_activation` as the next action; the
  terminal counts are not tied here to each run's stored limit. The earlier repeat-failure
  exhaustion remains recorded on `0e999131`. The three named runs supply
  no terminal `stopped` evidence for the operator-stop gate.
- **The stored 604,800-second cap is the value merged under the owner's
  instruction to remove time limits.** The owning card records
  the original four-hour default. The November 26 owner instruction to remove
  deadlines and time limits is quoted in the description of merged PR #317,
  which implemented it by replacing the four-hour default with a finite
  seven-day backstop. The instruction does not name the seven-day value. This
  record treats the merge as changing the stored default, and the 14,400-second
  budget row and the November 30 "explicit matching limits" remark above as
  superseded for wall-clock time only; whether the value needs separate owner
  confirmation is left to the Opus decision. Provider admission, paid-call
  limits and the remaining guardrails still apply. [PR #317](https://github.com/tyecam1/odysseus/pull/317)

### Controlled restart request

The operator should restart `odysseus-aoteru-lab.service` **once**
during the next explicitly activated low-risk Odysseus write. Record the
client disconnect, service revision, journal stop and start, and snapshots
immediately before the restart and after recovery. Both snapshots must bind
the same run ID and in-flight execution ID and show unchanged dispatch and
paid-call counts. Compare ledger, mutation and tool-call records for
duplicates, then attach the required exact-head verification, independent
review and delivery evidence. The owning task remains `ready` under
NOT YET. This evidence update awaits the controller's Sol verification
and Opus decision.
