# Mechanical verification and advisor acceptance

Owning task `odysseus:ready/2026-11-26-mechanical-verification-and-advisor-acceptance.agent-task.md`. The worktree was admitted at `b87720ae6fc33c0b4be5c758a99e2bf0c1046884` under `estate-queue-priority-execution@v2`. Review and delivery remain open.

## Findings at HEAD

- LazyUsage already reconciles a verification debt from an owner-card `verification_evidence` entry with `result: pass`, its exact `commit_sha`, a reference and an attesting principal. Git history and HEAD contain controller-authored card updates and the existing card-hygiene metadata proposal writer. The controller’s owner-card update through the normal review and merge path is the durable write. The sweeper now constructs the entry mechanically and passes it through the existing proposal writer. It retains the card-text digest and preserves older entries. The shared reader still accepts historical owner entries at their recorded SHA. [LazyUsage runtime](../../src/lazy_usage_runtime.py), [sweeper](../../scripts/card_hygiene_sweep.py)
- The `CI` workflow runs on pull requests and pushes to `main`. A PR run's nominated head alone does not establish which commit its checkout tested. The collector requires an exact checkout SHA for CI, a successful deterministic pytest run with tests executed, and a successful smoke receipt for each environment in the controller's deployment inventory. An explicit empty inventory attests undeployed work. An unknown inventory leaves verification incomplete. [CI workflow](../../.github/workflows/ci.yml), [collector](../../src/task_verification.py)
- Tagged Sol calls identify a review subject, model and SHA. An approving verdict is a separate fact. The sweeper attaches approvals from matching attested PR review records and structured fallback headers. A tagged call can qualify when the controller's snapshot binds a structured approving verdict to that call. Prose, an alias alone, conditional approval and a same-family approval leave the gate open. [Review attestation](../../scripts/card_hygiene_sweep.py), [earlier review receipts](../../automation/review/agent-tasks/review-receipts/REVIEW-opus-4debts-20261128.md)

## Controller use

Run the existing sweeper with `--repo odysseus --dry-run --verification-snapshot <controller-export.json>`. The export is keyed by current owner-card reference. Each entry carries `commit_sha`, `implementer_model`, `evidence_ref`, `deployments` and `records`. The controller obtains those records from the runner, deployment and review sources it already governs. Each record carries a source, native ID, card reference, exact commit and machine conclusion. The `pytest` source also carries `exit_status` and a positive `tests_run` count. A `deployment_smoke` receipt carries the target and observed `deployed_sha`. Review receipts carry the attested concrete model. The trusted export is a controller input. Worker-authored prose or frontmatter cannot attest a check.

Pass an existing GitHub Actions workflow-run export with `--ci-runs <workflow-runs.json>`. Only the owning repository's `CI` workflow for the requested SHA qualifies. A PR run also needs its actual checkout captured by the runner. `--pr-reviews`, `--fallback-header` and `--routing-db` continue to use the card-hygiene sources. When every current check agrees, the proposal names the check IDs in `verified_by` and records the implementer and reviewer identities. The controller should rerun against the current card and exact commit before applying the proposal through the existing owner lane.

Write `acceptance_criteria` as a YAML mapping from stable identifiers to checkable statements. Use `--base-ref <before-card-change>` to check committed additions against a known baseline. Without it the checker compares working cards to `HEAD`. A controller export may also provide an attested `first_work_sha`. The checker reads the criteria in that commit's parent, including cards that have moved between buckets. It warns if a new implementation card lacks valid criteria, or if the criteria were first added or changed at or after the first work commit. Unreadable history leaves a warning and cannot establish pre-registration.

## Advisor acceptance

Superseded by AGENTS.md "Decision authority" (2026-12-02): acceptance follows the single Sol-then-Opus chain, so the staged advisor evaluator from the lab run was removed before merge. The pre-registered criteria checks remain as deterministic evidence for that chain.

## Read-only verification debt check

The previously reviewed four-card set was matched to the current LazyUsage checkpoint `ea747c19-d410-4590-8f6e-fa0511393153` and its finalized execution records. All four exact debt revisions were implemented by the recorded `gpt-6.2-sol`. The checkpoint could not supply trustworthy deployment coverage, a structured passing test receipt or an approving independent review for those exact revisions. GitHub returned no combined statuses or PR workflow runs for the four SHAs. Existing documentation, a later merge, and reviews on different revisions do not supply this missing evidence. The dry run reported zero verification proposals. The owner-card diff hash was identical before and after.

| Card | Exact debt commit | Missing machine records |
|---|---|---|
| Bounded persistent continuation | `1bda9f8b5f9c528616847a5785993d53d1374554` | CI, deterministic tests, deployment inventory, independent review |
| GLM and GLM-Flash qualification | `edfde1c92614f108c460657886dd34c30b326123` | CI, deterministic tests, deployment inventory, independent review |
| Sonnet coordinator | `d7771aba76bb77aa8379bb8696dbc01fface6a4e` | CI, deterministic tests, deployment inventory, independent review |
| Cross-repository development observer | `6ee3d361bcf3cf098a1aa83083dcdb8bcde81d72` | CI, deterministic tests, deployment inventory, independent review |

`protected_handoff` for the CI read on the governed lab route. The lab's `gh api` exact-commit check-runs request could not connect to `api.github.com` from the execution sandbox. The existing GitHub connector returned empty combined-status and pull-request workflow results, which do not cover the check-runs endpoint. Recheck through the existing authenticated lab CI read when that transport is available. A new credential is only an owner decision if an authenticated lab probe establishes an access failure.

## Verification and delivery

The active lab execution is `ca56dcd6-c016-4ebb-842c-e35e1a8aaa01`, `codex-write`, under lease `0d9816a2-5af3-43cb-bb56-03503885764b`. The execution's actual serving model is pending its provider receipt. Pytest and the dry run are deterministic and used no model. The estate preflight admitted deterministic checks. The review preflight found the default Codex route unavailable while the in-flight launch outcome was unrecorded, and GLM-Flash unqualified. It offered the labelled GLM read-only route. The client has no configured backend, and neither the lab loopback endpoint nor registered SSH transport was reachable from this sandbox. Independent review is owed on the final commit through the controller's qualified cross-family lane.

- Focused pytest reported 282 passed and 2 failed, including passes for all 33 new checks. Both failures in `test_lazy_usage_reliability.py` reproduced on a clean archive of the admitted HEAD with the same sandbox runner. The affected checks are `test_a_budget_stop_that_cancels_a_write_is_recorded_as_interrupted_not_failed` and `test_a_real_failure_that_coincides_with_a_pending_stop_is_still_a_failure`.
- The full pytest command and supplemental file groups used isolated data, an in-memory database and the established sandbox selector workaround. Together they reported an outcome for all 11,077 collected tests before the single-process run completed. The per-test results were 10,939 passed, 66 skipped, 5 expected failures, 64 failures and 3 errors. All 67 failures and errors reproduced on the admitted HEAD in the same sandbox. The green-suite gate is still open. The controller can find the per-run logs and coverage summary under `/tmp/odysseus-mechanical-verification/`. [Lab test runner](2026-11-09-lazyusage-lab-persistence-acceptance.md)
- Python syntax and `git diff --check` passed. The scope check restricted changes to the sweeper, verification reader, two new modules, tests and this result document.

The controller owns finalization and any PR, merge, deployment and owner-card reconciliation.
