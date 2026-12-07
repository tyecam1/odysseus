---
title: Aoteru model-host routing contract
status: target-contract
owner: odysseus
as_of: 2026-08-20
scope: host placement, model routing, token economy, verification, continuous improvement
---

# Aoteru model-host routing contract

## Aim

Provide one central, provider-neutral routing authority for Aoteru so the user can speak to one persistent conversational front end while Odysseus selects the cheapest adequate execution route across deterministic tools, local models, Codex models and Claude models, on the correct worker host, with explicit verification and bounded escalation.

The contract must optimise quality, token/quota efficiency, latency and locality without fragmenting authority across skills, repositories, hosts or model-specific wrappers.

Target path:

```text
user -> Aoteru conversational front end -> Odysseus task envelope
     -> authority/repo -> eligible host -> cheapest adequate mechanism/model
     -> deterministic verification -> bounded escalation/independent review
     -> compact result -> Aoteru response
```

The conversational model owns intent and communication. Odysseus owns routing. Workers are disposable execution resources.

## Invariants

1. One central routing authority in Odysseus. No repo, skill, MCP or worker may create a competing model-selection or host-selection policy.
2. Resolve authority/repository before execution host; resolve execution host before model.
3. Deterministic software precedes model inference whenever adequate.
4. Adequate local inference precedes paid inference when measured quality meets the task quality floor.
5. Local-first is not local-at-any-cost: paid escalation is required when the local route does not meet the quality or verification requirement.
6. Routing uses stable capability aliases and live measurements, not permanent vendor/model rankings in business logic.
7. Home and lab are first-class worker targets. Current unavailability must not be hard-coded into architecture.
8. Today, lab is the only verified/available worker. Home remains registered but ineligible until live evidence sets verified, healthy and reachable true.
9. The laptop/interface is the human control surface, not a normal execution worker.
10. Repo mutation requires the existing Odysseus parking/lease authority. Routing never widens write authority.
11. Workers receive bounded task/evidence pointers, not whole conversational transcripts or duplicated repository context.
12. Verification is deterministic first, then independent-model review only when required.
13. Escalation is evidence-triggered, not based on vague difficulty judgments.
14. No swarm by default. One worker owns each task unit; parallelism is justified only by independent evidence gathering or deliberately independent verification.
15. Routing telemetry may improve future choices but cannot silently weaken permissions, domain gates, quality floors or verification requirements.
16. Subscription model versions are not economic routing knobs; when a subscription lane is chosen, resolve the newest eligible premium model at dispatch and allow only reasoning effort to vary. Fail closed on missing freshness/eligibility evidence. See `docs/subscription-model-currency-policy.md`.

## Human-facing default

The normal laptop Claude harness should present Aoteru through a strong, efficient conversational model. The current preferred role is Claude Sonnet-class inference at a moderate effort setting, but this is a role rather than a permanent model pin.

Aoteru should normally submit work to Odysseus instead of executing heavy repo/research work in the conversational context merely because the front-end model can do it.

## Host model

```yaml
# config/estate.yaml
hosts:
  interface:
    role: controller
    identity_verified: true
    # No worker block: controllers are never execution workers.

  lab:
    role: worker
    identity_verified: true
    worker:
      enabled: true
      transport: local
      qualified_executors: [deterministic, local, codex, codex-write]

  home:
    role: worker
    identity_verified: true
    worker:
      enabled: false
      transport: ssh
      qualified_executors: []

# config/models.yaml
capabilities:
  - alias: local-fast
    binding: qwen3:8b
    qualified_hosts:
      hz2-workstation:
        evidence: docs/aoteru-lm4-production-canary-evidence.md
        # binding: optional host-specific override
```

Host identity, worker enablement, executor qualification, alias qualification
and live state are separate claims. `identity_verified` records a governed
identity check and grants no eligibility on its own. `worker.enabled` is the
operator's governed permission to route to the host, while
`worker.qualified_executors` records the evidence-backed executor set. Each
model alias independently names its `qualified_hosts`; an optional host-local
`binding` overrides the alias default.

An eligible host has role `lab` or `home`, verified identity, an enabled
worker and a healthy live worker response. An executable route additionally
requires its executor to be qualified and live, every requested alias to be
qualified and physically present on that host, any requested repository to
resolve there, and no conflicting live lease. Health, inventory and repository
availability are runtime observations, never inferred from old documentation.
During migration, legacy `verified` is identity evidence only when
`identity_verified` is absent; it never implies `worker.enabled`.

## Routing dimensions

Every model-required task resolves both:

```text
WHERE?                         WHAT?
verified worker host           deterministic mechanism
                               local-fast
                               local-strong
                               Luna-class
                               Haiku-class
                               Terra-class
                               Sonnet-class
                               Sol-class
                               Opus-class
```

A route is therefore an execution tuple, not only a model name:

```yaml
route:
  host: lab
  executor: local | codex | claude | deterministic
  model_alias: local-fast | local-strong | code-fast | code-strong | reasoning-strong | null
  concrete_model: resolved_from_live_registry
```

## Default economic ladder

Use only as a seed policy; P7/live benchmark evidence overrides it.

```text
0 deterministic software
1 local-fast
2 local-strong
3 Luna/Haiku class
4 Terra/Sonnet class
5 Sol class
6 Opus class
```

Luna and Haiku largely occupy cheap scout/verification roles. Prefer the provider already native to the active workflow unless cross-provider independence is required.

Terra-class inference is normally the routine implementation worker. Sonnet-class inference is normally the Aoteru conversational foreman and can perform orchestration/reasoning when justified.

Sol-class inference is the normal expensive escalation for difficult engineering, debugging, scientific reasoning and deep review. Opus-class inference is reserved for frontier ambiguity, long-horizon architecture/synthesis, high-consequence arbitration or independent review where its measured advantage justifies the quota cost.

## Standing review-model budget preference (operator, 2026-11-10)

Applies to independent code/PR reviews, review passes, ultrareview component
checks, and repeated review/test feedback across `tyecam1/odysseus`,
`tyecam1/misumi`, and `tyecam1/obsidian-PhD`. It changes **review model
selection only**, not implementer selection, verification floors, independent
review requirements, merge permission, or canonical PhD evidence authority.

- Approved review pool: **Claude Haiku 5.5**, **Codex Terra 6.1**, and
  **GLM-Flash** (provider-qualified/current available Flash variant). Choose
  the *cheapest adequate qualified* route by task complexity, live provider
  health, quota and measured reliability, not a fixed per-repository model.
  Haiku/GLM-Flash should take bounded routine and parallel independent review;
  Terra can take more demanding integration/logic review when qualified.
- Run deterministic diff, tests, lint, type/schema and source checks before
  model inference. Narrow review to changed files and new evidence since the
  last accepted review. Reuse still-valid prior findings; do not repeatedly
  review an unchanged HEAD merely because a review slot exists.
- **No automatic Sol, Opus, Fable or comparable premium-model review.** A
  necessary premium reviewer is an explicit *per-review* operator exception
  with reason, context bound, estimated quota impact and retained verification
  requirements. If none of the approved models is eligible, fail closed for
  that model review, record the review debt and continue separate eligible work.
  Never substitute a premium model silently.
- Respect qualification, account-specific model availability, subscription
  currency and cross-provider independence. The operator-authorised review
  role exception to the premium-only subscription rule is specified in
  `docs/subscription-model-currency-policy.md`. Resolve exact model/version
  at dispatch with evidence; no fake qualification, stale pin or downgrade.
- Record reviewer identity, examined commit/HEAD, changed scope, result,
  actionable findings, costs or quota observed, and reasons for any exception.
  No reduction in safety/ethics/research/merge gates or independent verification.

**Implementation status:** standing review-selection policy recorded in Git;
not evidence of runtime enforcement. Current `src/estate_router.py` / paid
provider dispatch does not yet expose a fully qualified, budget-aware selector
for all three requested review models. Changes to routing code, provider adapters
and tests must be verified and deployed before claiming an automatic default.

## Model aliases

Business logic must target capability aliases rather than concrete model brands:

```yaml
aliases:
  local-fast:
    purpose: cheap extraction, classification, reconnaissance

  local-strong:
    purpose: strongest adequate local reasoning/implementation

  code-fast:
    purpose: routine code work

  code-strong:
    purpose: difficult code work

  reasoning-strong:
    purpose: difficult analysis/research/architecture

  vision:
    purpose: multimodal work

  embedding:
    purpose: derived semantic indexing

  reranker:
    purpose: retrieval ranking
```

Concrete mappings come from live host inventory plus benchmark results.

## Canonical task envelope

```yaml
task:
  id:
  objective:
  task_class:
  domain:
  repo:

  authority:
  read_scope:
  write_scope:

  complexity: trivial | routine | hard | frontier
  consequence: low | medium | high
  autonomy: read | propose | write

  requirements:
    capabilities: []
    context_tokens:
    data_locality:
    hardware: []

  placement:
    requested_host: auto
    eligible_hosts: []
    parked_host:
    fallback_allowed: true

  routing:
    quality_floor:
    local_first: true
    paid_allowed: true
    cross_provider_required: false

  budget:
    max_worker_calls:
    max_paid_calls:
    max_frontier_calls:
    max_context_tokens:
    latency_priority:

  verification:
    deterministic: []
    independent_model_required: false

  context:
    source_pointers: []
    memory_pointers: []

  initialising_prompt:
    prompt_id: null
    version: null
    application_id: null
```

## Eligibility and scoring

Host eligibility is a hard filter:

```text
reachable
healthy
repo/service available
parking/write authority available when needed
required tools/hardware available
data policy permits execution there
```

Model/mechanism eligibility is a second hard filter:

```text
capability match
quality benchmark at or above task floor
context capacity sufficient
provider/runtime available
quota/budget permits route
```

Only eligible routes are scored. The implementation may evolve the exact formula, but it must prefer demonstrated success and adequate local execution while accounting for resource cost:

```text
score =
    measured_quality
  + locality/determinism benefit
  - expected paid-token/quota cost
  - latency penalty
  - host-load penalty
  - observed escalation/retry risk
```

No score may override a hard authority, security or quality constraint.

## Escalation contract

Escalate only on recorded evidence such as:

```text
deterministic_gate_failed
worker_failed
insufficient_capability
confidence_below_threshold
unresolved_ambiguity
conflicting_evidence
context_limit
quality_floor_not_met
```

Normal pattern:

```text
cheap adequate worker -> deterministic checks -> done
                                      |
                                      +-> evidence-triggered stronger worker
```

Do not pre-emptively send the same context to multiple expensive models.

Prepared Sol items attach only in `estate_router.run_task`'s paid advisory
branch, after eligibility checks and before `_dispatch_read_only`. One bounded
request stays within one repository, parent scope and selected route; the pure
compiler plans with zero wait. Batching is inert until a calibrated, versioned
`Policy` and authoritative preparation snapshots and compatibility certificates
are supplied by a trusted Python caller (`packet_authority`), never by the HTTP
envelope. Otherwise items run singly or require preparation. The router persists
the namespaced `sol_packet` JSON suffix on the existing escalation reason before
dispatch and retains it through terminal updates. Group records include the
count of recorded item IDs and, for admitted batches, the estimated net reuse
in tokens after wrapper overhead. The estimate describes admission even if
dispatch subsequently fails. Parsed verdicts are advisory. Independent
verification remains pending and acceptance remains blocked.

Advisory call telemetry (first slice) uses a final ` |call=` JSON suffix in
`routing_decisions.escalation_reason`, retaining the reason prefix and other
namespaces, including ` | sol_packet=`. Version `v:1` carries caller-supplied
`subject`, `head_sha`, `function`, UTC ISO `started_at`, and boolean `launched`; unknown or
invalid identifiers are null. Subjects are ASCII, at most 160 characters:
`[a-z0-9][a-z0-9._-]*:kind:[A-Za-z0-9][A-Za-z0-9_-]*`, using registry repo
slugs and numeric/datable work-item IDs; kinds are `pr`, `issue`, `task`,
`work-item`, `decision`, `packet`, `review`, or `commit`. No branch/HEAD inference
is permitted. Heads must be full 40- or 64-character lowercase hex. The entire
suffix is bounded to 512 bytes. Only a successful central `Popen` supplies a
launch timestamp and unique `launch_id`; refusals, transport failures and reused
results have `launched:false` and no start timestamp. A packet's first attempt
uses its routing row; additional attempts retain separate snapshots in the same
existing log, so multiple launches cannot overwrite one another. Recording is
best effort and fail-open; a lost worker response or telemetry failure can leave
an unobserved call. This covers only `run_task`'s paid read-only advisory branch,
including packet launches. Worker-protocol execute remains deferred; polling
creates no call record. There is no schema change or new authority.

The write lane records **admitted submissions** once, synchronously with
EstateExecution creation, using the same validated caller subject/head/function and
`v:1`, UTC submission time in `started_at`, `submitted:true`, and `execution_id`.
Admission refusals and in-flight reuse write nothing. Recording is fail-open;
a submitted execution that never starts is a possible overcount. Join
`execution_id` to EstateExecution and filter its state when actual starts matter;
`admission_head_sha` is never used as caller head. The query counts observed
advisory launches or admitted submissions by subject and unchanged head:

```sql
WITH suffixes AS (
  SELECT id, substr(escalation_reason, instr(escalation_reason, '|call=') + 6) AS j
  FROM routing_decisions WHERE instr(escalation_reason, '|call=') > 0
), calls AS (
  SELECT id, json_extract(j, '$.subject') AS subject,
         json_extract(j, '$.head_sha') AS head_sha,
         json_extract(j, '$.started_at') AS started_at
  FROM suffixes WHERE json_valid(j) AND json_extract(j, '$.v') = 1
    AND (json_extract(j, '$.launched') = 1 OR json_extract(j, '$.submitted') = 1)
    AND json_extract(j, '$.subject') IS NOT NULL
), ordered AS (
  SELECT *, lag(head_sha) OVER (PARTITION BY subject ORDER BY started_at, id) AS previous_head
  FROM calls
)
SELECT subject, count(*) AS calls,
       sum(CASE WHEN head_sha = previous_head THEN 1 ELSE 0 END) AS unchanged_head_calls
FROM ordered GROUP BY subject;
```

The function vocabulary is a candidate pending definition: `feat`, `fix`, `docs`, `test`, `ci`, `refactor`, `chore`, `research`, or `ops`, optionally followed by `([a-z0-9][a-z0-9._-]{0,31})`, with a maximum of 48 ASCII characters.
Calls per function (including null for absent or invalid tags):

```sql
WITH suffixes AS (
  SELECT substr(escalation_reason, instr(escalation_reason, '|call=') + 6) AS j
  FROM routing_decisions WHERE instr(escalation_reason, '|call=') > 0
)
SELECT json_extract(j,'$.function') AS function, count(*) AS calls
FROM suffixes WHERE json_valid(j) AND json_extract(j, '$.v') = 1
  AND (json_extract(j, '$.launched') = 1 OR json_extract(j, '$.submitted') = 1)
GROUP BY json_extract(j,'$.function');
```

## Independent verification

Prefer deterministic checks first: tests, schemas, lint/type checks, git diff checks, source/claim checks and domain gates.

When model independence is materially useful, prefer cross-provider review:

```text
Codex primary -> Claude verifier
Claude primary -> Codex verifier
Sol-class primary <-> Opus-class adversarial review for high-consequence reasoning
```

A third inference occurs only if disagreement materially affects the outcome.

## Compact worker result contract

```yaml
status: complete | blocked | failed | needs_escalation
result:
  summary:
evidence: []
changes: []
verification: []
uncertainty: []
escalation:
  required: false
  reason:
handoff:
  context_pointers: []
```

Do not return worker scratchpads to the conversational model.

# Continuous improvement contract

Routing must improve from observed estate performance rather than remain a static hand-authored ranking.

Initialising-prompt performance is part of that evidence. Prompt versions form
an explicit graph: version -> rated application -> evolution event -> validated
child version or reinforcement. Aggregate by ancestry as well as prompt
id/version, repository/task class and failure tags.

Every substantive application adds one graph event. A child should address the
smallest observed failure class and may become the next active head only after
protected-invariant validation. Clean applications reinforce the incumbent
instead of causing cosmetic version churn.

Prompt evolution cannot weaken permissions, domain gates, evidence requirements,
verification requirements, model-identity rules, stop gates or repository-local
authority in order to improve its measured score.

## Telemetry to capture per routed task

At minimum:

```text
task_class
complexity/consequence
host
mechanism/provider/model alias + concrete model
input/context size where measurable
paid/quota consumption where measurable
latency
deterministic verification outcomes
worker self-confidence if available
retry count
escalation occurrence and reason
independent-review outcome
human correction/rejection where explicitly observed
final task status
initialising prompt id/version/application id when one governed the session
prompt-session rating dimensions + agent overall rating at closeout
operator rating/correction only when explicitly supplied
prompt evolution parent/child/reinforcement edge and evidence-backed change targets
```

Record source/result pointers rather than sensitive prompt copies where possible.

## Learning loop

```text
execute
  -> verify
  -> record outcome/cost/latency/escalation
  -> aggregate by task class + host + route
  -> compare candidate routes against incumbent
  -> shadow/canary candidate policy
  -> promote only if quality floor/regression gates hold
  -> continue measuring
```

The system should continuously update empirical route estimates such as:

```text
success probability
first-pass verification rate
expected retries/escalations
latency distribution
paid-token/quota consumption
local throughput
host availability/load
```

Use recency weighting or equivalent so stale model/hardware results decay rather than permanently dominate routing.

## Safe adaptation boundary

Continuous improvement is not unconstrained self-modification.

The runtime may automatically update ephemeral statistics and select among already-approved eligible routes. Changes to permissions, domain gates, host trust, model allowlists, quality floors, verification requirements or routing-code semantics require the existing governed change process.

Policy/config tuning should follow:

1. collect sufficient evidence;
2. generate a candidate change with rationale and before/after metrics;
3. test in replay/shadow mode against a representative task corpus;
4. run deterministic regressions;
5. canary where appropriate;
6. promote only on non-inferior quality with a meaningful cost/latency benefit, or superior quality within the allowed budget;
7. retain rollback and provenance.

A local estate steward may propose routing improvements and run bounded evaluations, but must not silently relax safety/authority constraints.

## Exploration

Avoid getting permanently stuck on yesterday's best route. Allow small bounded exploration only among routes that already meet the safety/quality eligibility floor. Exploration must be disabled or strongly reduced for high-consequence tasks unless explicitly validated.

New models or newly available home hardware enter as candidates, not automatic defaults. Benchmark them against the real estate task corpus before promotion.

## Home re-entry

Current implementation is lab-first. When home becomes reachable:

1. verify identity and service health live;
2. inventory CPU/GPU/VRAM/RAM/storage/runtimes/models/repos;
3. benchmark the same task classes used for lab;
4. add home routes as candidate eligible routes;
5. run shadow/comparative evaluation;
6. promote task classes to home only where measured performance justifies it.

No architecture rewrite should be necessary.

# Implementation acceptance criteria

This contract is implemented only when all of the following are true:

1. One Odysseus-owned routing API accepts the canonical task envelope and returns a host+mechanism+model route.
2. Routing consumes live estate/model inventory and parking state rather than static prose.
3. Lab is currently eligible; home fails truthfully as unavailable without blocking lab execution.
4. Deterministic and local routes can be selected ahead of paid inference when they meet the quality floor.
5. Codex and Claude workers are invoked through the same provider-neutral job/result contract.
6. Heavy work can leave the laptop Sonnet conversation and execute next to the parked repo while only compact results return.
7. Evidence-triggered escalation is enforced and observable.
8. Per-task routing telemetry is persisted.
9. A benchmark/replay evaluator can compare incumbent versus candidate routing policies.
10. Candidate route/policy changes are shadowed/canary-tested before promotion.
11. Routing statistics adapt with new measured outcomes and decay stale evidence.
12. Home can be added later through discovery + benchmark + eligibility without changing the task or routing contracts.
13. No duplicate router, queue, lease authority, model registry or domain-specific routing policy is introduced.

## Implementation placement

Extend existing Odysseus ownership rather than adding another orchestrator. Expected canonical surfaces are:

```text
config/models.yaml        # capability aliases and approved model candidates
config/estate.yaml        # hosts/services and live-resolution contract
config/routing.yaml       # central routing policy/quality floors/budgets
docs/aoteru-model-host-routing-contract.md
Odysseus SQLite           # jobs, outcomes, routing telemetry/policy evaluation state
```

If equivalent existing surfaces already own any of these concerns, extend them instead of duplicating them.

## Codex usage-limit → GLM failover (operator priority, 2026-10-19)

### Provider health from recorded outcomes

`estate_router.provider_allows_dispatch` reads the latest computed provider
health independently of host/worker eligibility; preflight and status share
this fact. Only the central `_execute_codex_with_sandbox` launch path reserves
`RoutingDecision` rows with task class `provider_outcome`: admission and a
`launching` intent commit in one serialized transaction before Codex setup.
Failure to commit refuses launch. A fresh intent blocks other launches for
the provider. Its UTC `launched_at` plus the executor's configured timeout
plus 15 minutes defines the launch grace. Missing final outcomes block as
unknown ("launch outcome not recorded") until grace expires; then one new
attempt may reserve a fresh intent. The recorder updates the same row;
failed updates are logged and leave the marker intact. Admission refusals,
probes and lifecycle updates never write provider outcomes. At that boundary,
full process evidence is classified once, failure first, into `provider_health`
in `escalation_reason`: state, absolute UTC `retry_after`, assumption flag and
short reason. Readers never classify excerpts or accept worker verdicts.
Success requires explicit success, zero exit and completed state; missing or
truncated evidence remains unknown. No health table or replay is involved.

Admission runs immediately before CLI setup/launch, including spooled and
recovered writes. Workers require `DATABASE_URL` for the authoritative controller
database; missing configuration or unreadable health refuses launch. A worker's
empty local database is not authoritative. Only provider-outcome rows participate
in health history; routing decisions and `EstateExecution` lifecycle records
remain separate. Empty provider history permits the initial attempt.

Outcomes replace older observations by `created_at`, then UUID; new launch
timestamps advance past the latest row even within one clock tick or after a
backwards clock jump. Unreadable stored health is unknown and blocks dispatch. Quota clocks
use controller timezone (lab GMT), rolling earlier clocks to tomorrow.
Unparseable resets mark `retry_after_assumed` and back off 15 minutes; cooldowns
cap at seven days. Auth/transport failures back off 15 minutes. Expiry permits
another attempt; only observed success sets `ok`. Alternatives retain the
original capability, authority and verification gates.

**Required behaviour:** A confirmed Codex usage/quota exhaustion is a
**provider-availability event**, not a reason to stop or park an otherwise
eligible development task. On this condition the central Odysseus router must
choose **GLM as the preferred alternative** for each eligible task role.
Codex remains the preferred paid code worker when healthy; this does not
create a second router or permanently pin providers inside task prompts.

**Reconcile the current architecture before implementation.** As of the
instruction date, GitHub PR #38 implements a **candidate-only** GLM provider
via an existing host-local `claude-glm` Claude Code sidecar, and is not
merged into `dev`. The presence of the launcher and the subscription are not
the same as runtime qualification. Reconcile PR #38 with live `dev` and
the existing model-role evaluation owner (PR #91) rather than creating a
separate GLM integration. No local secret, endpoint or bearer token belongs in
Git, prompt text, logs or the backend config.

### Deterministic failover contract

1. Classify failed Codex calls by typed evidence: quota/usage limit; transient
   transport; authentication; executor/sandbox failure; tool/application
   exception; timeout; other. Only **verified provider quota exhaustion**
   triggers this policy. A generic non-zero exit code is insufficient.
2. Record the unavailable provider and any **authoritatively returned reset
   time** in bounded provider-health state, with a non-spamming cooldown.
   An inferred or past reset time must not be presented as fact.
3. Resolve repository and worker-host authority **before** selecting the
   alternate provider. Check the live `config/models.yaml` provider entry,
   host-qualified executor, real launcher availability, credential readiness
   only through non-secret status, allowed task role, security/data locality,
   provider capacity and task's verification floor.
4. If **GLM is qualified**, dispatch the **same bounded objective** to GLM
   through the existing Odysseus `/api/estate/run` lifecycle; preserve the
   task/lease/worktree scope, budget, exact implementer identity and
   execution trace. Do not recursively retry Codex, create another queue,
   or silently change task consequences/permissions.
5. If GLM remains **candidate-only**, it can be used for an explicitly
   authorised bounded qualification experiment under PR #38's contract,
   but the quota fallback must **not** silently set
   `candidate_opt_in` or `allow_unqualified_candidate`. Qualify the
   implementation route with realistic paired work, permissions and
   deterministic tests before production activation.
6. If no qualified GLM is available, proceed with independent deterministic
   work and any other eligible worker according to the current provider
   policy. Record a truthful `no_qualified_fallback` blocker for the
   affected unit, not for the entire long-horizon programme.
7. **Independence survives fallback:** if GLM implemented a change, GLM may
   not self-certify a required independent model review. Use a distinct
   qualified verifier or retain explicit Codex/Sol review debt until available.
   Routine deterministic tests are not a substitute for mandated high-risk
   independent review. Do not merge/deploy safety-sensitive unverified code.
8. Recheck Codex availability only when the recorded cooldown expires or a
   new authorised signal arrives, then restore the normal preferred route.
   A failed Codex first call must never cause an unbounded retry storm.

### Acceptance tests and operational proof

- Simulate a **realistic parsed** Codex quota error and prove one GLM
  selection when eligible, with no repeated Codex invocation in cooldown.
- Prove a non-quota Codex error does **not** silently trigger GLM failover.
- Prove missing launcher, wrong host, disabled/candidate-only GLM,
  unavailable credentials or disallowed data each fail closed.
- For implementation mode, prove the pre-existing lease and isolated
  worktree are enforced unchanged across the provider switch.
- Prove role and model identities, quota reason, trace, tokens/cost where
  observable, tests and pending independent review remain auditable.
- Prove that an unavailable GLM does not freeze independent eligible work.
- Demonstrate a live Codex-quota-limit → qualified-GLM route with verbatim
  provider/host execution evidence before claiming **automatic fallback
  operational**. Tests and documentation alone are not operational proof.

This policy changes model **availability preference**, not the repository's
established shipping-first priority or any authority, review, release and
permission requirement.
