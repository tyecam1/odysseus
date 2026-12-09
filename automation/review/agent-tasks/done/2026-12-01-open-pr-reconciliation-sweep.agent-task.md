---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-01-open-pr-reconciliation-sweep
title: "Reconcile the open-PR backlog: triage, fix-round dispatch, and close-or-merge recommendations for every open PR"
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
requires_web: true
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: low
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: dev
related_tasks:
  - 2026-11-29-mobile-complete-owner-surface
inputs:
  - AGENTS.md
allowed_paths:
  - automation/review/**
  - docs/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*token*"
  - "**/*password*"
result_path: automation/review/2026-12-01-open-pr-reconciliation.md
acceptance_evidence:
  - "Closed as superseded 2026-12-09 (claude-opus-5-5, AGENTS.md Decision authority). Deliveries #358 (lab 4c0d6643, run 341d6410), #370 and #373 (lab 6e628b5b, run b2551245) closed unmerged: a public cross-repository snapshot needed private PhD details (#374, merge 7a21b175181e6ed926a84a0c7e878f8e4309e17f). Live PR state, per-PR Sol verdicts and the Opus decisions of 7-9 Dec superseded its dispositions. Verification debts of 6e628b5b and 4c0d6643 retired as superseded; both commits stay on the lab. Head branches deleted. Future sweeps write into the private repository they describe."
---

## Context

Owner directive (2026-12-01): scan all PRs and make the dev branch (and the lazyUsage
queue) aware of them — there is more open work than the queue reflects. Live scan
2026-12-01: odysseus has 16 open PRs (#207, #217, #218, #241, #242, #244, #251, #252,
#265, #266, #280, #281, #284, #349, #350, #351), several open since early November with
no card tracking them; obsidian-PhD has 89 open PRs (2026-12-02 count), mostly review/task PRs whose merges are owner
taps; misumi has 4 (#92, #106, #107, #108).

## Plan (written 2026-12-01 by the controller; step 0 is to verify it against HEAD)

**Goal in one line.** Produce a single reconciliation document that classifies every
open PR into: fix-now (with a concrete fix plan), merge-ready (with evidence), superseded
(with the superseding ref), or owner-tap (with the one action), and open follow-up work
items for the fix-now set.

**Steps:**
0. Re-verify the whole plan against live repo state at execution time: the open-PR list
   via the API (numbers change) and the volatile seed claims (check states, review
   verdicts, ledger lineage) against the live PRs and run ledger.
1. For each open odysseus PR, gather: head branch, diff vs dev, CI/check state, review
   trail, and any card/ledger lineage.
2. Classify with evidence per PR. Known seeds to verify, not assume: #349/#351 carry
   Sol CHANGES_REQUIRED verdicts (fix rounds owed); #350 held in ready pending the
   AGENTS.md reviewer-text reconciliation; #207's recorded next step was a verify-and-
   merge chain; #241's remaining migration set (instagram_semantic, goal_based_extractor,
   other pipelines); #217/#218 need a superseded-or-alive check against the merged ingest
   pipeline; #242/#251/#252/#280/#281 are docs captures awaiting merge; #265/#266 wait on
   an owner launch decision; #284 needs a superseded-or-alive check.
3. Write `result_path`: one table, one paragraph per PR, explicit recommendation.
4. Open follow-up cards under `automation/review/agent-tasks/ready/` (covered by
   allowed_paths) for each fix-now PR: one small card per fix with the Sol/Opus verdict
   quoted and the failing-first test named. Cards only for PRs whose fix is
   agent-dispatchable within governed lanes.
5. Docs-only delivery; no code changes in this card.

**Done-when:** every open PR classified with evidence; follow-up cards exist for the
fix-now set; result file passes a link/path existence check.

**Stops:** no PR merges from this card (merge authority stays with the standing rules);
no branch deletions; no closure of another author's PR without a superseding reference;
cards for fix rounds quote prior review verdicts verbatim.

**Owner debts:** none to start; the owner-tap rows surface the one action each.

**Ordering:** independent; higher priority than routine recon, lower than the three
fix-round cards it partly overlaps.
