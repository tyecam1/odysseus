# Sonnet coordinator retake — what was kept, what was rejected (2026-11-28)

This is the fresh delivery for card `2026-11-16-lazyusage-sonnet-coordinator-lab`. The previous
delivery (commit `129540ec`, 2026-11-21) was REJECTED in independent review and never merged: it
deleted the `CLAUDE_CONFIG_DIR` stub (`disableAllHooks` settings write, credentials symlink, env
override) and its test, replacing a live-proven isolation control (hook canary NOT firing,
2026-11-18) with unevidenced `--safe-mode --restricted` flags while re-exposing the operator's real
user config.

**Kept unchanged from dev (the rejection boundary):** the stub construction, the credentials
symlink, the `CLAUDE_CONFIG_DIR` env on every claude-lane subprocess (auth attestation AND
inference), and dev's launcher contract. The stub stays the primary isolation control.

**Taken from the rejected delivery (the retake-worthy parts, verified by the independent review):**

- coordinator `_ordered`: advisory plan order is now a tie-break WITHIN equal (queue bucket, owner
  priority) — a model plan can no longer promote a task past a higher owner priority;
- coordinator `_meter_tokens`: the dispatch token reservation is reconciled — measured usage
  releases the estimate, a call that definitely did not execute releases it, anything else keeps it;
  the advisor lane (no reservation) keeps dev's conservative charging, a fragment booking at least
  the estimate;
- estate_router `execute_claude`: endpoint-override refusal (first-party Anthropic endpoint only),
  pre-inference auth attestation (`auth status` must attest a first-party claude.ai subscription;
  run under the stub env), a per-call deadline carried from the auth check through inference, and
  `--tools "" --disallowedTools "*"` as defence in depth ON TOP of the stub;
- config: `routine_lanes` prefers claude-sonnet, but the lane stays UNQUALIFIED for coordination
  until the host records the exact-5.5 + unattended permission/billing attestation in
  `config/estate.yaml` (`qualified_executors` must name `claude-sonnet`; plain `claude` covers the
  advisory lane only). The coordinator refuses a plan whose effective model is not attested 5.5 and
  never reuses a legacy Sonnet plan. Until then GLM-Flash / GLM serve as today: behaviour is
  unchanged on the live estate.

**Recorded behavioural divergence (Opus condition, 2026-11-28):** the GLM-Flash lane now maps to
executor `glm-flash`, which is NOT in the host's `qualified_executors` (only plain `glm` is, for the
standard GLM route). Routine coordinator turns therefore run **glm-standard, not glm-flash**, until
GLM-Flash's own qualification is recorded in governed config — the same fail-closed boundary as the
claude-sonnet lane (the `test_standard_glm_qualification_does_not_authorise_flash` test pins it).
This is deliberate and honest: dev's mapping let flash ride the standard lane's qualification, which
the qualification card explicitly rejects ("Flash requires its own qualification").

**Rejected parts NOT taken:** stub removal; the "host qualification is recorded" wording that
implied a coordination qualification exists; marking the lane qualified without evidence.

Tests: `tests/test_lazy_usage_coordinator.py` carries the new guards (owner-priority fence,
qualification boundaries, endpoint refusal, unattested-subscription refusal, legacy-plan non-replay,
token reservation); `tests/test_lazy_usage_delivery.py` / `test_lazy_usage_reliability.py` keep dev's
stub-isolation tests. Card acceptance (a live Sonnet-coordinated activation on the lab) remains
operator-gated until the qualification evidence exists.

## Lab acceptance recheck, 2026-11-30

PR [#345](https://github.com/tyecam1/odysseus/pull/345) merged as `75dbede4`,
with the same tree as retake `3de88559`. The admitted worktree and the lab's
`deploy/dev-20261128` checkout both pointed to `b87720ae`, which includes #345
and the controller evidence in [#346](https://github.com/tyecam1/odysseus/pull/346).
GitHub `dev` was `c324b777`, three commits ahead with queue-card changes only.
[Comparison](https://github.com/tyecam1/odysseus/compare/b87720ae6fc33c0b4be5c758a99e2bf0c1046884...c324b77708c3dc771a5b2dfa1b756d9a003b70ff)

The lab checkout reflog records deployment of `b87720ae` at 20:45:33 UTC on
28 November. The `odysseus-aoteru-lab.service` journal records application
startup at 20:45:36 UTC and HTTP 200 from `/api/health` at 20:49:23 UTC.
The same process served `/api/lazy-usage/status` with HTTP 200 on 30 November
at 13:32:41 UTC. Version evidence comes from the checkout and startup records.

The estate CLI was absent from PATH, its bundled client lacked backend
configuration, the lab loopback HTTP endpoint was unreachable, registered SSH
failed DNS resolution, and the systemd bus was inaccessible from the worker.
The canonical preflight function against the read-only lab ledger selected
deterministic checks on `hz2-workstation`. It refused a fresh Codex dispatch
while the current launch outcome was pending. The existing active lease
`494846c6-c8d4-4e0c-8550-117b5ecd1afe` bound this worktree to the owning task's
running `codex-write` execution `010f1554-061b-43b3-a22c-49ebe5aeff6e`.
`nondelegation_reason: final_acceptance`.
Current remaining subscription allowances are unknown for all three providers.

The live run ledger showed activation `f9653aa8-76e9-4d85-ad71-24a464918e58`
under `estate-queue-priority-execution@v2` observing that execution with
`glm-standard` and `glm-5.3` attested by the provider usage response. This is
live coordinator and owner-queue dispatch evidence. The earlier execution
`499e3f58-0dc1-4e15-963c-13ce94b43070` also completed and finalized
`d7771aba` with a clean scope check. That execution cleared the finalize-commit
stage. The ledger still carries verification and
independent-review debts for that worker commit, which preceded the merged
retake, and an owner-acceptance debt. The verification gate binds to the
exact worker commit. The [controller's Opus review
receipt](../../automation/review/agent-tasks/review-receipts/REVIEW-opus-sonnet-coordinator-retake-20261128.md)
covers the retake, with the meter follow-up and its condition recorded in #346.
The historical Sol recheck of persistence packet D remains unverified.
A controlled restart and disconnect demonstration during a live
Sonnet-coordinated activation remains owed.

### Deterministic verification

The initial selection reproduced two stop-path failures. Both tests installed
the fake worker on the client module while the runtime's stop path used an
imported worker function. Binding that function to the fake transport lets the
existing assertions exercise cancellation at budget exhaustion and capture a
real execution failure during a pending stop. Both passed in isolation.
The combined coordinator, delivery, reliability, runtime, advisor,
provider-usage, preflight and router suites passed **522 tests**. All **four**
disposable acceptance tests also passed. The in-process HTTP tests used a
50 ms selector-wait cap in the test runner for this sandbox's wakeup limit.
Live Sonnet activation is a separate acceptance gate.

### Route qualification

- **Sonnet 5.5 coordinator — no-go.** The lab registry qualifies `claude`
  for advisory use. The latest documented live Sonnet canary with provider
  attestation returned `claude-sonnet-5`. A historical checkpoint's
  `claude-sonnet-5-5` label lacks the attestation field. The latest Claude
  outcome on 29 November was `auth_failed`. The cooldown expired.
  Anthropic documents noninteractive use with its official CLI and
  distinguishes individual subscription use from a service routing users'
  requests. Lab qualification requires the account's effective model,
  institutional permission for unattended use, and billing authority.
  [Headless CLI](https://code.claude.com/docs/en/headless),
  [Anthropic authentication terms](https://code.claude.com/docs/en/legal-and-compliance),
  [Sonnet 5.5 release](https://www.anthropic.com/claude-sonnet-5-5).
- **Codex — qualified on lab for read and lease-bound write.** The production
  ledger records real write executions with effective `gpt-6.2-sol`.
  This readback covers the existing ChatGPT-authenticated worker path.
- **Z.AI — standard GLM read-only advisory was admitted and used live.**
  The live coordinator attests `glm-5.3`; authenticated catalogue currency
  and write qualification remain open. GLM-Flash separately returned
  `provider_unqualified`. Flash consultation and economical independent
  review require separate qualification.
- **Opus — historical backend advisory evidence, current availability
  unverified.** Run `c989e02b-1355-498a-b2ed-58b55054e2c9` recorded an advisor
  checkpoint with effective `claude-opus-5-5`. The two newer observed advisor
  attempts failed with rate limiting and authentication. Sonnet consultation
  still requires a qualified Opus route with current authentication. The lab
  registry lacks qualified Haiku and Terra reviewers.

### Protected handoff

The owning task remains open. The owner gate is evidence of an approved
unattended lab authentication and billing path for the unmodified CLI or an
explicitly authorised API route. The existing
[credential-refresh decision](../../automation/review/agent-tasks/ready/2026-11-26-claude-lane-credential-refresh-resilience.agent-task.md)
owns any credential-handling change. Recheck when this permission and a
working governed authentication path are available. Run one bounded, tool-free
lab canary and obtain independent evidence of effective Sonnet 5.5, first-party
identity, structured output, elapsed time, clean exit, and usage before
promoting `claude-sonnet` through governed configuration. Then exercise a
Sonnet-coordinated owner-queued delivery with a qualified worker, independent
verification, owner acceptance and the controller-owned trace. For rollback,
stop the activation through the existing controls. `ODYSSEUS_LAZY_USAGE_COORDINATOR=0`
disables the coordinator. The preceding deploy branch was
`deploy/dev-20261126r` at `6ee3d361`. Any service rollback remains subject to
the governed release path.
