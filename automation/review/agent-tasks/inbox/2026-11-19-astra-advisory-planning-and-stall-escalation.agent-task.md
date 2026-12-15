---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-19-astra-advisory-planning-and-stall-escalation
title: "Add bounded Astra advisory consultation for difficult initial plans and stalled agent work"
status: inbox
priority: medium
task_type: implementation
created_by: chatgpt
created_at: 2026-11-19T16:11:00+00:00
updated_at: 2026-12-13T12:05:00+00:00
executor: claude_subscription
execution_mode: staged-loop
architecture: single-plus-verifier
architecture_rationale: "Extend Odysseus's existing central routing, lazyUsage coordinator, failure counters, advisory dispatch and provenance. Astra is a read-only consultant; one task owner retains implementation and verification."
single_agent_baseline: "One cheap qualified implementer and deterministic verifier, with no premium consultation unless the evidence-based trigger and existing operator/model gates both pass."
execution_host: compute-box
context_budget: medium
coordination_reason: "Shared model/provider routing, initial planning and execution recovery apply across all three repository queues; Odysseus is the only orchestration authority."
requires_remote_compute: false
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: true
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: medium
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: ""
allowed_paths:
  - automation/review/**
  - docs/**
  - config/**
  - routes/**
  - src/**
  - scripts/**
  - tests/**
  - evals/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
inputs:
  - live tyecam1/odysseus@dev AGENTS.md and current deployed runtime/worker eligibility
  - docs/aoteru-model-host-routing-contract.md
  - docs/subscription-model-currency-policy.md
  - docs/initialising-prompt-register.md
  - config/initialising-prompts.yaml
  - src/lazy_usage_runtime.py and src/lazy_usage_coordinator.py
  - src/estate_router.py and src/subscription_model_policy.py
  - existing review-model economy preference and 2026-11-09 Opus blocker rule
  - public studies and GitHub examples cited below
outputs:
  - reviewed trigger policy with failure taxonomy and evidence-backed initial-plan eligibility
  - tested, opt-in Astra read-only advisory route in the existing controller
  - idempotent consultation packet, advice provenance and measured pilot
  - reconciled routing/review/Opus and prompt-register contracts
result_path: ""
review_report_path: ""
handoff_model: ""
operator_decision_path: ""
supersedes: []
duplicates: []
notes: "Intake only, subject to shipping-first admission. No Astra invocation is authorised by the existence of this card. Preserve AOTERU_ALLOW_ASTRA=1 and per-review exception gates."
---

# Astra advisory for initial planning and stalled execution

## Objective

Use the current authenticated Astra model (GPT-6.2 Astra at intake) sparingly as a **read-only advisor** for problems where a stronger diagnosis or plan can avoid expensive failed iterations. Apply to Odysseus, Misumi and PhD execution without moving domain authority. Keep ordinary implementation, cheap independent reviews and deterministic acceptance with their existing owners.

## Deployment decision, 13 December 2026

Planning only, against dev `9fbd2861` and the #414 draft `60866db9`. The [original prompt](../../../../evals/prompt-exemplars/2026-12-13-astra-staged-estate-deployment.md) is a candidate. This sequence refines the implementation slices below. It grants no dispatch, premium use, lease, rollout or acceptance. Keep this intake in inbox. The lab PC owns persistent execution. The laptop controls it. No new scheduler, model selector, queue, evidence store or change to the two-slot experiment.

**Decision to test.** Does one read-only consultation change a consequential decision enough to get more correct work accepted with less rework? Prioritise existing scientific commitments. Recover pending verification before buying more analysis. Do not wait for Astra to advance eligible incumbent work. The numbered stages order Astra exposure, with independent branches after qualification. A blocked branch need not hold up another.

### 0. Lab verification findings, 13 December

The 12 consecutive activations starting 9 Dec 17:02 through 12 Dec 12:17 UTC were serial. Seven exhausted the no-delivery allowance and five were stopped by the operator. Joining each checkpoint's attempted refs to its in-window ledger and execution receipts gives 34 dispatches, 25 distinct executions and 12 refs. Of 16 reconnaissance attempts, 14 failed and two awaited approval. Nine implementation attempts were unverified at checkpoint. **Eight made commits, one made no change.** Later review and merge are separate outcomes.

The last activation used GLM standard coordination, six dispatches, no advisor calls and eight no-delivery turns. The 34 carried entries comprised 9 verification, 4 independent review, 12 owner acceptance and 9 owner approval. The nine verification debts are a different population from the nine implementation attempts above. Three of the nine debts point to unchanged admission commits. One checkable delivery has been reproduced and forwarded for independent review. Four private dispositions stay in the owner's review. These findings change no debt or authority. The next two-repository run paused with no eligible frontier. Its narrower scope cannot prove that absent debts cleared.

| Odysseus reference | Disposition from the execution and current card |
| --- | --- |
| System One `b87720ae` | No commit or adoption. This is #346. #342's offline delivery has separate evidence. Retain the live capability decision. |
| PR sweep `6e628b5b` | The done card records Opus supersession on 9 December after #374. Reconcile stale carry-forward against that record. Never publish the abandoned snapshot. |
| Agent lobby `e98e265b` | Unpushed charter-only follow-up. #375 accepted a different execution's design. Preserve the acceptance and compare the outstanding one-file delta before any retirement. No pass transferred. |
| Repository comparison `93f8d150` | No commit or adoption. #361 is the admission HEAD. Preserve the licence decision and protected handoff. No benchmark completed. |
| Pipeline C3 `15a4325f` | Recorded suite failure, 14 errors. Fixed by `aa31b6fe` and integrated in #381. Follow the card's supersession condition. A later two-repository sweep cannot demonstrate the required three-repository coverage. |

**Failure diagnosis.** Thirteen reads hit the same 180 s Codex deadline (180,216 to 180,261 ms). Five distinct task revisions and recorded objectives account for all thirteen. Eight repeats warrant review. The four repeated revisions each timed out three times, including four consecutive timeouts in the final run. One GLM advisory was interrupted without a terminal result. See [findings H, J and N](../../2026-12-01-lazyusage-refinement-proposals.md). The receipts lack full input, worker revision and output-gap evidence for attributing each timeout. None of the eight can yet be counted as a proven saving. #410 addressed window selection and #412/#413 closed liveness work. Neither establishes successful live retries. Keep #407's separate two-slot canary unchanged.

**Smallest correction to assess before model changes.** At dev `9fbd2861`, `src/lazy_usage_runtime.py` lines 1859–1872 distinguish `nothing_committed`. Lines 2591 and 2641–2656 nevertheless create verification debt from write intent and final HEAD, while 2733–2739 guard delivery attribution on an actual commit. A successful no-change exit can therefore leave the starting commit awaiting verification. Under the existing blocker work, replay three successful exits with unchanged HEAD, zero dirty paths and no commit or adoption. Cover an already-delivered capability inspection, a protected policy handoff and a duplicate-work stop. Compare them against committed, adopted, failed-finalisation and scope-violation controls. Require zero base-only verification requests, zero loss of real review debt and no false delivery. Preserve protected handoffs, unresolved status and the no-progress budget. Never mass-clear historical records. Independently compare bounded reads and verification-first ordering under stage 5 before escalating a selection problem.

### 1. Qualify a separate advisory call on the lab

Use [currency policy](../../../../docs/subscription-model-currency-policy.md), [routing contract](../../../../docs/aoteru-model-host-routing-contract.md) and `src/subscription_model_policy.py`. [Release](https://openai.com/index/introducing-gpt-6-3-astra/) and [API details](https://developers.openai.com/api/docs/models/gpt-6.3-astra) describe complex reasoning, audio, video inspection and persistent reasoning. API list rates of USD 8 input and 40 output per million text tokens do not price a subscription dispatch. Client catalogue, provider health and account quota do not prove worker eligibility.

- First spend zero calls. Bind preflight, deployed SHA, authenticated catalogue age, role resolutions, permissions, quota windows, timeout, telemetry and available modalities to the actual lab route. The shared resolver ranks version before the Sol tie-break. Global Astra opt-in could also redirect an ordinary worker or verifier. Prove with opt-out, scoped opt-in, stale catalogue and restart/replay cases that only the advisor can change, the newest Sol stays independent, and an identical packet cannot bill twice. Otherwise hold and propose the smallest isolation fix here before any live call.
- Only after explicit operator instruction, operator-controlled `AOTERU_ALLOW_ASTRA=1`, permitted use and a bounded quota, allow one non-sensitive read-only medium-effort canary. Require effective identity matching the candidate, complete usage or conservative reservation, zero writes and post-call baseline role resolution. No task pin. Unknown identity, budget, isolation or transport fails closed. Keep persistent mode off. Consider a separate capped comparison only if fixed effort demonstrably truncates useful reasoning, the lab can meter and cancel it safely, and separate approval exists. Never stack persistent inference on a live coordinator loop.

**Hold live activation.** The repository's 19 subscription-policy tests passed locally on 13 December. Supplemental in-memory catalogue fixtures with Sol 6.2 and Astra 6.3 selected Sol with opt-in absent or off and Astra with opt-in on. With both at 6.3, Sol won the tie. A 5.6-only catalogue was refused, but a 6.0-only catalogue passed the version floor. A floor does not establish freshness. These are software checks, not lab entitlement evidence. The lab execution receipts establish historical Sol use only.

Both the read-only caller (`src/estate_router.py:1648–1658`) and writer (`src/estate_worker.py:1257–1259`) reach the same role-blind choice at `src/estate_router.py:1533`. **Do not enable Astra globally.** The smallest candidate is a separately authorised advisory purpose at this existing resolver. Exclude Astra from ordinary and Sol verification calls even with operator opt-in. Require verified, current Astra for that purpose or return unavailable. Never accept a task-supplied slug. Test newer, tied, missing, stale and disabled cases on all three call paths plus restart and duplicate charging. The two gates are separate.

1. **Offline correction.** Admit only the isolation fix as a correctness dependency under the shipping-first rule. Require an explicit admission decision, clean base, active scoped lease, qualified lab write route and tests with synthetic catalogues. Keep the change to resolver, callers and their tests. No model activation, new runtime entry point, deployment or live consultation. Verify the ordinary and verifier roles cannot select Astra even with opt-in. An untrusted request cannot grant itself advisory authority. If isolation cannot be established, retain the default exclusion.
2. **Live trial.** Require accepted changes and proof of isolation, metering, replay safety and current lab eligibility before the separately authorised canary above. If the lab cannot attest the result, stay off. Do not use successful offline tests as evidence of live capability.

### 2. Resolve one scientific decision first

Use the private owner’s existing manuscript restart and chapter evidence cards. Freeze one claim, primary locators, counterevidence and comparator. Have the qualified authoring lead record its conclusion first. Escalate only a remaining material contradiction. Return a testable narrowing or abstention for independent checking. Measure source-correct decisions, serious omissions and author rework. One paired case per card at most. The author retains framing, contribution and promotion. No private content in this queue.

### 3. Test experimental reasoning before audiovisual work

Use the existing private measurement card and linked executable PR. One paired offline discrepancy case first. Require reproducible exclusions and identical inputs across methods before interpreting differences. Only with separate clearance and time-aligned references test annotation on one bounded recording packet. Record missed events, false events and timing error against the extraction baseline. Stop at missing calibration, rights or clock evidence. No acquisition, physical action, safety or control authority.

### 4. Test transfer only on spare capacity

Keep the existing ingestion directive and #394 as the shared route, subject to acceptance. The private owner card controls access and utility. One matched batch against frame, OCR and transcript extraction only after negative access tests, media and provider permission, and lab route qualification. Require useful additional timestamped observations with no loss of precision or isolation. Otherwise keep the incumbent. No scheduled expansion.

### 5. Evaluate each use separately, including /lazyUsage

Use the existing coordinator, blocker and parallel-window cards for the system test.

1. Replay the 12 snapshots first without calls. Compare the observed choices with a deterministic alternative that checks pending verification first and withholds unchanged retries lacking new evidence. Require zero known-ineligible selections and account for every deferred eligible item. Score all eight repeat exposures, counting a saved dispatch only where the evidence available at that turn supported deferral. If this resolves the waste, retain the cheap rule for owner review and spend no Astra calls on it.
2. Reconstruct only what was visible at each choice. Exclude no-feasible-work, timeout, quota and protected cases from paid escalation and retain them as negative controls. If opportunity sets cannot be reconstructed, wait for the next authorised checkpoint. Select at most two distinct genuine planning or stalled-diagnosis decisions. Compare the qualified coordinator plus that deterministic check with the same process plus one Astra critique of the same feasible set, blind to outcomes. Check the proposed action against eligibility and subsequent owner evidence. Reject any invalid action or unchanged failed retry. If no consequential choice changes, stop.
3. Only a separately admitted prospective run can demonstrate more verified deliveries per dispatch or fewer no-delivery stops. Hold concurrency, work mix, budgets and review capacity fixed. Never credit Astra for a concurrent canary or timeout repair.

**Common decision rule.** Before each trial freeze the evidence digest, rubric, route, remaining allowance and owner. One incumbent answer versus that answer plus one medium advisory call, high only by prior justification. Use identical inputs and limits, independent blinded scoring where feasible, and record ties, failed attempts and unresolved cases. Across stages 1 to 5 allow at most eight advisory calls including the canary, subject to lower task and live limits, zero API purchases, no automatic retries. Reserve independent review capacity first. Record actual calls, measured and assumed tokens separately, elapsed time through verification, interventions, accepted decisions per attempt and per call, and material errors in existing owner records.

A first win permits replication only. Require a verified material correction or at least 20% less time to equivalent verified output, with no added material errors, interventions or gate violations. Before proposing narrow use require three comparable pairs in that family, at least two wins, no quality regression and explicit acceptance of the incremental cost. Replication beyond this ceiling needs a new budget on this card. Small samples support a local decision only. Ties or missing evidence retain the incumbent. On leakage, identity drift, duplicate billing or unsafe advice stop, withdraw the advisory route, preserve receipts and recheck ordinary routing. Never auto-promote. Apply [AGENTS.md decision authority](../../../../AGENTS.md) to exact evidence, then verify the deployed path. Report verified, accepted, merged and deployed separately.

## First inspect and reconcile

1. Work from live branch/HEAD, deployed runtime and queue frontier. Run `aoteru preflight`; deduplicate against existing advisory, Sol packet, Opus blocker and lazyUsage coordinator work. This is an implementation dependency, not permission to start an unrelated orchestration redesign.
2. Inspect `src/lazy_usage_runtime.py` (notably `max_repeat_failures: 3`, budgets and checkpoint logic), its coordinator, `estate_router`, paid advisory dispatch, `subscription_model_policy`, routing-decision telemetry and real Codex CLI eligibility. Existing counter ceilings are **stop guards**, not automatically the right advice trigger.
3. Explicitly reconcile the 2026-11-10 cheap-review pool (Haiku 5.5 / Terra 6.1 / GLM-Flash), the 2026-11-09 Opus preference for consequential blockers, and the 2026-10-22 Astra exclusion. Do not relabel a premium review as “advice” to evade the per-review operator exception. This request expresses preference for an Astra *advisor*, not standing permission to consume arbitrary paid review quota. Preserve `AOTERU_ALLOW_ASTRA=1` as a required operator-controlled runtime gate. No hardcoded historic model pin or implicit premium fallback.
4. Establish baseline cost, failure, delivery and consultation rates from existing traces where measurable. Label unavailable metrics as unknown.

## Candidate policy to test, not blindly hardcode

Use a **typed event and marginal-value gate**, not a universal count of three:

| Situation | Proposed response |
| --- | --- |
| Routine or well-specified plan, low consequence | Deterministic decomposition / cheapest qualified coordinator; no Astra. |
| **Initial plan** with high consequence, hard-to-reverse architecture, cross-repository interaction, novel scientific method, or materially conflicting constraints **and** unresolved choice after one bounded cheap scoping pass | One Astra planning consultation *before implementation*, if qualified, allowed and expected to reduce risk/rework. Complexity adjectives alone do not qualify. |
| Same **semantic** test/verification failure persists across two distinct remediation attempts with no new informative result | Diagnose cheaply once; Astra consult may trigger before a third identical attempt. |
| Three distinct, bounded **repair hypotheses** fail to improve the relevant acceptance gate or expose new evidence | Replan/consult rather than allow unproductive serial retries, subject to existing hard ceilings. |
| Important contradictory evidence, unknown architecture invariant, material scientific-validity conflict, or inability to identify an adequate failure hypothesis | Early bounded consultation regardless of count. Physical safety, credentials, ethics and approval limits remain protected and cannot be resolved by model assertion. |
| Transient network, quota/rate limit, missing tool/host, known environment/config error, or ambiguous remote write outcome | Use typed retry/backoff, alternative *qualified* route, observation/reconciliation or stop. Do **not** purchase Astra to “solve” unavailable infrastructure or assume a timed-out write did not happen. |
| Genuine measurable progress, including changed failure signature, newly isolated cause, reduced failing tests or new discriminating evidence | Continue the cheap lane within its budget; a verification iteration is not a failure. |

Operational definitions: an **attempt** is one distinct causal hypothesis + bounded intervention + observed verifier outcome; repeat calls with an unchanged action and unchanged evidence do not count as distinct progress. **Stall** means no material improvement in the named acceptance condition and no new discriminating evidence. Compare exact subject/repository, HEAD or evidence digest, failure class and affected acceptance gate. Never use LLM self-confidence as a sole trigger.

Treat two repeated same-signature failures and three no-progress hypotheses as **initial calibration candidates**, not scientific constants. Choose thresholds using replay against actual estate traces and a bounded prospective experiment. Estimate marginal expected value from success probability, consequence, incremental cost/quota, latency and remaining budget. Maintain absolute caps independently of advice.

## Advisory transaction

- One existing-controller dispatch via an explicitly qualified read-only `reasoning-strong`/advisory lane, with runtime-verified exact Astra identity, live quota and operator opt-in. Start at **medium reasoning effort**; use high only when the bounded problem merits it and quota permits. No direct worker or repo-local model router.
- Before the paid call, persist an idempotent consultation fence keyed to subject + evidence digest + consultation purpose; resume must not rebill the same unchanged state. Reuse the existing `routing_decisions` and/or coordinator checkpoint provenance; do not create a second queue, planner or standalone audit service.
- Transmit a minimal packet: task objective; repo/HEAD and allowed authority; contested decision or precise failure; acceptance criteria; relevant diff/test output/source pointers; attempted hypotheses and outcomes; remaining budget; explicit question. Redact secrets, raw private domain data and unneeded transcripts.
- Ask Astra for: **root-cause hypotheses ranked by discriminating evidence; falsifiable tests; smallest viable change or revised plan; rejected alternatives; residual uncertainty; when to stop**. Do not ask it to reimplement the whole task.
- Return bounded, structured **advice** to the original executor/owner. The owner chooses a single testable next action. Astra cannot mutate files, approve research claims, override leases, pronounce independent verification complete, authorize a merge or relax any policy. Code and claims still undergo their usual deterministic and independent checks.
- Consult at most once per unchanged subject/evidence/purpose; a genuinely new causal finding may justify another call within explicit per-task premium and overall budgets. On unavailable/unauthorised Astra, record the debt and proceed with safe independent work, existing qualified alternative or precise blocker. No hidden fallback.

## Implementation and verification slices

1. **Design + trace replay:** Document candidate policy and conflicts with existing review/Opus/Astra rules. Classify example runs into progressing, stagnating, transient, nonrecoverable and protected-gate cases. Record false-positive and false-negative escalation decisions.
2. **Thin opt-in integration:** Extend existing coordinator/router, counters, advisory packet and usage/provenance surfaces only where needed. Keep one owner per task, immutable accepted evidence and restart-safe idempotency. Ensure a premium advice call cannot bypass the repeat-failure hard stop or usage ceilings.
3. **Tests:** Cover initial-plan selection and rejection, two same-signature failures, three distinct no-progress hypotheses, progressing repairs, unknown test results, rate limits, quota exhaustion, absent Astra opt-in, stale model catalogue, permission gate, re-entrant run/restart, unchanged evidence replay, changed evidence, independent-review budget exception, and unauthorized review/merge/write attempts.
4. **Measured pilot:** On a bounded sample of genuine historical or live hard tasks, compare the incumbent cheap-first path with selective Astra consultation using verified completion/acceptance, cost or subscription calls, latency, repeated failures, human interventions, and unnecessary consultations. Include at least one **initial-plan** and one **stalled-debugging** case. Do not declare improvement from model preference or anecdote.
5. **Rollout:** Keep behind a default-off feature switch until actual CLI/model availability, operator opt-in and acceptance are verified. Update the single routing contract and current task status. Use existing prompt application/evolution traces; register a reusable advisor packet or initialiser **only after** evidence shows general reusable value, not as a duplicate prompt register. Deploy and verify the real worker path before claiming it active.

## Acceptance

- [ ] One unambiguous trigger decision per event with recorded inputs, candidate alternatives and reason; no counting productive verification as repeated failure.
- [ ] Astra is consulted for sufficiently difficult initial planning *and* genuinely stalled work, but never for routine work, infrastructure/transient issues or the mere third test invocation.
- [ ] Existing Astra opt-in, paid-review operator exceptions, newest-model attestation, Opus guidance, authority boundaries, quota caps and unchanged-evidence idempotency remain intact.
- [ ] Consultation is read-only and advisory, with one executor retaining implementation and independent acceptance checks; protected domain, PhD evidence, safety and merge gates remain unchanged.
- [ ] Deterministic tests, restart/replay tests, cost/benefit pilot and actual opt-in end-to-end advisory execution (or an honestly documented external/provider gate) are evidenced.
- [ ] No second router, task queue, retry supervisor, prompt registry or unnecessary daemon is introduced.

## Evidence and implementation references

- Odysseus current authority: `AGENTS.md`, `docs/aoteru-model-host-routing-contract.md`, `docs/subscription-model-currency-policy.md` and `src/lazy_usage_runtime.py` on live `dev`.
- OpenAI GPT-6.2 release and cost-per-task claims: https://openai.com/index/introducing-gpt-6-2-astra-sol/
- GPT-6.2 API prompting/integration: https://developers.openai.com/api/docs/guides/latest-model
- Confidence-aware test-time scaling: https://arxiv.org/abs/2602.12276
- Limits of sequential/parallel agent scaling: https://arxiv.org/abs/2602.18998
- Microsoft bounded autonomy, budgets and consecutive verifier failures: https://github.com/microsoft/agenticai-design-patterns/blob/main/assets/orchestration-and-workflows/bounded-autonomy/docs/architecture.md
- Example failure taxonomy and budgeted recovery: https://github.com/mattekudacy/triage
- Example event-driven repair/replan/stop decisions: https://github.com/usedotai/dot-reflex

## Completion boundary

This card is an **inbox intake**, not deployed policy. Defer speculative optimisation behind the existing shipping-first backlog unless current measured failure loops warrant earlier admission. Finish only on a benchmarked, gated, deployed and traceable advisory route; a design document, merged code or an unverified provider alias alone is insufficient.
