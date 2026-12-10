# Lab GLM and GLM Flash execution evidence

**2026-12-10 status:** the card is `ready` with a `NOT YET` acceptance decision.
The lab registry admits standard `glm` for read-only advisory work. The
merged `glm-flash` route awaits its own host qualification. Both routes
still need authenticated model-currency evidence and live HTTP canaries.
See the [lab transport recheck](#2026-12-10-lab-transport-recheck).

Task: `2026-11-09-qualify-glm-and-glm-flash-on-lab-odysseus`.

## Reconciliation (read-only, 2026-11-09, lab `hz2-workstation`, `dev` at `6a67f639`)

- PR #38 (candidate GLM paid executor) is **closed unmerged**; PR #133 (commissioning and smoke-test gap record) is merged. Neither proves a live backend route.
- `src/` and `config/` contain no GLM paid-provider adapter or dispatch path; `config/models.yaml` mentions GLM only in a comment about an earlier local-model list. Codex remains the only qualified paid dispatch implementation, as the task states.
- The lab has a host-local launcher `~/.local/bin/claude-glm` (a Bourne shell script) which, by its own header, owns endpoint, model and credential setup. Its default model is `glm-5.3` (override variable `GLM_MODEL`). No separate Flash launcher exists on the lab and the launcher names no Flash model, so **Flash availability and entitlement are unverified**. No Flash model identity was assumed.
- Credential values were not inspected, printed or copied by this work; only non-credential lines of the launcher were read. The launcher itself may have read its stored credential when it ran.

## Launcher smoke test (standard GLM only)

Run on the lab with stdin supplied by a pipe, no terminal, 120 s timeout, exit status captured.

| Item | Result |
|---|---|
| Command | `printf 'Reply with exactly this string and nothing else: %s
' "$S" \| timeout 120 ~/.local/bin/claude-glm --print` on the lab, at about 2026-11-09 17:05 UTC (the sentinel epoch 1794241500 is the observed value) |
| Sentinel | `SENTINEL-1794241500-QX7` |
| Exit status | 0 |
| Response | `SENTINEL-1794241500-QX7`, identical to the sentinel |
| Model | the client reported `glm-5.3` in its stderr `unrecognized_model` notice; that notice does not attest which model served the response, and provider-side attestation was not obtained |
| Scope | launcher only; not an Odysseus backend test |

A launcher-only pass does not satisfy the task's acceptance, and it does not grant independent-review equivalence.

## Design decision (Sol `gpt-6-sol` read-only consultation, 2026-11-09)

Provider selection is an **explicit** `paid_provider: "glm"` field on `/api/estate/run`, validated against the paid-provider registry and host qualification. Omission keeps Codex. Unknown or unqualified providers are rejected; Flash is never inferred from a GLM request. No new router, queue, lease owner or credential store.

| Phase | Scope | Rollback |
|---|---|---|
| 1 | Explicit GLM **read-only advisory** only: `paid_provider` field in `RunTaskEnvelope.to_task()` and `DelegationPreflightUnit`; provider-aware `_resolve_paid_provider`, `_select_host`, `_dispatch_read_only`; `execute_glm` plus a dispatch-table entry; `glm-readonly` verb, readiness and inventory in `estate_worker.py`; `glm` health keyed separately in the existing `provider_outcome` records; registry entry in `config/models.yaml`; `glm` added to a host's `qualified_executors` only after a real backend proof. | remove host qualification and the registry route |
| 2 | Flash: discover entitlement and launcher; separate `glm-flash` key and adapter after its own proof; until then `provider_unqualified`, no substitution. | remove `glm-flash` qualification |
| 3 | Per-route write qualification under the existing lease, worktree, recovery and review gates (`execute_write_via_worker`, `_WRITE_KINDS`, `_validate_start`, `_run_spooled`). | remove that route's write qualification |
| 4 | Quota-only Codex-to-qualified-GLM failover; explicit `no_qualified_fallback` when none. | disable automatic failover |

Typed errors: `launcher_missing`, `entitlement_missing`, `auth_failed`, `quota_exhausted`, `rate_limited`, `transport_unreachable`, `timeout`, `model_mismatch`, `sandbox_failure`, worker or placement failure. Quota is classified from trusted failure evidence, never echoed prompt text. `--print` alone is not a read-only boundary; phase 1 must enforce one (for example the read-only tool allow-list) and test it.

Main risks to live Codex: GLM readiness displacing Codex in `_select_host`, an explicit request overriding the `code-strong` default, shared health keys, and any edit to `_execute_codex_with_sandbox` in phase 1 (left unchanged).

## Phase 1 live proof (read-only GLM, real router and worker path, in-process), 2026-11-10

Run on the lab (`hz2-workstation`) from a worktree that temporarily carried a one-line `qualified_executors` entry for `glm` (**that entry is not part of this change and no host is qualified**), with `DATABASE_URL` pointing at a throwaway SQLite file created for the run (no production database touched, application server not started). The request went through `estate_router.run_task` with the capability `code-strong`, `allow_paid_escalation` true and `paid_provider: "glm"`; route resolution, host qualification, the `glm-readonly` worker verb over the local transport and the restricted launcher (`--tools Read,Grep,Glob`, write and agent tools disallowed, `--strict-mcp-config`, `--bare`, `--disable-slash-commands`, `--no-session-persistence`) all ran for real. This is **not** an HTTP-level `/api/estate/run` call; that is a separate follow-up after deploy.

| Item | Observed |
|---|---|
| Prompt | one line asking for the exact string `GLM-PROOF-<epoch>` and nothing else (epoch 1794313697 in the final recorded run) |
| Response | exactly the sentinel (`sentinel_match: True`) |
| Route | `executor: glm`, `host: hz2-workstation`, alias `code-strong`; reason "local capability was insufficient; glm executed on hz2-workstation read-only" |
| Execution record | `provider: glm`, `host_id: hz2-workstation`, `exit_code: 0`, `ok: true`, `latency_ms` about 5,300, **`concrete_model: "glm-5.3"`, `model_unverified: false`**. The model is attested from the provider's own usage response (`modelUsage` in the launcher's JSON output must hold exactly one key starting with `glm-`; otherwise the call fails closed with `model_mismatch`). An earlier run before this change recorded `concrete_model: null`, `model_unverified: true`. **Currency is not attested** (`model_currency_attested: false`): the route proves which model answered, not that it is the newest GLM offered; `glm-5.3` is the newest the estate knows of |
| Backend trace | a decision row for the task (`executor: glm`, `escalation_reason: insufficient_capability`) and a `provider_outcome` row for `glm` with health `ok`, recorded separately from Codex |
| Provider health before the run | `unknown`, "no recorded outcome; initial attempt permitted", allowed |

Negative controls (same setup, nothing launched; no `claude-glm` process existed afterwards):
- `paid_provider: "glm"` with `mode: implementation` and a repository: refused, `error_code: provider_unqualified`, "provider 'glm' has no qualified write route", `executed: false`.
- `paid_provider: "nonesuch"`: refused, `error_code: unknown_provider`, `executed: false`.

Not shown and still open: a positive HTTP `/api/estate/run` run through a qualified route, a Codex-quota-to-GLM failover (phase 4, not implemented), any write route (phase 3), GLM Flash (phase 2), a provider-side assertion that the answering model is the newest offered, and a run through the restarted production service. 

## HTTP-level check after deploy (2026-11-10, production service restarted at `c3213368`)

Through the live `/api/estate/run` using the merged client (`am ask --capability code-strong --allow-paid --paid-provider <name>`), from the laptop:
- `--paid-provider glm`: `ok: false`, `executed: false`, `error_code: provider_unqualified`, "paid provider 'glm' is not qualified on 'hz2-workstation'"; the lab's `qualified_executors` are `deterministic, local, codex, codex-write`.
- `--paid-provider nonesuch`: `ok: false`, `executed: false`, `error_code: unknown_provider`.
- No `claude-glm` process existed on the lab afterwards; no GLM call was made. Health was 200 after the restart and no park lease was active. Rollback target for this deploy: `ab37d4c9`.

This is a **negative** HTTP proof (the explicit route is refused while no host is qualified). A positive HTTP proof remains blocked by the currency policy gate below.

## Qualification withheld: currency policy gate (precise blocker)

`docs/subscription-model-currency-policy.md` ("Other subscription execution paths") says other subscription CLIs such as GLM "must NOT be claimed compliant or silently routed under this policy until a tested provider-specific latest resolver, effective-version record and fail-closed guard exist." This change supplies the **effective-version record** (the model is attested from the provider usage response and the call fails closed on a mismatch) but **not a latest-model resolver**: nothing here can tell whether `glm-5.3` is the newest model the plan offers, and reading the provider's model list would need the launcher-owned credential, which Odysseus must not duplicate. Therefore `glm` is deliberately **not** added to any host's `qualified_executors`; an explicit GLM request is refused with `provider_unqualified` on every host, and Codex routing is unchanged.

To unblock: either (a) a tested provider-specific latest resolver (for example a launcher-owned `--list-models` or an approved read of the provider's model list under the launcher's credential) with a fail-closed guard, or (b) an owner decision, recorded in the currency policy, that an explicit, advisory-only, effective-model-attested GLM route may be qualified without a latest resolver, labelled as such. Once either exists, the one-line registry change, an HTTP-level `/api/estate/run` canary and a recorded rollback (revert the entry and restart `odysseus-aoteru-lab.service`) complete phase 1.

## Open, in order

1. Flash: find a genuine entitlement and concrete model identity, or record the precise blocker. Any credential or account action belongs to the operator and is not attempted here.
2. Add the smallest provider adapter to the central paid-provider registry and `/api/estate/run`, with typed per-provider quota and auth errors, no overlapping launches and no silent substitution.
3. Real `/api/estate/run` bounded runs for each qualified route; one separately authorised write-mode run per route under the existing lease and worktree rules; Codex-quota-to-qualified-GLM routing test; deployment, rollback and independent verification.

## Rollback

For the reconciliation and smoke-test steps nothing was changed. For the code in #261 and this change: revert the merge and, if deployed, restart `odysseus-aoteru-lab.service`; since no host lists `glm` in `qualified_executors`, an explicit GLM request is refused with `provider_unqualified` and no GLM process can be launched through the backend.

## 2026-11-21 continuation under `estate-queue-priority-execution@v2`

The owning card remains **ready and unfinished**. GitHub's authenticated
comparison confirmed that the admitted checkout `7f42dc506b40` matched `dev`.
The lab checkout on disk also pointed at that revision. `hostname` matched
`hz2-workstation`'s registered Linux hostname. The read-only lab database query
confirmed the running `codex-write` execution
`5e6d932e-5ee8-4849-a730-c327f28bbd71`, its active lease
`0f4bc921-5db8-470c-98f0-be5958cccf24`, and this isolated worktree. The
provider launch reservation belonged to that execution. Subscription capacity
and reset times remain unknown for Codex, Claude and GLM. The latest completed
GLM and Claude records indicated success on 2026-11-19 and 2026-11-20 respectively.

The bundled client had no backend configuration, the loopback API connection
failed, and the registered tailnet HTTP and SSH hostname did not resolve in this
worker. Creating an IPv4 socket returned `EPERM`. Systemd state queries also
returned `Operation not permitted`. The canonical Python preflight was run with
a temporary database containing only the relevant lease and provider-outcome
records. It confirmed the active write authority and recommended deterministic
checks on `hz2-workstation`. It refused a second Codex launch with `unknown`
because the running launch had no recorded outcome yet. The existing provider
registry returned `unknown_provider` for `glm-flash`. Reconciliation was retained
with `nondelegation_reason: final_acceptance`.

### Candidate and verification

- Reconciled the closed [PR #38](https://github.com/tyecam1/odysseus/pull/38)
  candidate with `dev`. Its launcher's credential boundary and piped input
  still apply. Its candidate bypass, in-process write path and inferred model
  label do not satisfy the current authority or evidence requirements.
  [PR #130](https://github.com/tyecam1/odysseus/pull/130) supplies the quota
  policy and [PR #133](https://github.com/tyecam1/odysseus/pull/133) supplies
  commissioning history. [The coordinator evidence](2026-11-16-lazyusage-sonnet-coordinator-lab.md)
  records the existing advisory qualification and historical live Flash call.
- Reused the runtime and adapter-test delta from the previous unmerged owning
  execution at local commit `171b5a3a`. GitHub's comparison for that commit
  returned 404. The coordinator test fixture change in that commit was already
  present in `dev`. The updated candidate gives Flash its own explicit
  dispatch and worker qualification check, with GLM and Flash sharing one
  account reservation and cooldown. It checks the answering model family and
  returns available token counts. It preserves distinct errors for worker
  transport, launcher readiness and provider quota, auth or rate limits.
  Codex is the default and both GLM routes refuse implementation mode.
- Both host-local launcher files were executable with mode `0700`. The
  [Z.AI Coding Plan overview](https://docs.z.ai/devpack/overview) documents
  GLM-5.3 and GLM-5.3-Flash and upstream model remapping. Account-specific
  entitlement and the current answering model require authenticated lab
  evidence. The launcher files were not invoked after the socket probe
  established that this worker could not reach Z.AI. No account action is
  established as necessary.
- Disposable HTTP tests exercise exact multiline stdin and response, route,
  model, exit status, host and available usage for both variants through the
  FastAPI envelope, router, worker verb and fixture launchers. The worker
  attestation and host qualification in those tests are fixtures. The real
  socket round-trip test failed at socket creation with `EPERM` and remains
  owed on the governed lab route. The rest of the targeted regression
  selection passed with 472 tests. The HTTP tests used a bounded selector
  wait to work around sandbox socket wakeups. Both HTTP cases passed again
  after adding assertions on the persisted route, model, host and shared
  account outcome. `git diff --check` passed.

### Owner acceptance and rollback

The next recheck is when the owning controller can reach the authenticated lab
service and dispatch a qualified verifier. Verify both current model families
against an authenticated, launcher-owned catalogue and enforce the resulting
currency gate. Then prove the exact launcher and `/api/estate/run` canaries for
each route. Separately authorised write canaries, quota-only failover to
qualified standard GLM, V3 independent verification, merge, restart and
post-restart production checks remain open. Keep the owner card in `ready`
until the acceptance evidence is complete.

The candidate was prepared in the admitted worktree. If rejected before merge,
discard it through the owning controller's finalization path. If merged and
deployed, revert its merge through the owner and restart the existing supervised
service under the release authority. Check health, Codex-default dispatch,
explicit Flash refusal and lease/lifecycle state against the known-good
deployment. Independent confirmation of this rollback is still owed.

Prompt application `2026-11-21-lab-glm-route-continuation` records this partial
result. Its application trace and evolution event are prepared for append by
the Odysseus prompt-register owner because `evals/**` is outside the card's
write paths. This application exposed a worker transport restriction and left
the registered prompt version unchanged.

## 2026-11-30 acceptance recheck

The admitted worktree and the lab checkout on disk both pointed to
`b87720ae6fc3`. GitHub `dev` at `c324b77708c3` was three commits ahead, all
queue-card changes. PR #38 closed unmerged. The existing adapters preserve
its launcher-owned authentication and piped input, and use the estate worker
and provider-response model attribution. PR #297 merged both the explicit
Flash route and shared account admission. PR #301 corrected partial token
accounting. Codex remains the configured default. The central run path still
owes currency enforcement and quota-only fallback to qualified standard GLM.
[GitHub comparison](https://github.com/tyecam1/odysseus/compare/b87720ae6fc33c0b4be5c758a99e2bf0c1046884...c324b77708c3dc771a5b2dfa1b756d9a003b70ff)
[PR #38](https://github.com/tyecam1/odysseus/pull/38)
[PR #297](https://github.com/tyecam1/odysseus/pull/297)
[PR #301](https://github.com/tyecam1/odysseus/pull/301)

- The Linux hostname matched `hz2-workstation`. The `aoteru` command was
  absent from PATH and the bundled client had no backend configuration.
  Loopback HTTP failed to connect, registered tailnet SSH failed to resolve,
  and an IPv4 socket probe and systemd bus query returned `EPERM`. These
  results establish the session's transport limit. Deployed service health
  and current entitlement remain unverified.
- The canonical preflight ran with a temporary database seeded from the
  read-only lab ledger. It recommended deterministic checks on the lab host,
  and the existing active lease `c62223a2-bf83-41d1-965d-96e38ccbc18a`
  matched this worktree and running `codex-write` execution
  `2fe351ec-a841-4da8-be55-1fb762d2544f`. Codex's in-flight launch reservation
  refused a second dispatch. The latest shared GLM account outcome was
  `ok`. The last Claude outcome was `auth_failed` with an expired cooldown.
  Remaining subscription capacity and authoritative reset times were unknown
  for all three providers. The controller retained acceptance reconciliation
  with `nondelegation_reason: final_acceptance`.
- The local worker health verb found both executable launchers. Preflight
  admitted standard GLM for advisory and returned `provider_unqualified` for
  Flash. The latest standard decision with an attested lab host was
  `aa8688bf-4d03-4def-b5d4-aa618fc08c9a` (`glm-5.3`, 2026-11-21).
  The ledger had no explicit `glm-flash` route result. Z.AI lists GLM-5.4
  and GLM-5.3-Flash on the public Coding Plan catalogue. The authenticated
  catalogue and effective selection must be checked on the lab account
  before promotion. [Z.AI Coding Plan](https://docs.z.ai/devpack/overview)

The focused adapter and usage-metering selection passed 114 tests. Its
in-process HTTP tests used fixture launchers and a bounded selector wait for
the sandbox's socket wakeup. The broader regression selection had 569 passes
and three failures. The Ollama transport fixture failed at TCP socket
creation with `EPERM`. Two `test_lazy_usage_reliability.py` stop-path cases
also failed in an isolated rerun on the unchanged runtime: budget
cancellation remained `stopping` and failure during operator stop was
missing its terminal ledger entry. The broader regression gate remains open.

The existing conditional independent review covers the merged #297 increment
with #301. The V3 acceptance review remains owed when there is new runtime
evidence or a qualification change. Flash remains unqualified, and the estate
registry exposes neither Haiku nor Terra as a qualified reviewer.
[Controller review receipt](../../automation/review/agent-tasks/review-receipts/REVIEW-opus-4debts-20261128.md)

`protected_handoff` remains with the Odysseus owner. Recheck when a governed
execution can reach the existing authenticated lab API and launcher transport.
Verify provider-attested currency and capture separate exact-input launcher
and deployed HTTP canaries. Preflight admitted standard GLM for advisory work only and returned `provider_unqualified` for Flash. Refusal of implementation mode was not exercised against the deployed API in this session. Any future write canaries require separate authority and the existing
lease and worktree lifecycle. Quota-only failover, owner acceptance and
post-restart checks remain open. For rollback, record the live baseline
before activation and verify restoration of service health, Codex default
dispatch, GLM admission, and lease state after the authorised restart.
The observed transport failure establishes no required account action.

## 2026-12-10 lab transport recheck

This recheck covers the next step in `opus-acceptance-glm-20261209` under
`estate-queue-priority-execution@v2`. The worktree, lab deployment checkout,
and GitHub `dev` matched `fd9229749549c25effe16eb0c6376a60cb7bf845`.
The checkout revision establishes which files were on disk. Deployed API
health could not be confirmed. [GitHub comparison](https://github.com/tyecam1/odysseus/compare/fd9229749549c25effe16eb0c6376a60cb7bf845...dev)

- The `aoteru` CLI was absent from `PATH` (exit `127`), and the bundled
  preflight client had no backend configuration. The loopback health probe
  failed to connect (`curl` exit `7`). The registered tailnet HTTP and SSH
  probes failed to resolve the lab hostname. Direct IPv4 and IPv6 socket
  creation returned `EPERM`. The user service bus was also inaccessible.
- At 15:32 UTC the read-only estate ledger showed the active lease
  `812fc381-a187-4812-ac19-1adc4bf6c32c` for this worktree and its running
  `codex-write` execution `098b13e5-852f-4f37-a27b-9f597e8e606e` on
  `hz2-workstation`. Local preflight used an in-memory snapshot of the
  lease and recent provider outcomes, with read-only launcher health probes.
  It recommended deterministic checks on the lab, admitted standard `glm`
  for advisory work, and returned `provider_unqualified` for `glm-flash`.
  Preflight ruled out a second Codex dispatch under the recorded lease. The last
  Claude outcome was `auth_failed` with an expired cooldown, and the last
  shared GLM outcome was `ok`. Subscription capacity and reset times remain
  unknown for all three providers.
- Both launchers were executable. Static inspection found no catalogue
  interface in either wrapper. The last attested standard GLM route in the
  ledger was `a75b3495-db33-4034-9ca2-eefd545dc849` on 2026-12-07, with
  `concrete_model: glm-5.3`. The ledger contained no attested Flash route.

| Route | Authenticated catalogue | Launcher sentinel | `/api/estate/run` canary | Exit status and verified model for this recheck |
|---|---|---|---|---|
| `glm` | Unavailable | Pending | Pending | Unavailable |
| `glm-flash` | Unavailable | Pending | Pending | Unavailable |

The session could reach the lab files and ledger. A governed lab dispatch
still needs working transport to the authenticated provider and estate API.
Recheck when that route is available. The local preflight leaves the Flash
admission gate in place, so a positive Flash HTTP canary also requires an
authorised canary environment. The read-only qualification PR remains gated
on both exact-input canaries and authenticated currency evidence. The owning
Odysseus controller retains acceptance reconciliation
(`nondelegation_reason: final_acceptance`) and the Sol verification and Opus
decision on any new qualification evidence.

## Controller canary recheck (2026-12-10)

The lab writer's sandbox has no transport (executions 2fe351ec and 098b13e5), so the controller ran the canaries outside the card dispatch, as the Opus decision on #402 directed (`nondelegation_reason: final_acceptance`).

- **Preflight** (`am preflight`, decision `285d288a`): `controller_retained`, accepted for `final_acceptance`. The lab host's `qualified_executors` are `deterministic`, `local`, `codex`, `codex-write`, `glm` and `claude`; `glm-flash` is not among them.
- **Authenticated catalogue:** this recheck did not test one. The writer's static inspection recorded above (execution 098b13e5) found no catalogue interface in either wrapper. The currency gate stays open.
- **Launcher sentinels** (exact input, `--print --output-format json`, 120 s timeout, on the lab; only the launchers were invoked, and no launcher source, environment or key file was read):

| Launcher | Model override | Exit | Exact match | Model reported in the response (`modelUsage`) |
|---|---|---|---|---|
| `claude-glm` | none (default) | 0 | yes | `glm-5.3` |
| `claude-glm` | `GLM_MODEL=glm-5.4` | 0 | yes | `glm-5.3` |
| `claude-glm-flash` | none (default) | 0 | yes | `glm-5.3-flash` |
| `claude-glm-flash` | `GLM_MODEL=glm-5.3-flash` | 0 | yes | `glm-5.3-flash` |

- The `glm-5.4` override was not honoured: the response still reported `glm-5.3`. `glm-5.4` is therefore not attested through this launcher. Moving the launcher default is a lab-host step for the controller, not this card, and the currency gate stays open.
- **Estate canary, standard GLM** (`am ask --capability code-strong --allow-paid --paid-provider glm`, exact-input sentinel): `ok: true`, `executor: glm`, lab host, `exit_code: 0`, exact match, `concrete_model: glm-5.3`, `model_unverified: false`.
- **Estate canary, Flash:** not run. A positive `/api/estate/run` Flash canary needs `glm-flash` in the lab's `qualified_executors` first. After the config PR merges and deploys, the controller runs `--paid-provider glm-flash` and reverts if it fails.

## Flash lab registry change

The `opus-decision-glm-20261210` next step adds `glm-flash` to
the lab host for explicit read-only mechanical work.
[Owning task decision](../../automation/review/agent-tasks/ready/2026-11-09-qualify-glm-and-glm-flash-on-lab-odysseus.agent-task.md)

Both controller `claude-glm-flash` launcher runs (default and explicit Flash
override) matched the exact sentinel, exited with code `0`, and reported
`glm-5.3-flash` in `modelUsage`. The successful estate canary in that record
exercised standard `glm`. [Controller canary recheck](#controller-canary-recheck-2026-12-10)

This change merges only through the decision chain (deterministic checks, Sol, then the Opus decision). The controller
owns the Flash `/api/estate/run` canary after deployment. The currency gate
and owning task acceptance remain open. Write mode and Codex quota failover
remain outside this change.

If the deployed Flash canary fails, revert the `glm-flash` entry in the lab's
`qualified_executors` and restart `odysseus-aoteru-lab.service` through the
existing deployment path. Repeat the explicit Flash `/api/estate/run` request
and confirm `error_code: provider_unqualified` and `executed: false`.
