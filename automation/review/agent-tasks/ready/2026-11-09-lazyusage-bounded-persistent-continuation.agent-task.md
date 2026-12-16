---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-09-lazyusage-bounded-persistent-continuation
title: "Deploy durable /lazyUsage execution inside the existing Odysseus lab backend"
status: ready
priority: high
task_type: skill-reliability
created_by: operator-directed-chatgpt
created_at: 2026-11-09T15:47:00+00:00
updated_at: 2026-11-10
executor: claude_subscription
execution_mode: backend-durable-opt-in-live-acceptance
execution_host: lab
requires_remote_compute: true
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: false
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: medium
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: dev
related_tasks:
  - 2026-09-28-persistent-blocked-route-rerouting-long-horizon
  - 2026-09-01-human-attention-wip-autonomous-dispatch
  - 2026-11-09-autonomous-blocker-reconciliation-and-opus-escalation
  - 2026-11-09-qualify-glm-and-glm-flash-on-lab-odysseus
  - 2026-10-01-sol-packet-efficiency
inputs:
  - AGENTS.md
  - .claude/skills/lazyUsage/SKILL.md
  - START-AGENTIC.md
  - config/initialising-prompts.yaml
  - docs/initialising-prompts/estate-queue-priority-execution-v2.md
  - scripts/agentic_portfolio.py
  - docs/aoteru-model-host-routing-contract.md
  - docs/subscription-model-currency-policy.md
  - docs/runtime-work-packages/2026-11-09-lab-glm-glm-flash-execution.md
  - config/estate.yaml
  - docs/aoteru-lab-first-operator-guide.md
allowed_paths:
  - .claude/skills/lazyUsage/**
  - config/**
  - src/**
  - routes/**
  - scripts/**
  - tests/**
  - docs/**
  - automation/review/**
  - evals/prompt-applications/**
  - evals/prompt-evolution/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*password*"
  - "**/*.pdf"
result_path: docs/runtime-work-packages/2026-11-09-lazyusage-lab-persistence-acceptance.md
verification_evidence:
  - result: "pass"
    commit_sha: "21f92aeda5ddcb415ef9413ac16923938c62e786"
    ref: "docs-only commit: git diff --check clean; 3 relative links resolve at this commit (lab, 2026-12-07)"
    verified_by: "controller (claude-opus-5-5), deterministic check on the lab"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Scoped to the evidence doc: Opus decision 2026-12-07 on PR #362 head 47ab6777 (Codex delivery 21f92aed): INDEPENDENT REVIEW APPROVE_AFTER_FIX; both fixes applied at 3ab339fe; Sol APPROVE. Condition satisfied: fixes 3ab339fe Sol-approved - chain complete under AGENTS.md Decision authority, recorded as approve."
  - ref: "sol-pr362-21f92aed-20261207"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "21f92aeda5ddcb415ef9413ac16923938c62e786"
    execution_id: "28df000f-619b-47c6-873e-d172a3f8f8ff"
    verdict: "CHANGES_REQUIRED"
    summary: "Sol on PR #362, 2026-12-07: CHANGES_REQUIRED (one P1, one P2) at head 47ab6777, which is tree-identical to this commit 21f92aed (both tree 4adc68b7, verified on the lab). The Opus fix round landed as child commit 3ab339fe (a different tree), which Sol APPROVED with one P2 and PR #362 merged."
  - ref: "opus-acceptance-20261209-bpc"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "21f92aeda5ddcb415ef9413ac16923938c62e786"
    execution_id: "28df000f-619b-47c6-873e-d172a3f8f8ff"
    verdict: "NOT_YET"
    summary: "Opus acceptance decision of 2026-12-09 on this delivery (the card's Progress check): NOT YET; its smallest next step is recorded verbatim above."
acceptance_decision:
  outcome: "not_yet"
  execution_id: "28df000f-619b-47c6-873e-d172a3f8f8ff"
  commit_sha: "21f92aeda5ddcb415ef9413ac16923938c62e786"
  review_ref: "sol-pr362-21f92aed-20261207"
  judge_ref: "opus-acceptance-20261209-bpc"
  next_step: "read-only first: join the lab journal's service starts to the ledger for runs f9653aa8, ea747c19 and b2551245 (whose Codex deliveries merged with cross-family review: f9653aa8 -> #364, ea747c19 -> #366 and #367, b2551245 -> #371; b2551245's separate sweep delivery 6e628b5b closed unmerged). If a merged delivery's activation spans a restart with the same run and execution ids and unchanged dispatch and paid-call counts, record it at result_path with the governance events already in the ledger, and state whether the stored 604,800 s wall-clock cap is authorised or must return to 4 h. Only if no qualifying restart is on record (one that spans an activation with the same run and execution ids and unchanged dispatch and paid-call counts), restart the service once, under control, during the next activation's write; if a restart is recorded but fails those checks, record why and restart once under control. The restart itself is an operator action: this dispatch records the evidence and requests the restart; the operator performs the controlled restart during the next activation's write."
  next_step_paths:
    - "docs/runtime-work-packages/2026-11-09-lazyusage-lab-persistence-acceptance.md"
---
## Plan (written 2026-11-26 by the controller; step 0 is to verify it against HEAD)
**Goal in one line.** Complete the single unproven item — WRITE-lane live acceptance of the already-deployed durable /lazyUsage backend — without rebuilding any delivered runtime.
**Already done / do not redo:** coordinator, durable runs surviving service restarts, budgets, park/resume, provider-limit parking, one-shot finalisation with recover path, window-aware dispatch and the delivery ledger are delivered and live on the lab (PRs #282 to #294 merged and deployed). Live run 0e999131 is parked only on the Codex weekly pool, which the controller state says resets 2026-11-27 21:13 GMT — that is a provider limit, not a defect. Do not re-implement, re-review or re-merge any of it.
**Steps:**
0. Verify at HEAD: PRs #282–#294 merged on `dev`, the deployed lab service version, the status of run 0e999131, and which queued tasks are write-lane eligible. If the live service does not match merged state, stop and report the mismatch; do not edit delivered code.
1. After the Codex reset (verify the actual reset time; never assume), resume 0e999131 or start one laptop-initiated activation that selects and completes at least one low-risk real eligible WRITE-lane queued task through the owning repo's preflight, lease, deterministic tests and independent verification (V3 route; no same-family GLM self-approval). Stop condition: correct status transition plus prompt-application trace in the delivery ledger.
2. Persistence proof on that same run: disconnect the laptop and confirm the lab job continues; restart the existing Odysseus service during the controlled run and confirm checkpoint recovery with no duplicate mutation, tool call or paid dispatch. Test: compare ledger/delivery counts before and after.
3. Governance spot-checks on live runs: a genuine protected human-only gate, Sol-quota parking while other independent work proceeds, unqualified GLM write refusal, stale HEAD/lease collision rejection, operator stop and budget exhaustion. Each check passes only with a recorded evidence event.
4. Write acceptance evidence, honest limitations and rollback state at result_path `docs/runtime-work-packages/2026-11-09-lazyusage-lab-persistence-acceptance.md`, naming service version, activation state and the actual task outcome. No unfinished run is labelled shipped.
**Done when:**
- One real write-lane task is delivered end-to-end from a client-disconnected, restart-surviving activation, with independent verification recorded.
- Every persistence and governance check has live evidence, or a precise blocker is written down.
- result_path reflects live deployment, not just merged code.
**Risks and stops:**
- If the reset does not restore capacity, park with a truthful retry condition; never manufacture a qualification or route unqualified GLM writes.
- If live acceptance exposes a genuine architecture blocker, record it exactly and keep the bounded manual /lazyUsage route; no second harness, no new privileged service, no auto-start, no silent budget renewal.
**Ordering note:** Step 1 is gated on the Codex pool reset (2026-11-27 21:13 GMT per controller state; verify). Steps 0, 3 preparation and 4 scaffolding can proceed now.

---


# Persistent /lazyUsage inside Odysseus, lab-first

## Operator decision, 2026-11-10

**Do not install or integrate a second agent harness.** Odysseus is the agent/task orchestration runtime. Deliver /lazyUsage as a **durable, opt-in backend job** on the existing Linux lab Odysseus service, not a laptop Claude session, a CLI Stop hook, or a second independent scheduler. The laptop only starts, inspects, pauses/resumes or stops a run. Once explicitly activated, eligible bounded work should proceed without requiring the laptop or chat session to remain connected.

Reuse the canonical /lazyUsage intent and active `estate-queue-priority-execution@v2` policy. Do not duplicate them into a new prompt register, task authority, memory store or runtime daemon. Keep the existing `~/.local/bin/claude-glm` with manual approval as a transitional *interactive* tool; do not confuse its manual permission path with permission for unattended backend writes. Assume Claude Code third-party Auto Mode classification remains unavailable. OpenCode, Hermes, ZCode, Pi, new skill-host frameworks and harness benchmarking are explicitly **out of scope**.

## Current evidence and gap

The 2026-11-09 lab activation proved skill discovery, lab-host three-repository frontier discovery and one bounded read-only Odysseus task. PR #258 added bounded continuation **instructions** to the skill. Neither establishes a process-independent /lazyUsage backend job: there is no demonstrated autonomous succession of real governed tasks after client disconnect or lab service restart. The previous task investigated /goal/Stop hooks but that cannot supply the required process-exit persistence.

The existing systemd-managed `odysseus-aoteru-lab.service` provides the lab service lifecycle; Odysseus owns repo authority, task/host/model routing, queues, state, leases and review. Identify and reuse its real background-job, execution and status primitives if present. Do not assume a particular scheduler or task-runner implementation until the current code and live service have been inspected.

The lab's GLM execution remains **read-only and not production-qualified** pending model-currency policy; GLM-Flash entitlement and write execution remain unproven. Reuse the separate GLM qualification task. Persistent execution may dispatch only actually qualified providers and task roles, including existing Codex/deterministic routes where eligible; it must not globally auto-approve Claude tools or manufacture GLM/Flash qualifications.

## Implementation order

1. **Reconcile live estate and authority.** Inspect the live `dev` HEAD, running lab service, existing scheduler/lifecycle, queues, active work/leases and related three-repo task paths. Run `aoteru preflight` (or authoritative backend equivalent) before changes. Resolve overlap with persistent blocked-route and human-attention tasks; enhance their actual existing primitives, not a second workflow engine. Check current /lazyUsage skill and active initializer. Retain the shipping-first priority.
2. **Durable, operator-controlled activation.** Add the smallest opt-in `start/status/stop/resume` surface through existing Odysseus backend/API/client mechanisms. On start, register a persistent bounded run record with caller/authority, selected initializer version, repo scope, budgets, active task and last checkpoint. A disconnect must not cancel the run. Disabling/stopping must prevent new dispatch, request bounded cancellation of in-flight work, and preserve audit and lease correctness. No auto-start by default, no always-on unlimited calls and no new privileged service.
3. **Backend continuation and checkpoints.** Use the lab service's existing lifecycle and persistent store to advance one governed task at a time: refresh the actual owner frontier, choose the cheapest adequate **qualified** route per /lazyUsage selection rules, preflight, check authority and applicable lease, dispatch, observe result, deterministically verify, request independent review only where required, reconcile task status and move to the next eligible item. Persist a compact checkpoint/owed-review record before and after meaningful transitions (not private transcripts or secrets). On service/process restart, resume an explicitly active run safely from durable records. Adopt idempotent dispatch/reconciliation so a crash cannot duplicate paid calls, PRs or mutations; where completion is uncertain, quarantine/reconcile rather than blindly replay.
4. **Partial blockers and budget guardrails.** Preserve the existing skill's bounded-session ceilings as initial defaults: a finite seven-day (604,800-second) backstop per activation, which is both the runtime default and the cap (`CEILINGS` in `src/lazy_usage_runtime.py`; overrides are capped at it) (merged in PR #317, which implemented the owner's 2026-11-26 instruction to remove deadlines and time limits by replacing the four-hour default with a finite backstop; the instruction does not name the seven-day value, and the Opus decision recorded in #423 ruled that it needs no separate owner confirmation), 12 paid calls, 150 total tool calls, eight consecutive no-delivery continuation turns and three repeats of the same failure. Enforce these at **runtime**, counting child work and restarts; terminal budget exhaustion requires fresh operator activation rather than silent renewal. Preserve manual stop, protected approvals, safety/ethics/security/finance/publication gates, owner-specific repository boundaries, current HEAD and write leases. Sol/other reviewer quota errors park only dependent verification with a truthful retry condition; dispatch other eligible work. Unknown quota is not verified capacity. No same-family GLM self-approval for independent reviews. Fail closed where no qualified autonomous write route exists; do not wait forever or repeatedly poll.
5. **Use the existing lab deployment.** Extend the existing systemd-supervised Odysseus service, not an external shell loop, scheduled Claude invocation, tmux session, Stop hook or second daemon. Keep the interface tailnet-only and the laptop as controller. Do not change user credentials or host policy without the requisite operator authority. Roll out disabled by default, prove bounded acceptance, independently review, merge into `dev`, deploy via the normal release process and record both code and activation rollback. Update the laptop /lazyUsage skill only where its entry-point wording must reflect backend dispatch. Keep the immutable initializer unchanged unless measured evidence requires a versioned evolution.

## Required live acceptance

- **Real delivery, not inventory:** a laptop-initiated /lazyUsage backend activation selects and completes at least one low-risk **real eligible queued task** through the owning repo's preflight, lease (if necessary), deterministic tests and independent verification, with evidence, correct status transition and prompt-application trace. A read-only arithmetic answer or a run that only lists queues is insufficient.
- **Persistence:** disconnect the laptop/client, then verify the activated lab job continues and delivers or advances independently. Restart the existing Odysseus service during a controlled disposable/low-risk run and verify status/checkpoint recovery with no duplicate mutation, tool call or paid model dispatch. Do not reboot the host without specific authorisation.
- **Governance:** demonstrate genuine protected human-only gate, stale `approval_required` metadata corrected through actual authority, Sol quota unavailable while other independent work proceeds, unqualified GLM write refusal, stale HEAD/lease collision rejection and correct provider/host selection.
- **Stop and cost:** demonstrate operator stop, pause/resume if supported by the existing lifecycle, exhausted budget, no eligible frontier, repeating-failure ceiling, process interruption, loss of transport and explicit cancellation. No orphan worker processes, unbounded restart loops or spent-call resets.
- **Deployment and evidence:** all relevant tests pass; a genuinely independent qualified verifier accepts the implementation; live deployment is explicitly confirmed (service version, activation state, health, worker route, actual task outcome), with rollback and honest limitations documented at `result_path`. A PR, doc-only instruction, locally installed skill, or simulated queue does **not** satisfy deployment.

## Stop rule

The backend run ends or pauses only for a recorded terminal state: authorised work exhausted, explicit operator stop, verified budget limit, genuine protected approval, or no currently qualified route with a bounded event-based recheck. Persist pending work and review debt; never label an incomplete task shipped. A finished activation does **not** automatically start another billable activation.

This task is shipped only after the real, lab-hosted, client-independent, restart-resilient backend loop is demonstrated and deployed. If existing Odysseus service architecture cannot perform it without a major redesign, record that precise technical blocker and preserve the current bounded manual /lazyUsage route rather than adding another harness.

## Controller evidence record (2026-11-28)

- **independent review + verification evidence** (by claude-opus-5-5 via controller, read-only, 2026-11-28): claude-opus-5-5 reviewed commits 14bdc71d/522f30e8 (merged PR #295): **APPROVE** — the exit-zero-prose verification hole is genuinely closed (`worker_finalize_attested` dropped, `verify_attempt` no longer accepts prose), docs state not-shipped and every ledger row says owed. Deterministic suites passed on the current lab tree (10,969 on 2026-11-26). The card's own remaining acceptance (a real end-to-end write-lane activation with live governance demos) is still owed and gated on provider quota.
- Commit: `14bdc71d, 522f30e8`
- Full findings: `automation/review/agent-tasks/review-receipts/REVIEW-opus-4debts-20261128.md` (Opus 5.5).
- Acceptance of this card follows AGENTS.md "Decision authority"; the Opus decision of 2026-12-09 left it NOT_YET, so acceptance remains open (the next step is recorded above).

## Progress check (2026-12-09, Opus acceptance decision: NOT YET)

- Delivered so far: PR #362 merge ed9ce47cb4d1a8f2f3431596f1f3819e20cc64b2 (head 3ab339fe): 30 Nov live recheck (deployed b87720ae; activation a44c5389 advanced between client requests).
- Unmet done-when criteria: one real write-lane task delivered end-to-end from a client-disconnected, restart-surviving activation with independent verification recorded; live events for GLM write refusal, stale HEAD or lease collision, and Sol-quota parking.
- Smallest next step (this is what the card's next dispatch does): read-only first: join the lab journal's service starts to the ledger for runs f9653aa8, ea747c19 and b2551245 (whose Codex deliveries merged with cross-family review: f9653aa8 -> #364, ea747c19 -> #366 and #367, b2551245 -> #371; b2551245's separate sweep delivery 6e628b5b closed unmerged). If a merged delivery's activation spans a restart with the same run and execution ids and unchanged dispatch and paid-call counts, record it at result_path with the governance events already in the ledger, and state whether the stored 604,800 s wall-clock cap is authorised or must return to 4 h. Only if no qualifying restart is on record (one that spans an activation with the same run and execution ids and unchanged dispatch and paid-call counts), restart the service once, under control, during the next activation's write; if a restart is recorded but fails those checks, record why and restart once under control.

## Progress check (2026-12-14)

- The 2026-12-09 Opus acceptance decision NOT YET is recorded as `acceptance_decision` (finding N; legacy binding, finding S: the ledger entry has no delivery sha, so the unique owner_acceptance debt's commit 21f92aed is the bound commit; tree-identical to PR #362 head 47ab6777, which Sol reviewed). The next dispatch implements only the recorded next step, inside `next_step_paths`: the evidence join and its record, and the restart request if the journal shows no qualifying restart. The recorded step's restart instruction is carried out by the operator as a controlled action during the next activation's write; the dispatch itself is read-only plus the record.
