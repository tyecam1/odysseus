---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-pipeline-c1-merge-evaluator
title: "Merge-eligibility evaluator + per-repo merge-policy table"
status: done
priority: high
task_type: implementation
created_by: operator-directed-claude-code
created_at: 2026-12-01
updated_at: 2026-12-01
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
result_path: docs/runtime-work-packages/2026-12-01-pipeline-c1-merge-evaluator.md
verification_evidence:
  - result: "pass"
    commit_sha: "8df36f7f0d75dd8a6dbeeff6c8f8705b690deeb0"
    ref: "lab /tmp/debtsuites-20261207/8df36f7f0d.log: 11010 passed, 0 failed; published as PR #360"
    verified_by: "controller (claude-opus-5-5), 2026-12-07: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "changes_required"
    reviewer_provider: "gpt-6.2-sol"
    commit_sha: "31a676e2"
    ref: "Sol on PR #360 head 31a676e2: CHANGES_REQUIRED; its P1s are held as enablement conditions N4-N6 (Opus decisions 0909/0909b)."
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    commit_sha: "31a676e2"
    ref: "Opus acceptance decision 2026-12-10: ACCEPT against done-when (see acceptance_evidence); live MERGE stays gated by the enablement conditions."
acceptance_evidence:
  - "Opus (claude-opus-5-5) 2026-12-10: ACCEPT against done-when. Lab suite green on delivery 8df36f7f (11010 passed); merged head 31a676e2 on dev d51fe69a: 11207 passed. Live dry-run: run e5eb21ba activation batch 2026-12-10T15:25:09Z, real GitHub reads, 10 events: odysseus 9 PARK each with debt (6 protected_gate_scan_missing_or_unbound, 3 pr_state_or_target_unverified = draft PRs); misumi #110 OWNER_TAP repository_owner_paths; no publisher plan; merge_control suspended false, audit_ok true. Review: Sol gpt-6.2-sol on 31a676e2 CHANGES_REQUIRED, P1s held as enablement conditions N4-N6 (Opus 0909/0909b). Live MERGE stays gated by N1-N7."
---

## Plan (from the governing plan authored by claude-opus-5-5, 2026-12-01; step 0 verifies against HEAD)

**Goal.** Evaluate every delivery/open PR at tranche end and sweep tick against the verdict chain and a per-repo policy table, emitting exactly MERGE / FIX / OWNER_TAP / PARK+debt.

**Steps:**
0. Verify run-loop stage list, ledger schema + freshness rules, publisher entry point, and policy config locations against HEAD before coding.
1. Merge-policy table per repo: `autonomous | owner-tap | forbidden`; evaluator refuses unlisted repos; obsidian-PhD and misumi owner-docs resolve to owner-tap; unknown repo -> PARK.
2. Evaluator inputs: card evidence (suite run bound to the PR-head SHA), review verdict, protected-gate scan (credential/financial/destructive/people-consent), and a per-PR owner-launch/label check (owner-launch items refuse MERGE regardless of repo policy). Docs-only rows merge only within the verdict chain under a size/scope guard (threshold in policy config).
3. Merge executor + record: merge via the laptop Git Data API publisher; PR comment cites suite run id, review verdict id, judge id; ledger event appended atomically. C1 ships in dry-run mode; live MERGE enables only after C4's live proof passes (staged opt-in: owner directive 2026-12-01, control-plane session).
4. Deterministic tests: synthetic green+APPROVE odysseus card -> MERGE; green+CHANGES_REQUIRED -> FIX; gate hit or SHA drift/stale suite -> PARK with debt; owner-launch refusal; docs-only guard thresholds; policy-table refusal paths.

**Done-when:** lab suite green on the delivery commit; step-4 tests pass; one live dry-run recorded; card moves to awaiting acceptance.

**Stops:** never merges without the exact-commit suite green and a review verdict; never touches owner-tap repos in live mode; no silent PARK (debt recorded with reason).

## Follow-up (2026-12-10, Opus acceptance)

- Enablement condition N8 (recorded on the C4 card's list): nothing writes the evaluator's inputs onto cards (`linked_pr`, `protected_gate_scan`, suite and review citations), and `delivery_sha` association cannot match a published PR whose commit was re-created tree-identically. Until N8 is fixed, live mode only PARKs.
