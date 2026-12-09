---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-29-mobile-complete-owner-surface
title: "Make every human-only residue item solvable from the owner's phone (parser ranges, acceptance requests, S-labelled merge/supersede execution)"
status: ready
priority: high
task_type: implementation
created_by: operator-directed-claude-code
created_at: 2026-11-29
updated_at: 2026-11-29
executor: codex
execution_mode: backend-integration-and-live-qualification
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
  - 2026-11-26-mechanical-verification-and-advisor-acceptance
  - 2026-11-26-claude-lane-credential-refresh-resilience
inputs:
  - src/owner_inbox.py
  - src/owner_inbox_runtime.py
  - src/owner_ledger.py
  - AGENTS.md
allowed_paths:
  - src/**
  - routes/**
  - tests/**
  - docs/**
  - automation/review/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*token*"
  - "**/*password*"
result_path: automation/review/2026-11-29-mobile-complete-surface-handoff.md
verification_evidence:
  - result: "pass"
    commit_sha: "76da90ade3f3ff7260e2903e7fbc6c5c4d07a44a"
    ref: "lab /tmp/debtsuites-20261207/76da90ade3.log: 11003 passed, 0 failed; published tree-identical as PR #359 head d48f7f4c (tree 050574c7), merged f3143f3d8c77e74f2a4812e673a60a930b92ee50"
    verified_by: "controller (claude-opus-5-5), 2026-12-07: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Opus MERGE judgement of 2026-12-02 on PR #359 head d48f7f4c (tree-identical to lab 76da90ad), scoped to the parser slice (plan step 1 and ack recovery); it rebutted Sol's two P1s on the merits. Conditions owed: name the applied labels in partial-failure replies; count failed reminder sends as tries."
---

## Evidence (observed live 2026-11-29)

The owner's directive: all human-only residue must be solvable through mobile. Gaps
observed in the live inbox state and unhandled-message log (2026-11-29 ~14:4xZ):

1. The owner replied `approve O1-O8` on a phone topic; the labelled-reply parser did not
   understand the RANGE form, nor `approve 07: odysseus staged` (label+title form), nor
   `@0049:3 O1` (message-reference form). Nine owner messages sit unhandled. Range and
   title forms must parse; every unhandled owner message must at least ack with the
   exact accepted formats.
2. Acceptance requests (delivered work awaiting owner acceptance, e.g. the
   `delivered_pending_acceptance` and accepted-unproven cards) are never posted to the
   phone — the owner cannot accept what they never see.
3. Merge decisions on owner-gated repositories (e.g. obsidian-PhD PR #708, Sol-APPROVED)
   and supersede decisions (e.g. the prepared j1-gate1 payload resting on no delivery)
   have no phone path; the owner must use a laptop session or the GitHub app with no
   ledger record.
4. O2/O3/O6 were approved in-session (blocks on dev) while their inbox items still show
   `open` — re-adjudication must reconcile without hand-editing state.

Already mobile-solvable and NOT in scope: labelled per-item approvals (P1 pending),
PhD #708 via the GitHub mobile app (one tap, works today), daily checklist.

## Plan (written 2026-11-29 by the controller; step 0 is to verify it against HEAD)

**Goal in one line.** Close every mobile gap: parse what the owner actually types, post
acceptance/merge/supersede decisions as labelled items, execute approved merge/supersede
decisions via the controller, and reconcile session-approved items.

**Steps:**
0. Verify file/symbol claims against HEAD (reply-parser module and functions, ledger
   record shape, inbox candidate eligibility).
1. Reply parser: support ranges (`O1-O8`, `P1,P3`), `label: title` confirmation forms,
   and ack-unparsed with the exact accepted formats; all-or-nothing batch rule (a
   protected item in a range refuses the whole message) carries over from multi-decision.
2. Acceptance requests become inbox candidates: posted as labelled items per repo topic,
   ranked by due age; labelled `accept <label>` records an owner acceptance decision in
   the ledger bound to the card scope; the card edit itself stays a governed docs PR
   (controller path), never backend-written.
3. S-labelled execution items for owner-gated mechanical actions: merge a named PR,
   execute a named supersede payload. Owner labelled approval → controller executes →
   outcome recorded in the ledger with the executed ref. Destructive/credential actions
   stay excluded.
4. Credential-gate-class decisions (card #326 class) post as approval items when they
   reach a decision point, with options stated in the card context.
5. Reconciliation: on next adjudication, items whose cards carry valid `approval:` blocks
   flip `open` → `answered` without owner re-reply; no state hand-edits.
6. Tests: parser forms (range, title, reference, batch-with-protected), acceptance
   posting eligibility, S-execution ledger binding, reconciliation idempotence. No
   network in unit tests.
7. Live proof: one real acceptance request and one S-item posted; owner (or controller
   replay) resolves them; ledger entries recorded; O2/O3/O6 reconcile on their next
   adjudication.

**Done-when:** lab suite green on the delivery commit; step-6 tests pass; live proof
recorded; unhandled-message log shows acks for the nine historical messages' formats.

**Stops:** no advisor auto-approval (D1 still separate and owner-gated); no destructive,
financial or credential-bearing execution via S-items; acceptance never flips
verification/review debts — those stay owed; a failed merge/supersede execution records
the failure, never a silent success.

**Owner debts:** none to implement; the S-items themselves are owner decisions.

**Ordering:** behind the three fix-round cards (PRs #349-#351) and ahead of routine
recon; the parser fix (step 1) may land as its own small PR first.

## Progress check (2026-12-07, Opus acceptance decision: NOT YET)

- Delivered so far: PR #359 merge f3143f3d8c77e74f2a4812e673a60a930b92ee50 (head d48f7f4c = lab 76da90ad): parser slice (ranges, title, reference, ack formats), 456 inbox and ledger tests.
- Unmet done-when criteria: step-6 tests (acceptance-posting eligibility, S-execution ledger binding, reconciliation idempotence); the live proof; live acks for the nine historical messages (only a synthetic replay exists).
- Smallest next step (this is what the next dispatch of this card does): dispatch plan steps 2-5 with their tests plus the two owed review conditions, deploy, then record the step-7 live proof and the live acknowledgements.
