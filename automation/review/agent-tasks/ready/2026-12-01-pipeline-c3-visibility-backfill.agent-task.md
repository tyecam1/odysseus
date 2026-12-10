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
verification_evidence:
  - result: "pass"
    commit_sha: "2e20fdb973937038543149e258ebb1e99ad3d67a"
    ref: "lab merge commit 22ee4cb6 (I1 integration onto dev after #380; tree 660c4cd8 equals PR #381 head 2e20fdb9): 11207 passed, 47 skipped, 5 xfailed; I1 targeted 208 passed; merged b44acea51ad4dcdb5b64bb06662b187bdd5ac384"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at a commit with exactly this tree"
  - result: "fail"
    commit_sha: "15a4325fa2ce87a45975968d15ad5bf58e61bf00"
    ref: "lab suite at exactly this lab delivery commit (tree-identical to PR #381's first head f9002c43): 11200 passed, 47 skipped, 5 xfailed, 14 errors, exit 1. The delivery's autouse conftest fixture requested monkeypatch and reordered teardown (finding M). Fixed by controller commit aa31b6fe (full suite 11200 passed, 0 errors) and merged as #381 after the I1 integration."
    verified_by: "controller (claude-opus-5-5), 2026-12-09: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Opus decision 1210 on PR #381: INDEPENDENT REVIEW APPROVE (GET-only, owner-scoped queue route, dry-run); Sol gpt-6.2-sol on the I1 resolution at 2e20fdb9: one P1 on the PR description (corrected), P2 deferred (the shared stub no longer asserts the convert_fix callback)."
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

## Progress check (2026-12-10)

- Merged as #381 and deployed on the lab (`deploy/dev-20261210`, rollback `deploy/dev-20261209b`).
- Next evidence item: one live dry-run batch with real PR events. Acceptance against the card's full done-when stays with the Opus acceptance decision (AGENTS.md Decision authority). Run a6924eb4 on 2026-12-10 appended dry-run batches for its activation and its first periodic sweep, but every repository parked `github_read_unavailable`: the lab's `gh` credential is invalid (finding O). Next step: once the owner re-authenticates `gh` on the lab, read one activation's batch and record it here.
- Nothing goes live before the C4 enablement conditions N1-N7.
- At next touch: reject manual `periodic-` ids; set `card_scan_at` on budget exhaustion; assert the `convert_fix` callback in the shared test stub.

## Progress check (2026-12-10, later)

- The lab delivery commit itself fails its suite (recorded above), so its verification debt cannot be retired by a pass. The PR head 2e20fdb9 is verified (see the earlier entry). Retiring this debt is a supersession through the existing route, which its code reserves to the owner's evidenced decision; it is left open and the card stays parked as awaiting verification, which no longer triggers re-implementation (finding R).

## Progress check (2026-12-10, Opus acceptance decision: NOT YET)

- Live evidence so far (observed by the controller after the Opus decision, which asked for one dry-run activation with obsidian-phd in scope; this run is that activation): run 9736d472 (scope odysseus, misumi, obsidian-phd) recorded an activation batch and a periodic sweep at 2026-12-10T23:16-23:20Z with 34 real PR events (obsidian-phd 26 OWNER_TAP, odysseus 7 PARK, misumi 1 OWNER_TAP); the PR ledger lists obsidian-phd pulls with 3 embedded card ids and 0 duplicates. The sweep set no `last_success_at`: the card scan of PR #607 failed (`github_read_unavailable`), so it was incomplete and the duplicate check covers 25 of 26 pulls.
- Smallest next step (controller, no code): read a second `sweep:periodic-*` batch at or after its `next_due_at` that sets `last_success_at`, and the owner queue listing; record counts and PR numbers only.
- The open verification debt on lab commit 15a4325f (delivery failed its suite; fixed by aa31b6fe; merged tree verified) is to be superseded through the existing supersession route (an Opus decision under AGENTS.md Decision authority), once only that debt remains or at this card's acceptance. At next touch, point the supersession route's docstring at AGENTS.md Decision authority.
