# C2 verdict-to-fix-round converter

C1 landed on `origin/dev` in PR #360 (`7bbb607e92663540b2ccc340b0fc5823894b348e`). C2 extends the [C1 evaluation observer](../../src/merge_evaluation_stage.py). The worktree branch matches the controller's branch formula for the owning card under `estate-queue-priority-execution@v2`. The nested estate client had no backend configuration and the lab loopback API was unreachable from the worker. Provider capacity was unknown within this session.

## Execution and evidence

- The observer uses the current exact-head C1 verdict chain. A Sol `CHANGES_REQUIRED` record supplies the original `residuals` string list. The read-only Claude lane resolves the rolling Opus role and verifies the served model. Unusable or split evidence is recorded as `PARK` with debt. A redundant finding goes through the remaining C1 diff and policy gates, then enters the existing head- and base-pinned publisher plan with both citations. Live publication stays with the C4 integration.
- The existing routing-decision log stores judge claims, both verdict citations, and fix cards. It deduplicates repeated observations of the same PR, head, and Sol verdict. A fix card keeps Sol's residuals verbatim and inherits its parent task's write scope. The existing run loop selects it, rechecks the PR and verdict evidence, and uses the reviewed head as the worktree base. The existing preflight, lease, verification, and publication boundaries apply. The parent card remains the source of acceptance evidence.
- A PR can receive two fix cards. The next required round produces `OWNER_TAP` with the cited Sol and Opus verdicts. The owner phone inbox shows a notice with no reply that can authorize a further round. Protected and owner-only PRs exit through the C1 gates.

## Historical acceptance evidence

The GitHub connector reported all three PRs closed and merged. Their merge commits are ancestors of the admitted HEAD. The reconciled task cards record the current disposition.

| Original PR | Current evidence |
| --- | --- |
| [#349](https://github.com/tyecam1/odysseus/pull/349) | Merged as `927d2c2d`. The [owning card](../../automation/review/agent-tasks/ready/2026-11-26-avenue-to-develop-reservoir.agent-task.md) retains the Sol verdict and specifies its outstanding fix round. |
| [#350](https://github.com/tyecam1/odysseus/pull/350) | Merged as `6e5b4984`. The [owning card](../../automation/review/agent-tasks/done/2026-11-26-model-lane-refinements.agent-task.md) records Opus `ACCEPT_WITH_FOLLOWUP` and the adjudication of the cited Sol findings. |
| [#351](https://github.com/tyecam1/odysseus/pull/351) | Merged as `a8c1171e`. The [owning card](../../automation/review/agent-tasks/ready/2026-11-21-owner-communication-grapheneos-inbox-restricted-email.agent-task.md) retains the outstanding fix-round scope and keeps live transport separately gated. |

These records supersede the task's 1 December snapshot of three open PRs. There is no new dispatch receipt for any of the three. The remaining work on #349 and #351 is still owed under their respective owner cards.

## Verification

The focused evaluator, runtime, advisor, owner inbox, and preflight suites passed all 635 tests. The [runtime tests](../../tests/test_lazy_usage_runtime.py) exercise the review hook, exact-head lease dispatch, an owner hold arriving during preflight, replay, round limits, both citations, and ambiguous verdict debt. The full-suite sandbox attempt stopped at its failure limit with 1,557 passed and one skipped. All five socket permission failures reproduced on the admitted base `defd262d196885869654dabf0c1f3be8afaa5ec2`. The runs used an isolated database and data directory and the [documented sandbox selector workaround](2026-11-09-lazyusage-lab-persistence-acceptance.md).

Independent review preflight from this worktree had no configured estate backend. Controller acceptance requires the full lab suite on the finalized delivery, independent Sol verification and the Opus decision on that delivery. Merge, deployment and the real service path remain open.
