# C1 merge-eligibility evaluator

Owning task `odysseus:ready/2026-12-01-pipeline-c1-merge-evaluator.agent-task.md`, dispatched under `estate-queue-priority-execution@v2` from `4aaaec273c7cb5fca701d9b69b9140feea5c97ab`.

## Findings at HEAD

- The [lazyUsage runtime](../../src/lazy_usage_runtime.py) records execution, deterministic verification, independent review and owner acceptance separately. Its task ledger records the last attempt by card revision and execution ID. The one-day advisory reuse and one-hour failure retry windows govern dispatch. C1 uses a separate 24-hour suite age limit because those dispatch windows establish no evidence about the current PR head.
- A card's `verification_evidence` already records `result`, `commit_sha`, `ref` and `verified_by`. Its `review_evidence` records the verdict, reviewer provider and reference. [Card hygiene](../../scripts/card_hygiene_sweep.py) recognises `linked_pr` and `pull_request_url`. C1 reuses these fields and refuses incomplete historical attestations.
- The [repository registry](../../config/repositories.yaml) supplies the estate identities and target branches. The [publisher](../../scripts/publish_tree.py) creates Git Data API commits and branches. Its CLI leaves PRs and merges to the caller. C1 records a head- and base-pinned laptop publisher plan with the PR comment. Sending the request and posting the comment require the live publisher integration and C4's owner-controlled opt-in.

## Evidence and decisions

The [policy table](../../config/merge_policy.yaml) grants eligibility to Odysseus `dev` and Misumi `main`. Misumi documentation paths and Obsidian PhD require an owner tap. C1 treats any Misumi documentation path as owner-controlled until there is a narrower policy. The upstream capability-source repo is forbidden. Repos absent from the table produce `PARK` with debt.

For an autonomous PR, the canonical owner card supplies an explicit `owner_launch: false`, a `protected_gate_scan` with exact `commit_sha`, `ref`, `verified_by`, and four boolean `checks` for `credential`, `financial`, `destructive`, and `people-consent`. A true check parks the PR. The runtime also checks the current PR labels and owner-card holds. An owner-launch card or label requires an owner tap. A finalized delivery can be linked by exact commit when exactly one open PR carries that head. A card may also link an explicit PR number or a repository-qualified URL.

Verification records add `suite_run_id` and `completed_at`. Review records add `commit_sha`, `review_verdict_id` and `completed_at`. Timestamps include their UTC offset. The latest exact-head records must be unambiguous. The review must be from a different model family than the author. Finalized deliveries get the author from the dispatch ledger. For older linked cards the owner records `author_provider`. A fresh passing suite plus `APPROVE` produces `MERGE` once the current diff and policy pass. `CHANGES_REQUIRED` produces `FIX`. Residual judging belongs to C2. A direct `APPROVE` has no judge ID, and the planned comment records that explicitly.

Docs-only eligibility requires the same chain and a complete file list. The inclusive limit is five files and 250 added plus deleted lines under the allowlist. Renames also check the previous path. Governance, owner-card and runtime acceptance paths are outside the small-doc scope.

## Runtime and evidence

Tranche boundaries queue an evaluation on the existing run checkpoint. The lifecycle observer inventories open PRs with bounded, read-only GitHub requests outside the run-row lock. The observer verifies the head, base and labels again after loading a diff. A concurrent tick can append each pending evaluation only once. `checkpoint.merge_ledger` holds the most recent ten batches, with each `PARK` reason stored in the same transaction as its decision. The owner-scoped `request_merge_sweep` entry point is available to the future C3 tick. C1 records dry-run plans only.

Isolated SQLite run `faf7aa18-3884-44bf-8b41-a5fcb954e891` exercised the observer. Its native tranche read recorded `github_read_unavailable` inside the sandbox. A second evaluation used 16 current linked-account Odysseus PRs from the GitHub connector and persisted 16 `pr_state_or_target_unverified` decisions plus an `inventory_coverage_unverified` debt. The connector omitted labels and could only certify the linked account's inventory. A successful native inventory on the deployed lab service remains pending.

The focused evaluator, runtime, advisor, publisher, card-hygiene and preflight selection passed all 222 tests. The full-suite attempt on the final worktree stopped at its five-failure limit with 1,517 passes and one skip. All five failures reproduced on the admitted base, where the sandbox denied the TCP or Unix socket operation. The broader lazyUsage and owner-control selection had 397 passes, two stop-state failures and three socket setup errors. All five reproduced on the base. The runs used the repository's documented test-only selector workaround and isolated test state. The controller must still run the full lab suite against the finalized delivery commit.

The task branch matches the active controller dispatch formula for this exact card. The controller performed the initial admission before launching the worker. The shell had no installed or configured estate client and could not reach the lab loopback API for a nested preflight. Provider quota was unknown. The controller retains the independent V3 review, exact-delivery-commit lab verification, service dry-run, and owner-card reconciliation. Merge and deployment require the existing release authority.
