# Sol packet efficiency paired replay

Written by lazyUsage execution fbd16033 (Codex, `gpt-6.2-sol`) and revised in PR #422 after an
Opus pre-review, so the Sol verification still owed is of text a Sol execution wrote, and the
Opus ruling follows it.

**2026-12-16 · Inconclusive.** The labelled set is empty in the evidence checked.
Protocol ratification and the paired replay are pending. The owning task
remains at the 2026-12-09 `NOT_YET` decision, `opus-acceptance-20261209-spe`.
[Owning task](../agent-tasks/ready/2026-10-01-sol-packet-efficiency.agent-task.md)

## Authority and routing

The registered `estate-queue-priority-execution@v2` dispatch was running on
the registered lab at `563db7db604ce94dba485273bf8fb4f7398e4578`. A read-only
lookup confirmed an active Odysseus write lease for this worktree and branch,
bound to this execution. The canonical approval check returned true for the
owner card's existing scope digest
`15872acea67bf0c0e0c9043377f15d1cf5eef5a6d6510011beed9e93b283a495`.
This increment uses the narrower `next_step_paths`. Protocol ratification
follows the decision chain in `AGENTS.md` under the existing approval.

The shell lacked `aoteru`, the checkout CLI had no backend configuration,
and the registered lab HTTP preflight could not connect from this sandbox.
The registered local worker answered the canonical in-process preflight with
the authority database opened read-only. It attested the lab worker and Codex
CLI readiness. It selected the deterministic lab route for the evidence scan
with no model capability requested. The code-review unit was declined with
`provider codex: unknown: launch outcome not recorded`. The admitted lab
dispatch performed the read-only scan and checks. Protocol design uses
`nondelegation_reason: architecture_judgement`.

Remaining capacity was unknown for Codex, Claude and GLM. The lab log showed
a pending Codex launch, a prior GLM rate limit whose recorded retry window had
elapsed, and a prior successful Claude call. Those observations provide no
remaining quota measurement or authenticated model attestation for this
replay. Sol protocol verification remains due, followed by the Opus ruling.

## Candidate and label audit

Read one SQLite snapshot of the registered lab's `routing_decisions`. The
window uses the call's UTC `started_at`, from `2026-12-02T00:00:00Z` inclusive
to `2026-12-16T04:16:28.316908Z` exclusive. Parse the final ` |call=` suffix,
require `v:1`, `launched:true` and `launch_id`, and deduplicate by `launch_id`.
Keep completed records with a concrete Sol model, a valid caller-supplied
subject and a full caller-supplied head. Join each finding to an explicit
Opus ruling on that same subject, head and finding. Preserve the effective
model, severity, ruling and source reference for each join. The denominator
covers observed launches in the estate routing log.
[Call telemetry contract](../../../docs/aoteru-model-host-routing-contract.md)

| Evidence in the window | Count |
| --- | ---: |
| Distinct observed launches | 46 |
| Generic `codex-cli` launches without model attestation | 26 |
| Completed attested Sol launches, all observed as `gpt-6.2-sol` | 20 |
| Sol launches with neither subject nor head | 15 |
| Sol launches with head only | 2 |
| Sol launches with both subject and head | 3 |
| Attested Sol launches with recorded context or paid token counts | 0 |
| Candidates with a traceable Opus ruling per finding | 0 |
| Eligible labelled findings | 0 |

The 26 and 20 rows sum to the 46 launches counted. This record does not establish whether
the pending Codex launch seen in the lab log met the window and launch filters, or which
row would count it.

| Candidate | Sol review | Label disposition |
| --- | --- | --- |
| `odysseus:pr:414`, `3d9d1c75fd4df22b842375d010f61217939592b7` | 2026-12-13 12:48:28 UTC, routing row `6fbd4514` | Two findings recorded in the PR description. No per-finding Opus ruling located on this head. |
| `odysseus:pr:414`, `5a559e722f6eebfdfe3e94180b15309a8cb6ae7e` | 2026-12-13 12:56:55 UTC, routing row `8dc790c7` | Sol verified the changed lines. The PR requests an Opus decision on this head and has no submitted reviews, review threads or discussion comments in the accessible record. |
| One private-repository candidate | Completed Sol review on a tagged head | The accessible PR record requests Opus review. No matching ruling was located in the PR description, reviews, review threads or discussion. |

The two public rows are successive heads of the same subject and cannot be
counted as independent clusters. Sol's follow-up and the routing records'
`verification_outcome=pass` describe different evidence from an Opus label.
The owning task's PR #371 verdict and later acceptance ruling concern the
delivery and its evidence. The lab scan found no tagged launch joined to them.
[PR #414](https://github.com/tyecam1/odysseus/pull/414)

Candidate manifest SHA-256
`e89a2b8d259c07490345e5e439ae4eb790eb4c517eee881d89a14da1b310714d`.
Serialize ordered tuples `(launch_id, started_at, concrete_model, subject,
head_sha, status, task_class)` using compact ASCII JSON, sorted by
`(started_at, launch_id)`. The manifest identifies the three candidate calls
for reproduction on the lab. The exact serialiser (separators, array or object form,
trailing newline) was not recorded, so the hash cannot be reproduced from this
description alone. The labelled set for this snapshot is `[]`.

## Proposed protocol for ratification

Use the [paired-replay proposal](2026-11-06-sol-packet-calibration-and-replay-protocol.md)
and its quality and activation gates. Sizes **2, 3 and 4** are proposed for
the replay, with size 1 as the fragmented baseline. Size 2 is the candidate
operating limit in the existing proposal. Sizes 3 and 4 are stress arms. The
protocol, sample and budget must bind to the evidence reviewed by Sol and
decided by Opus before new replay calls.

1. Freeze reconstructable evidence snapshots, exact finding/ruling joins,
   and the selection and grouping rules before inference. Stratify by review
   template, size and confirmed defects. Group only items sharing repo,
   parent, role and versioned shared context that pass the compiler's
   admission checks. Exclude urgency, mandatory fresh-context checks and
   groups where one item's answer could disclose another's. Record
   exclusions and count independence by parent or subject cluster.
2. Use the same item questions, output schema and evidence in each paired
   comparison. Run the fragmented arm as fresh size-1 calls and the
   packetised arm as one fresh call per eligible group at its stated size.
   Resolve the current authenticated Sol model at dispatch and require the
   same served model and effort across a matched comparison. Suspend that
   comparison if the model changes. Withhold historical findings and labels
   from the model and blind scoring to arm identity. Record item IDs, launch
   IDs, actual input and output usage, follow-ups and attributable outcomes.
   Compare arms within the same eligible item set for each size and report
   overlap before comparing sizes.
3. Confirm that the planned launches, retries and metered token ceiling fit
   the existing approval. The proposal calls for about 60 independent
   clusters for the quality bound and caps the design at 200 launches.
   Sixty two-item clusters already need 180 launches for size 1 and size 2
   before retries. Preregister how the stress arms fit the remaining budget
   and independently report their sample sizes. Insufficient eligible
   clusters or incomplete token coverage leave the relevant claim
   inconclusive. Stop on a consequential regression or the approved bound.
4. Count an accepted decision once per item per arm when the independently
   scored result agrees with the explicit Opus ruling and meets its item
   acceptance criterion. Divide launches and actual input plus output
   tokens, including retries and repair calls, by accepted decisions in the
   matched arm. A missing usage observation prevents a complete token rate.
   Report binary P1 agreement on the same explicitly labelled findings and
   include agreement counts, P1 misses, false P1s and abstentions. Treat an
   omitted or unattributable item as disagreement. Require zero additional
   P1 misses and zero independence violations, full attribution and a
   one-sided 95% upper bound on batch-only quality loss below five percentage
   points. The proposal also calls for at least 20% fewer calls per accepted
   decision, no increase in tokens per accepted decision and no missed
   deadlines. Harvest integration follows a pass and the applicable
   promotion gates.

## Measured results and recheck

| Arm | Replay launches | Accepted decisions | Calls per accepted decision | Tokens per accepted decision | P1 agreement with Opus |
| --- | ---: | ---: | --- | --- | --- |
| Fragmented, size 1 | 0 | 0 | Undefined | Undefined | Undefined |
| Packetised, size 2 | 0 | 0 | Undefined | Undefined | Undefined |
| Packetised, size 3 | 0 | 0 | Undefined | Undefined | Undefined |
| Packetised, size 4 | 0 | 0 | Undefined | Undefined | Undefined |

These counts describe execution of this replay. The historical launches
above are candidate-selection evidence. The denominator for every replay
metric is zero.

Deterministic checks cross-checked the evidence funnel with independent SQL
and Python scans, recomputed the candidate digest and validated the approval
scope and report paths against the card. Public and private PR metadata,
review submissions, review threads and discussion were read for the three
tagged candidates. The registered lab has the next verification action when
the Codex launch records a terminal outcome and preflight admits Sol. Opus
ratification follows Sol verification of the same protocol. Recheck data
eligibility when tagged calls with retained evidence and finding-level Opus
rulings become available. The parent task remains open pending measured
acceptance evidence and any required merge and real-path deployment.
