---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-12-10-periodic-estate-branch-reconciliation
title: "Periodic cross-PC work branch integration and retirement"
status: inbox
priority: high
task_type: design-and-staged-implementation
created_by: operator-directed-chatgpt
created_at: 2026-12-10T09:08:00+00:00
updated_at: 2026-12-10
executor: ""
execution_mode: read-only-inventory-then-governed-integration
architecture: single-plus-verifier
architecture_rationale: "Parallel cheap host/repository inventory; deterministic equivalence checks; serial, lease-governed integration per repository; existing acceptance authority."
single_agent_baseline: "One qualified worker inventories refs, classifies branches and executes bounded reconciliation through existing mechanisms."
execution_host: ""
context_budget: medium
requires_remote_compute: false
requires_local_model: false
requires_zotero: false
requires_mcp: false
requires_web: false
verification_route: V3_INDEPENDENT_MODEL_ADJUDICATION
risk_level: medium
approval_required: false
source_traceability_required: true
repo: tyecam1/odysseus
branch: ""
related_tasks:
  - 2026-11-26-cross-branch-project-state-reconciliation
  - 2026-10-28-kurisu-repository-steward-hygiene-handoff
  - 2026-11-26-card-hygiene-validator-and-sweeper
  - 2026-11-18-cross-device-software-currency-maintenance
inputs:
  - AGENTS.md
  - config/repositories.yaml
  - docs/aoteru-model-host-routing-contract.md
  - automation/review/agent-tasks/README.md
allowed_paths:
  - automation/review/**
  - config/**
  - docs/**
  - scripts/**
  - src/**
  - routes/**
  - tests/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*token*"
  - "**/*password*"
result_path: docs/runtime-work-packages/2026-12-10-periodic-estate-branch-reconciliation.md
---

## Objective

Prevent useful work accumulating indefinitely in divergent, abandoned or unpublished branches on any registered PC. Regularly integrate valuable changes into the correct canonical development branch, retire redundant branches safely and reconcile local clones and worktrees. The target is recovered work and reduced integration debt, not fewer branches at the expense of data.

## Work

1. Run existing preflight. Discover actual registered hosts, authorised clones, repositories, canonical targets, worktrees, local-only and remote refs, PRs, active jobs, leases and task dependencies. Reuse the cross-branch project-state reconciliation and estate steward; do not build another inventory, scheduler, queue or authority. Include all registered PCs and repositories, not merely the controller or GitHub; report offline hosts as unknown and retry on reconnection.
2. Use a configurable weekly sweep and event-based catch-up on host reconnection/job completion where supported. Initial candidate threshold: 14 days without meaningful activity; completed or provably redundant branches need not wait. Age alone never proves abandonment. Exclude protected/release/long-lived branches and any active checkout, dirty worktree, unpublished changes, active job/lease, intentional experiment or open dependency until resolved under its owning authority. Inspect stashes and untracked work only within authorised clone scope; preserve them.
3. Classify each work branch at pinned SHA: already integrated (including verified squash/cherry-pick equivalence), useful unintegrated, partially integrated, superseded/conflicting, active/protected or unknown. Use ancestry, patch equivalence, diff, acceptance evidence and task/PR state; equivalence must include actual intended effects and relevant provenance. Group dependent/overlapping branches and integrate in dependency order. Recover unique valid changes via ordinary PR, merge or selective cherry-pick into the correct owner-specific target; never blindly merge an entire branch or cross repository boundaries. Reconcile task status and linked evidence after acceptance.
4. Use existing repo write leases and exact-head checks; revalidate host, ref, checkout, lease and target state immediately before mutation. Follow AGENTS.md decision authority: deterministic checks, newest Sol verification, newest Opus decision. Respect branch protection and protected research decisions; no automatic canonical scientific promotion. Use parallel cheap qualified workers for read-only discovery and bounded checks, serialise mutations per repo, and escalate semantic ambiguity only as required.
5. Before retiring any branch, prove no unique required work or provenance is lost, no active references depend on it, and a durable authorised recovery reference exists (record tip SHA and verify a retained ref or private backup, not SHA alone). Retire integrated/redundant refs only under the existing deletion/approval policy; explicit operator approval is required for irreversible data deletion or other protected decisions. Never force-push, hard-reset dirty clones, force-delete unique branches, auto-stash, clean untracked files or run aggressive GC. Handle remote/local retirement separately; defer remote removal if any affected host has unknown state or active dependency. Prune stale tracking refs and clean worktrees only when verified safe. Private repo evidence stays private.
6. Persist compact run evidence via the existing operational store: per host/repo coverage and freshness, source/target refs and SHAs, disposition/reason, recovered changes, PR/check/review evidence, recovery refs, blocked items and next recheck. Suppress repeated unchanged findings and produce one exception-oriented estate summary. No new per-host manual maintenance ritual.

## Acceptance

- Initial read-only inventory covers every reachable registered PC and authorised repository, with explicit inaccessible hosts and unverified work.
- A real canary demonstrates safe recovery of useful unmerged work, recognition of squash/cherry-pick equivalence, and reversible retirement of a redundant branch where existing authority permits.
- Tests cover local-only branches, dirty worktrees, stashes, offline hosts, divergent refs, active jobs/leases, changed head between scan and mutation, protected branches, merge conflicts, failed checks, private evidence boundaries, restart and idempotence.
- Weekly recurrence and catch-up run through the existing scheduler; repeated unchanged scans generate no duplicate tasks or writes. Show actual runtime evidence before marking shipped.
- Every candidate has an evidence-backed disposition or explicit blocker; no lost unique changes, invalid merge or false coverage claim. Follow the existing shipping-first priority; advance early only where reconciliation unblocks delivery.

## Non-goals

A new scheduler, universal branch-age deletion rule, blanket merging into main, destructive cleanup, or automatic research adjudication.
