---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-pipeline-c3-visibility-backfill
title: "Queue-visibility backfill + sweep periodic tick"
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
result_path: docs/runtime-work-packages/2026-12-01-pipeline-c3-visibility-backfill.md
---

> **Blocked (2026-12-02).** Waits for C1: it feeds the C1 evaluator. Move to ready only after the C1 change is merged to dev.

## Plan (from the governing plan authored by claude-opus-5-5, 2026-12-01; step 0 verifies against HEAD)

**Goal.** Make the queue see work that currently hides in unmerged PRs, and make the sweep periodic instead of one-shot.

**Steps:**
0. Verify ledger entry types and the sweep card spec against HEAD.
1. Backfill: startup + sweep reconcile open PRs into the per-repo ledger as `delivered-unmerged`; dedupe by PR number and head SHA.
2. Embedded-card extraction: READY CARDS carried in unmerged PhD PRs (e.g. #688 ECR talk, #710 conditions register, #708 plans) are extracted into the queue view with dedupe by card id; the merge itself stays an owner mobile tap.
3. Sweep tick: schedule the existing sweep card (e.g. every 6h) instead of one-shot; its fix-now/merge-ready/superseded/owner-tap classifications feed the C1 evaluator.
4. Superseded closure: sweep-decided landed-content PRs close as superseded with a ledger note; anything uncertain stays an owner item.
5. Tests: backfill dedupe (zero duplicates), extraction idempotence, tick scheduling.

**Done-when:** queue listing includes PhD work from unmerged PRs with zero duplicates; sweep runs on schedule and is itself ledger-freshness-tracked.

**Stops:** backfill never marks anything merged; extraction never merges; no branch deletions.
