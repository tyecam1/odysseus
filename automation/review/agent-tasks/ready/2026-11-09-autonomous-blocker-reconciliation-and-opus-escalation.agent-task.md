---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-09-autonomous-blocker-reconciliation-and-opus-escalation
title: "Resolve legacy blockers autonomously and qualify bounded Opus-medium adjudication"
status: ready
priority: high
task_type: orchestration-reliability
created_by: operator-directed-chatgpt
created_at: 2026-11-09T12:31:00+00:00
updated_at: 2026-12-10
executor: codex
execution_mode: single-delivery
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
  - 2026-09-01-human-attention-wip-autonomous-dispatch
  - 2026-09-13-operating-contract-model-role-evaluation-system
allowed_paths:
  - src/lazy_usage_runtime.py
  - tests/test_lazy_usage_runtime.py
forbidden_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
verification_evidence:
  - result: "pass"
    commit_sha: "22bd60b1d83a35e0b9fdadc8389efa6376b3afe0"
    ref: "lab suite at exactly this lab delivery commit (execution 7c1b10ba, run 275a0973; published tree-identical as PR #388 head 9faa27f4): 11239 passed, 47 skipped, 5 xfailed, exit 0. After the update from dev with #389, the merged head a1cae898 (tree-identical to lab ab4aafd5): 11240 passed, exit 0; merged as cd5f81fa."
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "22bd60b1d83a35e0b9fdadc8389efa6376b3afe0"
    ref: "Opus decision 2026-12-10 on PR #388 head 9faa27f4 (tree-identical to this commit): MERGE, conditional on merging #389 first and updating #388 from dev, cross-family to the Codex author. The updated head a1cae898 then passed the full lab suite (11240) and merged as cd5f81fa. Sol (gpt-6.2-sol) on 9faa27f4: CHANGES_REQUIRED (3 P1), adjudicated: the verified_now branch is pre-existing and only narrowed; requeue before an acceptance debt exists is the card's step 2; the Sol citation is not a gate weakness."
---

## Current increment (2026-12-10): a NOT YET acceptance re-queues its next step (finding N)

Source: finding N in `automation/review/2026-12-01-lazyusage-refinement-proposals.md`. The design comes from a Sol (gpt-6.2-sol) consultation of 2026-12-10, applied by the controller. This increment supersedes the plan below for this dispatch; the plan is kept as history.

**Goal.** When the Opus acceptance decision on a delivered card is NOT YET with a runnable next step, the card becomes a dispatchable implementation increment again. This adds no new debt type and weakens no genuine owner gate.

**Steps.**
1. Card field: a structured `acceptance_decision` on the same ready card. It holds `outcome: not_yet`, the decided delivery's `execution_id` and reviewed `commit_sha` (40 characters), `review_ref` and `judge_ref`, a `next_step`, and `next_step_paths` (each inside the card's `allowed_paths`). The controller's existing central card-evidence change writes this field, as it already writes `verification_evidence` and `review_evidence`. The worker implements reading and validation only. `acceptance_evidence` stays for positive acceptance only.
2. Validation, applied in `_resolve_met_debts()` and wherever verification debt is converted (so reconciliation cannot recreate a retired debt):
   - `review_ref` resolves to a `review_evidence` entry on the card from a Sol reviewer at the same `commit_sha`, and `judge_ref` to a recorded Opus (`claude-opus-*`) decision for the same delivery;
   - the debt is the `acceptance_after_verification` debt at the owner_acceptance gate for the ledger entry whose `execution_id` equals the decision's. A debt at the owner_approval gate and a protected handoff are never retired;
   - `next_step` is non-empty and every `next_step_paths` entry lies inside `allowed_paths`.
   Only then is that one debt retired. Leave `_recent_blocker()` unchanged; `card_revision()` already sees the frontmatter change.
3. `_task()` scopes the worker objective to `next_step` only while the card's ledger entry still names the decided `execution_id`. After a later delivery, the same decision is inert even if the sha repeats.

**Done when.**
- A card with a validated NOT YET decision reaches normal Codex preflight on the same card, with the worker objective scoped to its next step (regression test).
- Regression tests show each of these leaves its gate in force:
  - a decision whose references do not resolve to a recorded Sol review and Opus decision for that delivery: owner_acceptance, owner_approval and protected handoff all stay;
  - a stale decision (another `execution_id`), and a replay after a later delivery of the same sha;
  - a `next_step_paths` entry outside `allowed_paths`;
  - a genuine owner gate with no decision.
- The full lab suite passes, and the delivery goes through the existing chain (deterministic checks, the newest Sol, the Opus decision). After merge, the controller confirms with one scoped activation that this card is no longer skipped as `no_deliverable_surface` or `write_scope_missing`.

**Stops.** No change to protected gates, approval tokens or the merge pipeline; no new card or debt type.

## Plan (drafted 2026-11-26 by GLM-5.3, same-family GLM and not a verdict; step 0 is to verify it against HEAD)
**Goal in one line.** Recheck blocked/ready/human-gated cards and autonomously resolve, reroute or retire them, qualifying Opus-medium adjudication only within existing authority.
**Already done / do not redo:** nothing recorded beyond the preference already written in Odysseus `AGENTS.md` and `START-AGENTIC.md` (opus at medium effort; no new router, model pin or protected-approval bypass).
**Steps:**
0. Grep HEAD for `AGENTS.md`, `START-AGENTIC.md`, the `2026-09-01-human-attention-wip-autonomous-dispatch` task, the model-role evaluation task, and `blocked`/`ready` queues across Odysseus, Misumi and PhD; correct this plan.
1. Inventory blocked/ready/human-gated cards; compare file location, declared status, live dependencies/PRs, permissions, runtime availability, acceptance evidence. Test: inventory exists with evidence pointer per card; no stale `blocked_reason` assumed.
2. Classify each card into one of the six tags with evidence pointer and next recheck event. Test: every inventoried card carries tag + pointer; `executor: human` not treated as proof.
3. Ship the smallest legal remedy inside each owner queue (fix access/configuration, retrieve evidence, close/reclassify stale cards). Test: queue updates match acceptance evidence; cross-repo access stays read-only.
4. Check live provider/CLI/model-currency evidence for an authenticated `opus` medium-effort route; if none, record the qualification gap and implement the minimum compliant integration under the existing router. Test: no claim that the Codex-only paid router supports Opus; Opus calls de-duplicated on work-item ID plus evidence revision.
5. Run a pilot sample covering the five required cases with qualified independent verification. Test: results and evidence recorded per owner.
**Done when (original plan; this dispatch uses the current increment's done-when above):**
- Every stale/genuine card is resolved, rerouted, retired or classified `protected_human_gate` with a minimal decision packet only after no permitted route suffices
- Opus qualification either demonstrated via an authorised route or the integration gap explicitly recorded
**Risks and stops:**
- Writes inside Misumi/PhD owner repositories are owner-only: stop and record a protected_handoff
- Never fabricate consent, permissions, safety clearance or research claims; protected approvals are owner-only

---

# Autonomous blocker reconciliation and bounded Opus adjudication

## Operator instruction

Minimise attention spent on false or routine human blockers. Existing blocked
work must be rechecked and autonomously resolved, rerouted or retired where
permitted, rather than parked indefinitely. Prefer authenticated Claude Opus
`opus` at **medium effort** for consequential unresolved adjudication after a
cheap evidence check. This preference is recorded in Odysseus `AGENTS.md`
and the `START-AGENTIC.md` entry point; it does not authorise a new router,
model-version pin or bypass of protected approvals.

## Scope and ownership

Extend the **existing** Odysseus portfolio/queue observation and central
routing/worker contracts. The existing
`2026-09-01-human-attention-wip-autonomous-dispatch` task owns the broader
operating-loop ambition; this card is its narrow unblock/acceptance slice,
not a second controller. Reuse the model-role evaluation task for learning
and comparison. Keep PhD and Misumi decisions and file mutations inside
their respective owner repositories; cross-repository discovery is read-only
until their existing authority and preflight allow a write.

## Implementation sequence

1. **Reconcile reality.** Inventory the current `blocked`, `ready` and
   human-gated cards across Odysseus, Misumi and PhD. Compare file location,
   declared status, live dependencies/PRs, permissions, runtime availability
   and existing acceptance evidence. Do not assume an old `blocked_reason`
   is still true.
2. **Classify each claim:** `obsolete_or_superseded`,
   `already_delivered`, `agent_resolvable`,
   `temporary_external_dependency`, `reasoning_adjudication`, or
   `protected_human_gate`. Give an evidence pointer and next recheck event.
   A tag such as `executor: human` is not itself proof of a human-only gate.
3. **Ship the smallest legal remedy.** Where safe and within existing
   authority, fix access/configuration, retrieve public evidence, choose a
   qualified substitute, complete verification, or close/reclassify stale cards
   in their owner queue. For genuinely protected approval, prepare the exact
   minimal decision packet only after proving no permitted route suffices;
   never fabricate consent, permissions, safety clearance or a research claim.
4. **Qualify Opus as an adjudicator.** Inspect live provider/CLI/model-currency
   evidence. Use the current authenticated Claude Code `opus` rolling alias,
   **medium effort**, for a bounded unresolved high-value case if the route is
   already authorised and verified. If no Odysseus-approved Opus path exists,
   explicitly record the integration/qualification gap, continue with
   qualified alternatives, and implement the minimum compliant integration
   under the existing router with normal approval and regression gates.
   Do not claim the current Codex-only paid router supports Opus.
5. **Avoid loops.** Reconsider a blocked decision only on a meaningful
   dependency/evidence revision or a bounded scheduled recheck; de-duplicate
   escalation on work-item ID plus evidence revision. Do not repeatedly spend
   Opus calls on the same frozen facts or ask the human the same question.
6. **Pilot and reconcile.** Exercise a representative sample containing
   stale/superseded work, a routine repair, a conceptual ambiguity, a genuinely
   protected human action, and a provider/unreachable route. Run qualified
   independent verification, preserve leases and evidence, and update each
   owner's existing queue status only where the acceptance evidence warrants.

## Acceptance

- Live cross-repository blocker inventory identifies true and false blockers
  with source/revision and next-recheck events; at least six representative
  cases are independently verified. Do not equate sample size with coverage
  of the whole backlog.
- At least one real low-risk agent-resolvable blocked task is **completed and
  closed** through the existing preflight, permission, lease and verification
  path; a status-only move is insufficient.
- At least one genuine protected action remains gated in a regression test,
  while a stale false-positive human gate is resolved without operator
  involvement.
- Opus `opus` medium adjudication is observed with effective model, permission
  and usage evidence, **or** explicitly remains unqualified with an actionable
  route gap. Never mark the route accepted on a textual model reference alone.
- No duplicate queue, router, permission authority, credential store or
  research-evidence authority is introduced. Existing tests and an independent
  review pass before applicable merge/deployment.
- Record delivered, superseded, pending external, actually human-only and
  remaining unqualified-route counts. Continue eligible work rather than
  treating the residual queue as an operator to-do list.

## Stop rule

Stop this bounded implementation when the pilot and regression gates pass,
record the remaining evidence-based blockers, and return to shipping-first
execution. Expand scope only if a demonstrated failure affects the active
delivery path. The full legacy backlog remains owned by its existing queues.

## Progress check (2026-12-10)

- The increment is merged (#388) and deployed on the lab (`deploy/dev-20261210c`). The card was dispatched by a scoped activation the same day (execution 7c1b10ba), confirming it is no longer skipped as `no_deliverable_surface` or `write_scope_missing`.
- Next evidence item: one card carrying a validated `acceptance_decision` reaches Codex preflight live. Acceptance against the full done-when stays with the Opus acceptance decision.


## Regression case: false human dependencies in repository maintenance (2026-12-10)

Operator-directed follow-up to a live PR and permission review. The existing 2026-12-02 decision chain and 2026-11-09 autonomous-blocker preference already establish the intended outcome; the remaining defect is inconsistent application and enforcement across owner repositories. This is a follow-on regression case, not a replacement for the current increment or a new controller.

- Distinguish authority to record established facts, faithfully codify explicit operator feedback, reconcile non-semantic conflicts, and archive obsolete work from authority to make scientific, ethical, personal-preference or externally binding decisions. A protected path, stale approval flag, failed check or conflicted stack is not by itself evidence of irreducible human judgement. Honour existing enforcement until a reviewed owner-scoped policy change is authorised; never bypass protection.
- Reconcile current owner contracts with central decision authority. Propose the smallest bounded append-only factual-log and explicit-instruction capture routes where necessary; preserve human-authored material and evidence provenance. Separate inferred preferences, semantic changes and canonical research/evidence promotion for genuine owner judgement.
- Resolve routine PR dependency stacks, conflicts, superseded rules and expired opportunities through the existing owner queues and deterministic checks -> newest Sol verification -> newest Opus decision chain. Verify exact heads, CI and integration. Preserve branch protection, leases and task-specific gates. Do not elevate the central policy above protected owner-domain authority without an explicit scoped change.
- A sensitive historical disclosure or externally facing scientific communication remains protected. Agents should establish remediation feasibility, prepare non-destructive migration and verify prerequisites without publishing private content or making external commitments. Escalate only the minimal residual approval.
- Regression acceptance: show a real factual-log or previously instructed preference-capture case and a routine conflict/expiry case resolved or prepared for the exact bounded policy change without repetitive operator review; show a substantive research judgement and destructive/security/external-action case remain gated. Record before/after operator decision counts, blockers, disposition, exact evidence and event-based recheck. Reuse the existing task evidence and tests. No new queue, debt type or policy duplication. Detailed owner-specific cases remain private and should be read through authorised owner-repository access only.
