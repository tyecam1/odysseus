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
verification_evidence:
  - result: "pass"
    commit_sha: "6f621f3d6ef027fa3e5702711506b9eb76ced86e"
    ref: "lab merge commit 9d84214f (I2 integration onto dev after #380 and #381, with F-C4; tree 63420752 equals PR #382 head 6f621f3d): second full run 11217 passed, 47 skipped, 5 xfailed, exit 0 (the first full run had 1 failure, test_u67, a live systemd cgroup test that passed on 5 reruns; finding Q); targeted 674 passed; the F-C4 regression test fails before the fix and passes after; merged 8bf75db7c77b12d13d052978ec59b5e768d979ae"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at a commit with exactly this tree"
  - result: "pass"
    commit_sha: "d588215d7b533e30f4507ce6c106e1e6d6a3f50f"
    ref: "lab suite at exactly this lab delivery commit (tree-identical to PR #382's first head b1747c5e): 11201 passed, 47 skipped, 5 xfailed, exit 0."
    verified_by: "controller (claude-opus-5-5), 2026-12-09: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Opus decision 1210 on PR #382: INDEPENDENT REVIEW APPROVE_AFTER_FIX (F-C4: raw policy to the evaluation, grant checked once at the fence; S0 digest fact dormant until N4). Sol gpt-6.2-sol on the I2 and F-C4 lines at 6f621f3d: APPROVE (one P2 on the new test's stub). The APPROVE_AFTER_FIX condition is discharged at this head: F-C4 is in 6f621f3d, and its regression test fails before the fix and passes after."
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

## Progress check (2026-12-10)

- Merged as #382 and deployed on the lab (`deploy/dev-20261210`, rollback `deploy/dev-20261209b`).
- Next evidence item: one live dry-run batch with real PR events. Acceptance against the card's full done-when stays with the Opus acceptance decision (AGENTS.md Decision authority). Run a6924eb4 on 2026-12-10 appended dry-run batches for its activation and its first periodic sweep, but every repository parked `github_read_unavailable`: the lab's `gh` credential is invalid (finding O). Next step: once the owner re-authenticates `gh` on the lab, read one activation's batch and record it here.
- Nothing goes live before the C4 enablement conditions N1-N7.
- Enablement list amended (Opus 1210): N1 removes C4's standing grant; N2 covers C3's sweep scheduler and C4's post-read fence; N4 makes the publisher re-read the S0 veto at action, and only then does the digest advertise S0; new N7: the audit resolves receipt ids against their source records.
- At next touch: require `action` in `is_dry_run_batch`; limit `_merge_history` to runs with a live batch.

## Progress check (2026-12-10, Opus acceptance decision: NOT YET)

- Enablement list amended (Opus acceptance decision 2026-12-10): new N8: the runtime writes the evaluator's inputs onto cards (`linked_pr`, `protected_gate_scan`, the suite's `suite_run_id`/`completed_at`, the review's `commit_sha`/`review_verdict_id`/`completed_at`), and delivery-to-PR association tolerates tree-identical republication. Until then live mode only PARKs.
- Veto not yet exercised live (`suspended: false`, no S0 reply); the audit is green with zero merges. Smallest next step: the owner replies `stop S0` from the phone, and the controller confirms the decline record and `merge_control.suspended: true` in the next batch, before the next dispatch. The suspension stays until the owner revokes it, which must happen before enablement. Final step at the first live merge: `merge_audit --require-merges` passes.
