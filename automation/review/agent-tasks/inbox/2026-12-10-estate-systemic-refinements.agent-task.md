---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-10-estate-systemic-refinements
title: "Consolidate and verify the interconnected repository estate"
status: inbox
priority: high
task_type: orchestration
created_by: chatgpt
created_at: 2026-12-10
updated_at: 2026-12-10
executor: claude_subscription
execution_mode: staged-loop
architecture: single-plus-verifier
architecture_rationale: "One coordinator maintains a bounded cross-repository frontier; qualified workers perform separable checks and implementation, with independent acceptance under live authority."
single_agent_baseline: "One coordinator reconciles existing work, implements or delegates the smallest eligible changes, and verifies each stage without creating another control plane."
execution_host: laptop
context_budget: high
coordination_reason: "Shared policy, privacy boundaries, runtime verification, and domain dependencies span multiple repositories."
requires_remote_compute: true
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: false
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: high
approval_required: true
source_traceability_required: true
repo: tyecam1/odysseus
branch: ""
inputs:
  - AGENTS.md
  - docs/aoteru-repository-ownership-trajectory.md
  - docs/aoteru-model-host-routing-contract.md
  - docs/subscription-model-currency-policy.md
  - docs/initialising-prompt-register.md
  - config/estate.yaml
  - live owner queues, contracts, implementation, branches and acceptance evidence
outputs:
  - reconciled ownership and authority
  - public/private configuration separation and verified isolation
  - representative real-path capability verification
  - reduced operational and context overhead
  - evidence-backed task selection and comparative evaluation
  - owner-local disposition of domain-specific refinements
result_path: ""
review_report_path: ""
operator_decision_path: ""
supersedes: []
duplicates: []
notes: "Refinement intake, not permission to interrupt shipping-first or widen authority. Protected actions require their existing explicit gates; ordinary engineering acceptance follows current estate-wide authority."
---

# Objective

Increase verified useful output across the estate while reducing maintenance, context, execution and human-attention overhead. Preserve the existing multi-repository architecture and its separation of knowledge, execution and empirical evidence authority.

## Stage 0: reconcile before creating work

Inspect live default branches, active work branches, open PRs, owner queues, current contracts, capability ledgers and real runtime evidence. Search for existing accepted or completed work addressing each finding. Reuse, amend or supersede existing work under its owner; create child cards only for genuinely uncovered, independently deliverable scope. Keep one owner, one task identity and one acceptance record per outcome. Do not create a parallel programme queue, dashboard, router, lease mechanism, or evaluation registry.

Treat the following as reconnaissance findings from 2026-12-10, not immutable truth. Reproduce or reject each with current evidence. Record baseline measurements and rank by actual risk, dependency unlock, output benefit, cost and maintenance burden. Apply the existing shipping-first rule: safety/correctness issues and essential delivery dependencies may precede accepted backlog work; optional refinements wait.

## Immediate shipping dependency: close verified infrastructure weaknesses (operator, 2026-12-10)

This is the first delivery slice, ahead of discretionary estate refinements. The operator requested resolution, not another audit. Reconcile live HEAD, deployment and existing cards; execute or route the smallest remaining increment under its existing owner, then verify actual closure. Do not create duplicate implementation cards for the parallel, blocker, merge-pipeline or branch-reconciliation work. Existing protected permissions and the inbox admission process still apply; ordinary engineering must not wait for a redundant human decision.

| Weakness | Existing owner / evidence | Closure evidence |
|---|---|---|
| Lab GitHub read and push authentication (finding O) | `automation/review/2026-12-01-lazyusage-refinement-proposals.md`; #395, #399 | Operator performs interactive credential repair on lab. Agent checks API access to each authorised repo and branch publication from the actual service/worker user and environment, not merely the interactive shell. Reuse provider health state to distinguish read vs write authentication failures, emit one deduplicated owner alert, re-probe when credentials change and resume safely. Never inspect, print, copy, commit or request raw tokens; no credential or permission mutation by agent. Exercise a normal authorised scoped branch push, not protected branches. |
| Exact-commit verification and repeated work | #388, #389, #390, #392; existing C2–C4 and blocker cards | Preserve exact delivery, execution and reviewed-head binding; reconcile tree-identical publications with proof and separately verify changed integration heads. Resolve outstanding C3 verification debt via its existing owner and acceptance chain, without falsely marking the original failed delivery passed. Demonstrate no reimplementation on metadata changes, no stale/replayed decision, correct continuation after NOT YET, and no genuine approval gate bypass. |
| False human dependencies | Existing blocker reconciliation card; #396 | Reconcile the open amendment against current ready card and live debts. Exercise routine merge/acceptance/closure, provider recovery, ordinary engineering and one real protected owner gate; show an actual eligible task proceeds without a human decision. Route only necessary protected asks to the existing owner inbox; continue independent work. |
| Parallel dispatch and liveness | Existing parallel-window card; #395, #398, #399, liveness #323 and swarm #391 | Finish exact-head review of #399; keep cap off until acceptance. Complete advisory ownership and stop/crash/restart fault tests before concurrency above one. Demonstrate bounded read-only concurrency, atomic resource/lease fences, no replay or overspend, correct parking/re-admission and rollback. A write canary requires independently qualified lanes or reviewed reservation changes. Compare accepted delivery throughput and human interventions to serial baseline. No premature opt-in. |
| Merge pipeline activation | C1 #360, C2 #380, C3 #381, C4 #382, evidence #390 | Reconcile outstanding per-stage acceptance and N1–N7 enablement conditions. Test union of stacked stages' suites, named-stage assertions, live PR visibility after auth repair, owner veto, protected action rejection, audit and rollback. Qualify dry-run before any authorised live canary; no unconditional enablement or weakening of required checks. |
| Branch fragmentation and stale queue visibility | #385, existing reconciliation/scheduler; finding E | Reconcile current heads and unpushed/remote divergence using existing owner-local procedures. Implement non-destructive periodic reconciliation only through existing scheduler and authority. Verify fresh eligible queue visibility after merge, exact-head checks, preservation of unmerged work, recovery evidence and one real reconciliation; no destructive cleanup or force-push without approval. |

Also re-evaluate findings A–Q in the existing refinement-proposals document and later R/S against live fixes and cards. Prioritise reproduced shipping blockers, including parked-provider re-probe, no-delivery accounting, stacked-stage tests (P), and systemd timing flake (Q). Diagnose Q rather than hide failures with blanket retries or exclusions. Preserve existing test evidence; do not reopen resolved defects. For any residual without an owner, add only one bounded work increment to the relevant existing card or a narrowly scoped child if truly independent.

**Execution:** use existing preflight and qualified workers; prefer deterministic checks and cheap parallel reconnaissance, use the current authenticated Opus at medium effort for consequential unresolved adjudication under the routing contract, and the current qualified implementation lane for scoped writes. Independent exact-head Sol verification and Opus decision remain binding. Record per-weakness evidence in the existing task/PR/provider-health surfaces, not another tracker. A linked work item is not a resolved blocker. Before declaring this slice shipped, every weakness must be either real-path verified and accepted, or explicitly outstanding with an exact residual dependency, responsible owner and event-based recheck. Only the former counts as resolved. Operator credential intervention is the currently evidenced infrastructure-only human action; confirm additional protected requests from live evidence, never infer them from old card metadata.

## Stage 1: authority and privacy (P0)

- Reconcile the estate-wide decision authority in Odysseus AGENTS.md with superseded single-model merge instructions or conflicting local contracts. Preserve research, authorship, consent, security and other protected human gates. Add narrow deterministic drift tests against live canonical references; do not copy entire policies.
- Audit public repository configuration, history, task cards, prompts, telemetry, fixtures and PR-facing material for private deployment identifiers and cross-domain data exposure. Use public-safe templates plus a private local deployment overlay; validate redaction, default-deny isolation, and clean-install compatibility. Never reproduce sensitive findings in public reports. Route detailed findings to an authorised private owner. Do not rewrite history, rotate credentials, change security permissions or delete data without specific approval.
- Reduce repeated active instructions and historical comments in configuration. Keep current operational state distinct from append-only provenance. Preserve existing authority and compatibility.

## Stage 2: capability and reliability verification (P1)

- Distinguish implementation, health, verification freshness, host qualification and live eligibility. Exercise high-value end-to-end paths first: dispatch, lease enforcement, interrupted execution recovery, idempotency, model failover, domain isolation, actual result return and acceptance. Reuse existing canaries and capability ledgers; capture exact commit/runtime/check evidence and expiry criteria. Do not claim live success from code inspection.
- Reconcile host qualification, degraded-state reporting, backup/restore and upstream versus estate-specific deployment requirements. Test recovery using non-destructive isolated fixtures. Keep worker/runtime authority central.
- Request owner-local verification of the PhD capability ledger and compact generated task-specific views. At reconnaissance the ledger contained 85 entries (61 implemented, 83 unknown health, 81 unknown freshness); re-count from live data rather than treating these as failure counts. Establish a representative workload-based coverage target and record untested paths explicitly.

## Stage 3: useful output and simplification (P1)

- Extend existing selection logic only if measurement justifies it: prefer work that unlocks dependencies, advances parent outcomes, resolves consequential uncertainty or saves human attention, accounting for execution, verification and maintenance cost. Compare with the incumbent on representative backlog snapshots.
- Reuse existing dependency/provenance edges to identify the smallest invalidated downstream scope after a source, policy, qualification or preference changes. Test stale-artifact detection, revalidation and supersession; distinguish active state from history. Avoid inventing a graph platform.
- Measure context/instruction duplication, generated artifacts and clone overhead; remove redundant mechanisms only after replacement parity, authority checks and required approval. Prefer compact pointer-first context and selective tool loading.
- Keep existing accepted delivery work moving. Refer PhD research-output prioritisation (claim/evidence traceability, unresolved assumptions, experiment readiness, author-only decisions) to its own queue. Reconcile experiment identities across the research vault and measurement software with owner-approved protocols; preserve synthetic/empirical separation and raw data boundaries. Do not change scientific meaning or claim hardware validation.
- Refer personal-domain capture and preference refinement to its own queue: reuse capture, interpretation, classification, preference inference, application and feedback patterns for design/media/household workflows, without conflating raw observations with inferred preferences or adding a heavy store.

## Stage 4: measured improvement (P2)

Use the existing prompt register, evaluation traces and routing telemetry. Compare incumbent and candidate routes/prompts on matched representative tasks with independent criteria and protected invariants. Track accepted output, escaped defects, rework, human interventions, tokens/cost, time and maintenance overhead. For PhD use time to scientific deliverable as an owner-local outcome. Self-ratings are diagnostic, not proof. Preserve immutable versions and only promote evidence-supported changes. Defer speculative new features and any refinement that fails to demonstrate value.

## Execution and acceptance

Use live preflight, qualified worker routes, existing write leases and bounded per-repository worktrees. Parallelise only independent read-only checks or separately leased work. Resolve model identity and effort through the live routing/currency policy; no fixed model versions. Follow the current deterministic checks -> independent Sol verification -> Opus decision chain where applicable; do not self-authorise protected actions or consume ultrareview without explicit permission.

Each work unit must have an identified owner, measured baseline or explicit missing baseline, expected result, smallest change, relevant tests and evidence-linked disposition. Continue unaffected eligible work on route or host failure; record exact blockers and event-based rechecks through existing mechanisms. No new audit series or duplicated state. Close only when each finding is verified and either resolved with accepted evidence, linked to an existing owner task, rejected with evidence, or deferred with a justified priority and dependency. Linked/deferred work is not represented as shipped. Final synthesis must distinguish measured improvements from proposals, and identify remaining protected decisions without exposing private details.
