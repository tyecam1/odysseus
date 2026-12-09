---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-pipeline-c2-fix-round-converter
title: "Verdict-to-fix-round converter + Opus residual-judge hook"
status: ready
unblocked_after: "2026-12-01-pipeline-c1-merge-evaluator (merged to dev as PR #360, merge commit 7bbb607e92663540b2ccc340b0fc5823894b348e, 2026-12-09)"
priority: high
task_type: implementation
created_by: operator-directed-claude-code
created_at: 2026-12-01
updated_at: 2026-12-09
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
  - 2026-12-01-post-verification-closure-pipeline
  - 2026-12-01-open-pr-reconciliation-sweep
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
result_path: docs/runtime-work-packages/2026-12-01-pipeline-c2-fix-round-converter.md
---

> **Blocked (2026-12-02).** Waits for C1: it extends the C1 evaluator. Move to ready only after the C1 change is merged to dev.

## Plan (from the governing plan authored by claude-opus-5-5, 2026-12-01; step 0 verifies against HEAD)

**Goal.** Convert review verdicts into bounded follow-up dispatches instead of parked PRs, with the Opus residual-judge as the merge-side adjudicator per the owner rule of 2026-11-25.

**Steps:**
0. Verify review-stage hook point and the advisor/proposal types against HEAD.
1. Hook: every CHANGES_REQUIRED on an odysseus/misumi delivery invokes the Opus residual-judge; merge-if-redundant (citing both verdicts), else emit a fix-round card carrying Sol's residual list verbatim.
2. Bound: max 2 fix rounds per PR; a required third round does not run — it escalates to OWNER_TAP via the phone inbox.
3. Re-dispatch: the 3 parked odysseus fix-rounds (PRs #349/#350/#351 evidence) each get their owed follow-up card/dispatch.
4. Ambiguity rule (aligned with the governing boundary): unreadable or split verdicts -> PARK + ledger debt — never merge, and never a blind fix round (a fix card requires a usable residual list).
5. Tests: converter idempotence, round counting, judge-citation presence in the ledger event.

**Done-when:** lab suite green; the 3 parked fix-rounds have dispatched follow-ups; every judge decision logged with both citations.

**Stops:** Sol never executes (read-only); only Opus judges residuals; no merge on ambiguous verdicts; PhD/misumi-owner PRs never enter the converter's merge path.
