---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-pipeline-c4-owner-veto-audit
title: "Owner veto wiring + merge-audit verification"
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
result_path: docs/runtime-work-packages/2026-12-01-pipeline-c4-owner-veto-audit.md
---

> **Blocked (2026-12-02).** Waits for C1: it audits and vetoes C1 merges. Move to ready only after the C1 change is merged to dev.

## Plan (from the governing plan authored by claude-opus-5-5, 2026-12-01; step 0 verifies against HEAD)

**Goal.** The owner can halt autonomous merges from the phone, and every automated merge is auditable end-to-end.

**Steps:**
0. Verify the labelled-reply parser and ledger revocation path against HEAD.
1. Labelled `stop`/`pause` phone reply sets a runtime flag suspending autonomous merges before the next dispatch; state visible in the advisor tranche report.
2. Ledger revocation of the standing grant re-classifies a repo to owner-tap at the next evaluation.
3. Audit pass: every automated merge has PR comment + ledger event citing suite run id, review verdict id and judge id; a verification script re-checks historical records.
4. Live proof: one dry-run veto exercised end-to-end; one real merge's full citation chain verified.
5. Tests: veto latency (halts before next dispatch), revocation re-classification, audit invariants.

**Done-when:** lab suite green; veto exercised live; audit script green over all recorded merges.

**Stops:** veto cannot retroactively un-merge (only record + suspend); revocation applies prospectively; audit failures block further auto-merges until resolved.
