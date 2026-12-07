---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-post-verification-closure-pipeline
title: "Post-verification closure pipeline: open PRs stop piling up — lazyUsage progresses unfinished ones and merges finished ones on the verdict chain"
status: blocked
blocked_by: 2026-12-01-pipeline-c4-owner-veto-audit
priority: high
task_type: design-and-staged-implementation
created_by: operator-directed-claude-code
created_at: 2026-12-01
updated_at: 2026-12-01
executor: codex
execution_mode: staged-design-then-opt-in-implementation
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
  - 2026-12-01-open-pr-reconciliation-sweep
  - 2026-11-29-mobile-complete-owner-surface
  - 2026-12-01-pipeline-c1-merge-evaluator
  - 2026-12-01-pipeline-c2-fix-round-converter
  - 2026-12-01-pipeline-c3-visibility-backfill
  - 2026-12-01-pipeline-c4-owner-veto-audit
inputs:
  - AGENTS.md
  - docs/aoteru-model-host-routing-contract.md
allowed_paths:
  - src/**
  - routes/**
  - config/**
  - tests/**
  - docs/**
  - automation/review/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*token*"
  - "**/*password*"
result_path: docs/runtime-work-packages/2026-12-01-post-verification-closure.md
---

> **Blocked (2026-12-02).** Umbrella design only. It is never dispatched as one build task; the work is the C1-C4 cards. It stays in blocked/ until all four are done, then closes as done. The blocked_by entry names C4 only because the field holds one id.

## Governing plan (authored by claude-opus-5-5 on operator direction, 2026-12-01)

**Mechanism.** One post-verification stage inside the lazyUsage runtime — a
**merge-eligibility evaluator** at tranche end (and sweep tick) per delivery/open PR:
re-check the verdict chain (suite green at exact PR-head commit, independent-review
verdict present, no protected gates), consult a per-repo **merge-policy table**
(odysseus/misumi = autonomous under standing grant; obsidian-PhD and misumi owner-docs =
owner-tap), emit exactly MERGE / FIX / OWNER_TAP / PARK+debt. MERGE executes through the
laptop Git Data API publisher, posts the citing PR comment, appends the ledger event. A
**verdict-to-fix-round converter** hooks the review stage: CHANGES_REQUIRED not judged
redundant becomes a bounded follow-up dispatch (max 2 rounds). **Queue-visibility
backfill** writes delivered-but-unmerged PRs into the per-repo ledger (PhD embedded
cards included). The sweep card becomes a periodic tick feeding the evaluator. No second
orchestrator — four new functions called from the run loop, ledger, and advisor paths.

**Decision table.** green+APPROVE (odysseus/misumi) → MERGE now, comment+ledger cite
verdicts. green+CHANGES_REQUIRED → Opus residual-judge (2026-11-25 rule) → merge-if-
redundant, else fix-round card (≤2). fix-round delivered → dispatch owed round; green+
approve → merge path. docs-capture → sweep classifies; small docs-only merges within
the verdict chain under a size/scope guard (implemented in C1) +
ledger backfill. superseded-or-alive unknown → sweep decides (landed content → close
superseded with ledger note; else owner item). owner-launch → never auto-touch; surface
on the owner queue/ntfy. card-in-unmerged-PR (PhD) → backfill cards into queue; the
merge itself stays an owner mobile tap.

**Safety boundaries.** Never auto-merge: obsidian-PhD, misumi owner docs, owner-launch
items, anything without suite green at the exact PR-head commit, anything with a
protected-gate hit (credential/financial/destructive/people-consent). Sol stays
read-only — verdicts are inputs; only the controller merges; only Opus judges
residuals. Failed or ambiguous verdict → PARK + ledger debt, never silent success.
Every automated merge posts a PR comment and ledger event citing verdict ids before the
run ends. Owner veto: labelled phone `stop`/`pause` sets a runtime flag suspending
autonomous merges; ledger revocation of the standing grant re-classifies a repo to
owner-tap.

**Risks (from the author).** Residual-judge rubber-stamping (mitigate: log both
verdicts; advisor audits override rate per tranche); backfill dedupe errors; the laptop
publisher remains the single credentialed point; "docs-only merges freely" needs a
size/scope guard to prevent gaming.

## Staged cards

C1 evaluator + policy table; C2 verdict-to-fix-round converter + residual-judge hook;
C3 queue-visibility backfill + sweep periodic tick; C4 owner veto wiring + merge-audit
verification. Each carries its plan slice and is dispatched independently; order C1 →
C2 → C3 → C4.
