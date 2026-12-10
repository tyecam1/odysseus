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
verification_evidence:
  - result: "pass"
    commit_sha: "d6858aabadfa15ed76e689bbc63aedd231273f91"
    ref: "lab commit b7c8b89de881 (same tree, published as PR #380 head d6858aab): 11199 passed; targeted gate on dev plus this head 534 passed; merged 7f527ea9c71d329427afa4954d01f13949d46051"
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at a commit with exactly this tree"
  - result: "pass"
    commit_sha: "ab11528fe1f5670d5fd77cabe1fbbe115c65b2cf"
    ref: "lab suite at exactly this commit (dev after #387, which contains C2 from #380): 11217 passed, 47 skipped, 5 xfailed, exit 0. Execution 72e313d7, a repeat dispatch caused by finding R (fixed in #389), found C2 already merged here and made no change (committed: false); this records verification of that finalised execution's commit."
    verified_by: "controller (claude-opus-5-5), 2026-12-10: full pytest suite on the lab in a throwaway worktree at exactly this commit"
review_evidence:
  - verdict: "approve"
    reviewer_provider: "claude-opus-5-5"
    ref: "Opus decision 1210 on PR #380 head d6858aab: INDEPENDENT REVIEW APPROVE, cross-family to the Codex author; Sol gpt-6.2-sol CHANGES_REQUIRED (4 P1) adjudicated non-blocking (the approval bypass is unreachable; dispatch is at most once with visible debt)."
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

## Progress check (2026-12-10)

- Merged as #380 and deployed on the lab (`deploy/dev-20261210`, rollback `deploy/dev-20261209b`).
- Next evidence item: one live dry-run batch with real PR events. Acceptance against the card's full done-when stays with the Opus acceptance decision (AGENTS.md Decision authority). Run a6924eb4 on 2026-12-10 appended dry-run batches for its activation and its first periodic sweep, but every repository parked `github_read_unavailable`: the lab's `gh` credential is invalid (finding O). Next step: once the owner re-authenticates `gh` on the lab, read one activation's batch and record it here.
- Nothing goes live before the C4 enablement conditions N1-N7.
- At next touch: reset a stranded `fix_dispatched` row.

## Progress check (2026-12-10, later)

- A repeat dispatch (execution 72e313d7) followed the morning's card edit; finding R (#389, deployed) now keeps an unverified write from being re-implemented after its card is edited. The repeat made no change. Its verification is recorded above; acceptance stays owed as stated in the earlier progress check.

## Progress check (2026-12-10, Opus acceptance decision: NOT YET)

- Suite green and #350's follow-up done; the #349 and #351 follow-ups are the next dispatches of their ready owning cards and have not run; no live residual judgement has happened yet (every live event PARKs).
- Smallest next step: a writer step after the Codex reset (2026-12-14): dispatch those two cards through the normal run loop. The live judgement item also needs the lab Claude lane re-authenticated (owner) and enablement condition N8.
