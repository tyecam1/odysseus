---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-09-qualify-glm-and-glm-flash-on-lab-odysseus
title: "Make Z.AI GLM and GLM Flash executable through the Odysseus backend on the lab PC"
status: ready
priority: high
task_type: implementation
created_by: operator-directed-chatgpt
created_at: 2026-11-09
updated_at: 2026-11-09
executor: codex_subscription
execution_mode: evidence-first-bounded-implementation
architecture: single-plus-verifier
architecture_rationale: "One worker owns host/provider integration and deterministic testing; a separate qualified worker verifies routing, lease preservation and production-readiness. Avoid parallel routers or speculative model qualification."
single_agent_baseline: "Reconcile the closed unmerged GLM candidate PR and the lab commissioning evidence, repair the smallest host-local launcher/transport defects, then qualify both provider routes through real Odysseus execution."
execution_host: lab
context_budget: medium
coordination_reason: "Lab host and shared Odysseus backend are one fault domain; one implementation owner protects leases and existing Codex workloads."
requires_remote_compute: true
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: true
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: medium
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: dev
related_tasks:
  - 2026-09-23-claude-code-zai-auto-mode-classifier-compatibility
  - 2026-10-01-provider-quota-health-in-routing-preflight
  - 2026-09-13-operating-contract-model-role-evaluation-system
allowed_paths:
  - config/models.yaml
  - config/estate.yaml
  - config/routing.yaml
  - src/**
  - routes/**
  - scripts/**
  - tests/**
  - docs/**
  - automation/review/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*password*"
inputs:
  - AGENTS.md
  - automation/review/agent-tasks/README.md
  - docs/aoteru-model-host-routing-contract.md
  - docs/subscription-model-currency-policy.md
  - docs/aoteru-lab-first-operator-guide.md
  - config/estate.yaml
  - config/models.yaml
  - src/estate_router.py
  - routes/estate_routing_routes.py
  - https://github.com/tyecam1/odysseus/pull/38
  - https://github.com/tyecam1/odysseus/pull/130
  - https://github.com/tyecam1/odysseus/pull/133
outputs:
  - working lab-host GLM and GLM Flash launch paths with accurate model, prompt and exit-status evidence
  - independently qualified read-only backend execution for both provider routes
  - governed implementation-mode proof for each route permitted to write
  - tested provider health, quota, fail-closed and qualified Codex-fallback behaviour
  - deployment evidence, regression tests and rollback instructions
result_path: docs/runtime-work-packages/2026-11-09-lab-glm-glm-flash-execution.md
review_report_path: automation/review/2026-11-09-lab-glm-glm-flash-independent-review.md
handoff_model: independent-qualified-provider
operator_decision_path: docs/runtime-work-packages/2026-11-09-lab-glm-glm-flash-execution.md
supersedes: []
duplicates: []
notes: "Operator-requested enablement. This is the missing operational qualification of the existing GLM candidate/failover work, not a new model router. Shipping-first applies: admit as an unblock for accepted work, not optional model optimisation."
verification_evidence:
  - result: "pass"
    commit_sha: "1349b85daa886c25f0b3235b3561a3518405d653"
    ref: "docs-only commit: git diff --check clean; 2 relative links resolve at this commit (lab, 2026-12-07)"
    verified_by: "controller (claude-opus-5-5), deterministic check on the lab"
  - result: "pass"
    commit_sha: "f1ea8b22b147193be1e38f5e6c4cbe8c6621b4e7"
    ref: "docs-only delivery (one file, the card's result document) at exactly this lab commit, pushed by the lab and merged via PR #402 (head f204b9b2 after one controller wording fix): `git diff --check` pass; card hygiene, portfolio and development tests 306 passed on the merged change"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: deterministic checks on the lab"
  - result: "pass"
    commit_sha: "9bab0319cfdc8de5c73e9dfc8243134546e4e2cf"
    ref: "lab suite at exactly this lab delivery commit (execution 4723554f, pushed by the lab as PR #405): 11259 passed, 47 skipped, 5 xfailed, exit 0; merged as 97910762 after a two-line doc fix (536bdeac)"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Scoped: Opus decision 2026-12-07 on PR #363 head 097051f0 (Codex delivery 1349b85d): INDEPENDENT REVIEW APPROVE_AFTER_FIX; three fixes applied at 843f847f; Sol APPROVE. Condition satisfied: fixes 843f847f Sol-approved - chain complete under AGENTS.md Decision authority, recorded as approve."
  - ref: "sol-pr363-097051f0-20261207"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "1349b85daa886c25f0b3235b3561a3518405d653"
    execution_id: "2fe351ec-a841-4da8-be55-1fb762d2544f"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol review of PR #363 first head 097051f0, tree-identical to this delivery commit (lab 1349b85d): CHANGES_REQUIRED on the work-package document (an unsupported deployed-refusal claim, an unqualified 'Ready' label, a dropped task identifier); the fixes landed at 843f847f before the merge. Reviewed the PR diff only; Flash canary, model currency, write mode and failover were not in scope and remain unproven."
  - ref: "opus-acceptance-glm-20261209"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "1349b85daa886c25f0b3235b3561a3518405d653"
    execution_id: "2fe351ec-a841-4da8-be55-1fb762d2544f"
    verdict: "NOT_YET"
    summary: "Opus acceptance decision of 2026-12-09 on this delivery: NOT YET. Opus assessed the merged state of PR #363 (merge a764c3a4, head 843f847f, after controller fixes); this row carries the legacy ledger delivery commit 1349b85d, which is tree-identical to the pre-fix head 097051f0, because the decision binds to the delivery's own debt commit. Standard GLM is addressable and attested (glm-5.3); unmet are the Flash sentinel with checked exit code and verified model identity, and the currency gate for both models."
  - ref: "sol-pr402-f1ea8b22-20261210"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "f1ea8b22b147193be1e38f5e6c4cbe8c6621b4e7"
    execution_id: "098b13e5-852f-4f37-a27b-9f597e8e606e"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #402 head f1ea8b22 (this commit), 2026-12-10: one wording P1 (a preflight decision stated as an observed outcome), fixed at f204b9b2, where Sol returned APPROVE."
  - ref: "opus-decision-glm-20261210"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "f1ea8b22b147193be1e38f5e6c4cbe8c6621b4e7"
    execution_id: "098b13e5-852f-4f37-a27b-9f597e8e606e"
    verdict: "NOT_YET"
    summary: "Opus decision 2026-12-10 on PR #402: MERGE; acceptance NOT YET. Canaries are controller work outside the card dispatch (the writer sandbox has no transport); the next writer step is the config PR only, recorded after the controller's canary evidence exists (it does: see the result document's 2026-12-10 recheck)."
  - verdict: "changes_required"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "9bab0319cfdc8de5c73e9dfc8243134546e4e2cf"
    ref: "Sol on PR #405 head 9bab0319, 2026-12-10: P1 hostname in a public doc (fixed at 536bdeac); P1 no visible read-only guard (ruled by Opus); P2s fixed or narrowed."
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "9bab0319cfdc8de5c73e9dfc8243134546e4e2cf"
    ref: "Opus decision 2026-12-10 on PR #405: MERGE. Read-only is enforced in code (run_task refuses implementation on glm and glm-flash; execute_glm limits tools to Read, Grep and Glob; a glm-flash-readonly worker kind; preflight refuses GLM write intent). Side effect accepted: the coordinator routine lane moves to glm-flash."
acceptance_decision:
  outcome: "not_yet"
  execution_id: "098b13e5-852f-4f37-a27b-9f597e8e606e"
  commit_sha: "f1ea8b22b147193be1e38f5e6c4cbe8c6621b4e7"
  review_ref: "sol-pr402-f1ea8b22-20261210"
  judge_ref: "opus-decision-glm-20261210"
  next_step: "Using only the controller canary evidence already in the result document, add `glm-flash` to the lab host's `qualified_executors` for read-only mechanical roles. Align the `glm-flash` comment in config/models.yaml and the lab registry line in the routing contract. Record the evidence citations and rollback in the result document: revert the entry, restart the service, confirm `provider_unqualified`. Make no network calls. Enable no write mode or failover. Claim neither currency attestation nor acceptance: the post-deploy Flash HTTP canary and the currency gate stay with the controller and the chain. If that evidence is missing or Flash's sentinel failed, change nothing."
  next_step_paths:
    - "config/estate.yaml"
    - "config/models.yaml"
    - "docs/aoteru-model-host-routing-contract.md"
    - "docs/runtime-work-packages/2026-11-09-lab-glm-glm-flash-execution.md"
---

## Plan (drafted 2026-11-26 by GLM-5.3, same-family GLM and not a verdict; step 0 is to verify it against HEAD)
**Goal in one line.** Make standard GLM and GLM Flash genuinely executable through the Odysseus backend on the lab Linux worker, with correct attribution, alongside a healthy Codex default.
**Already done / do not redo:** PR #38 (candidate-only GLM paid executor) was closed unmerged 2026-10-21; PR #130 merged the quota policy, not execution; PR #133 documented a host-local Linux launcher/credential experiment without proving prompt passage, model identity, exit status or dispatch; `config/models.yaml` and `src/estate_router.py` currently expose only Codex.
**Steps:**
0. Grep HEAD for `config/models.yaml`, `src/estate_router.py`, the PR #38 candidate diff and `aoteru preflight`; correct this plan.
1. Reconcile live `dev`, PR #38's diff and existing model/provider/estate/worker APIs; run `aoteru preflight` or backend equivalent and respect the recommendation. Verified: recommendation recorded.
2. On the lab Linux worker, verify entitlement for standard GLM and GLM Flash, and test a distinct sentinel prompt with stdin explicitly managed, exit code checked, parseable output. Verified: exact route availability recorded, not assumed.
3. Add the smallest provider adapter(s) to the central paid-provider registry, estate-worker dispatch and /api/estate/run path; make GLM and GLM Flash independently addressable with correct provider, model, host and usage attribution. Verified: distinct qualification records.
4. Exercise read-only calls first; for code-writing, use the existing active repo lease, approved write scope, isolated worktree and worker lifecycle. Verified: bypass attempts rejected.
5. Write findings to the result-path doc. TO CONFIRM at step 0 whether recent merged code already satisfies any item.
**Done when:**
- Standard GLM and GLM Flash independently addressable for qualification, Codex still the healthy default
- No new queue, router, lease owner, execution database or parallel credentials mechanism
- Sentinel prompt passes with checked exit code and verified model identity
**Risks and stops:**
- Credentials stay in approved permission-scoped host storage, never Git, logs, argv or payloads; no copying Windows DPAPI blobs; no renewal/scope broadening without operator action
- If model currency cannot be attested, fail closed and record a protected_handoff

---

# Make GLM and GLM Flash runnable in Odysseus on the lab PC

## Current evidence and exact gap

- The Odysseus lab worker is configured as `hz2-workstation` (`dmem-HP-Z2-Tower-G9-Workstation-Desktop-PC`), with `deterministic`, `local`, `codex`, and `codex-write` qualified in the committed estate registry. Reconfirm live host identity, reachability, state and permissions before use.
- PR #38 proposed a **candidate-only** GLM paid executor but was **closed unmerged** on 2026-10-21. Do not claim it is live, automatically merge it, or copy outdated code without reconciling current `dev`.
- PR #130 merged the Codex-quota-to-qualified-GLM *policy*, not the execution path. PR #133 documented a host-local Linux GLM launcher/credential experiment; it did **not** prove accurate prompt passage, actual model identity, exit status or Odysseus dispatch. Windows DPAPI credential storage is not portable to Linux.
- Existing `config/models.yaml` and `src/estate_router.py` expose only Codex as a qualified paid provider/dispatch implementation. GLM and GLM Flash require real backends, not YAML aliases or standalone launcher success.
- The separate Z.AI Claude Code auto-mode classifier task concerns upstream compatibility and must not be conflated with successful noninteractive inference.

## Execution

1. **Reconcile before implementation.** Inspect live `dev`, PR #38's candidate diff, the existing model/provider/estate/worker APIs, lab operator evidence, registered task contracts, running services and available executors. Run `aoteru preflight` or the backend equivalent and respect the recommendation; acquire no write lease implicitly. Reuse only still-valid parts of the candidate implementation. Check whether recent merged code has already satisfied any acceptance item; do not repeat work.
2. **Fix host-local execution.** On the **lab Linux worker**, verify the genuine Z.AI Coding Plan entitlement for (a) standard GLM and (b) GLM Flash, their current eligible concrete model identities, and safe noninteractive launch mechanisms. Test with a distinct, exact sentinel prompt and parseable output, **stdin explicitly managed**, exit code checked, no interactive terminal or hidden prompt substitution. Record which route is available/unavailable, not assumed. Keep credentials in approved permission-scoped host storage, never in Git, logs, command-line arguments or task payloads. Do not copy Windows DPAPI blobs or create duplicate secret stores. No credential renewal or scope broadening without the required operator action.
3. **Integrate the existing backend.** Add the smallest provider adapter(s) to the central Odysseus paid-provider registry, estate-worker dispatch and /api/estate/run path. Make standard GLM and GLM Flash independently addressable and distinguishable for qualification, with correct provider, concrete-model, host and usage attribution. Do not introduce a new task queue, router, lease owner, execution database or parallel credentials mechanism. Keep Codex the healthy default. Reconcile Flash vs standard admission with the subscription-model currency policy: no stale hard pins, silent lower-tier fallback or unverifiable 'latest' claims. If the provider cannot attest effective model currency, fail closed and record the precise blocker.
4. **Preserve execution authority.** Exercise read-only calls first. For code-writing work, require the existing active repo lease, approved write scope, isolated worktree and worker lifecycle; reject direct bypass. Quota/auth/rate-limit failures must be typed and scoped per provider or route. Prevent retry storms and overlapping GLM launches if live quotas show concurrency is unsafe. Candidate-only or absent Flash may not be silently promoted or substituted.
5. **Test, qualify, deploy.** Cover standard and Flash with deterministic adapter tests, invalid credential, missing launcher, model mismatch, empty stdin, quota exhaustion, wrong host, task restrictions and lifecycle regression cases. For each, run a **real lab `/api/estate/run`** bounded task and capture a prompt-accurate response, exit status, actual model, route decision, backend trace, elapsed time and usage where available. Run one separately authorised write-mode test per qualified implementation route, with unchanged lease and review boundaries. Prove a Codex quota error routes to **qualified** GLM (never unqualified Flash), non-quota errors do not, and when both are unavailable unaffected work proceeds. Independently verify implementation and rollback, then deploy/restart only through authorised operations.

## Acceptance and stop conditions

- Both standard GLM **and** GLM Flash pass separate noninteractive **lab-host** smoke tests and a **real end-to-end Odysseus backend** test with exact prompt/response, nonzero error handling, provider/model identity and trace. A launcher-only smoke test or config registration is not sufficient.
- Both are explicitly qualified for the tested task classes; unavailable access is reported as a specific blocker, not a false success. They are not automatically granted independent-review equivalence merely because they can execute a prompt.
- Preflight, status, health and fallback distinguish provider outage from worker outage; Codex remains preferred while healthy and existing lease/verification rules survive switching.
- Relevant regression suites pass; deployed lab paths are re-tested after restart; evidence and rollback recorded at `result_path`. Task remains unfinished until these real-path proofs exist.
- If one provider route requires a genuinely protected human credential/account action, provide only the exact action and evidence, continue independent work, and leave that route unqualified. Never weaken security to claim completion.

## Controller evidence record (2026-11-28)

- **independent review + verification evidence** (by claude-opus-5-5 via controller, read-only, 2026-11-28): claude-opus-5-5 reviewed commit d7304448 (merged PR #297, with #301): **APPROVE_WITH_CONDITIONS** — good fail-closed routing (glm-flash remaps onto the glm launch reservation; implementation-vs-review roles enforced), honest docs (EPERM socket, Flash unqualified, rollback owed). Condition recorded: the partial `provider_usage` P1 that GLM's first pass missed was charged as a measured total and is fixed only by #301, so this record cites both. 104 deterministic tests pass (`test_glm_readonly_provider.py`, 2026-11-28). Card acceptance stays open: Flash qualification, real HTTP canary, failover, rollback.
- Commit: `d7304448`
- Full findings: `automation/review/agent-tasks/review-receipts/REVIEW-opus-4debts-20261128.md` (Opus 5.5).
- Owner acceptance of this card remains a separate human gate; nothing here closes it.

## Progress check (2026-12-09, Opus acceptance decision: NOT YET)

- Delivered so far: PR #363 merge a764c3a427982c09c2f11102a2fa21fa861f96ab (head 843f847f): standard GLM advisory admitted (glm-5.3 attested, aa8688bf); Codex stays the default.
- Unmet done-when criteria: sentinel prompt with checked exit code and verified model identity for Flash (no glm-flash result in the ledger); the currency gate for both models (the wrapper defaults to glm-5.3 while the public catalogue lists GLM-5.4 and GLM-5.3-Flash).
- Smallest next step (this is what the card's next dispatch does): one lab dispatch with working transport: read the launcher-owned authenticated catalogue; run exact-input sentinel and /api/estate/run canaries for the newest standard GLM and Flash; if both pass, open a governed config PR qualifying them for read-only roles. The 12-task write-mode and quota-only failover pilot (card 2026-11-26-model-lane-refinements) then runs under this card; the chain decides it, not the owner.

## Progress check (2026-12-10, historical): the #400 decision, spent by execution 098b13e5

- The 2026-12-09 Opus NOT YET was recorded as `acceptance_decision` (legacy ledger binding via the owner-acceptance debt's commit, finding S). Sol reviewed PR #363's first head 097051f0, tree-identical to the delivery commit, and cited the same delivery. That dispatch (execution 098b13e5) was blocked on transport and recorded the blocker (#402); the `acceptance_decision` now on this card, recorded after #402, supersedes it.
- This card has `requires_web: true`; a lab without web access may skip it as requires_web_unavailable.

## Progress check (2026-12-10, after #402)

- The writer recorded the transport blocker (#402). The controller then ran the canaries outside the dispatch (result document, 2026-12-10 recheck): standard GLM and Flash both pass exact-input launcher sentinels (`glm-5.3`, `glm-5.3-flash`), and the standard GLM estate canary passes with `glm-5.3` attested. `glm-5.4` is not attested and the currency gate stays open.
- The decision above supersedes the #400 decision (spent by execution 098b13e5): the next writer step is the config PR only.

## Progress check (2026-12-10, after #405)

- `glm-flash` is qualified on the lab for read-only mechanical roles (#405, deployed in `deploy/dev-20261210l`).
- Post-deploy estate canary (`am ask --paid-provider glm-flash`, exact-input sentinel): executor `glm-flash`, `concrete_model: glm-5.3-flash`, `model_unverified: false`, exact match. No revert needed.
- Still owed before acceptance: the first routine coordinator turn must record `coordinator_lane: glm-flash` with an attested `-flash` model, or fail closed (revert #405 if not); the currency gate stays open, because `glm-5.4` is not attested (the launcher ignores the model override), and moving the launcher default is a lab-host step for the controller.
