# lazyUsage refinement proposals — consolidation of advisor learnings and controller findings (2026-12-01)

Source: advisor learnings store (15 entries — 8 adopted ordering/lane hints, 7 proposed
owner/PR-path items; runs c989e02b, 03609101, 5d540fd6 — Opus verdicts `narrow` twice after
the 2026-11-29 lane repair) plus controller observations across the same runs. Consolidated
into one decision surface at the owner's discretion; nothing here dispatches work — each item
becomes a card/policy change only on owner approval via the normal PR path. Seven proposals:
four advisor-proposed (A, B, F, G) and three controller findings (C, D, E). Items marked
**[advisor, corroborated]** were proposed independently by two different runs.

## A. Policy: recon-admission pause while approvals are owed **[advisor, corroborated]**

While `owed_by_gate.owner_approval` is high (11 today), do not start new reconnaissance cards:
every recon ends `awaiting_approval` and grows the owner backlog (13 recons → awaiting in one
run; the same proposal filed by two separate advisor verdicts). Paid calls go to verification
of existing deliveries instead.
Effect: `no_delivery_turns` stops rising on gated queues; approval backlog stops compounding.
Implementation: admission gate check in the candidate assessor (one condition, ~10 lines +
tests).

## B. Code: say why a coordinator plan was rejected **[advisor]**

Run 5d540fd6 skipped with `plan_validation_failed` and no detail. The code sets that reason when
`parse_plan` (`src/lazy_usage_coordinator.py`) rejects the **coordinator model's own output**: it
needs strict JSON with exactly three keys, bounded sizes and refs from the candidates it was shown.
It does not concern a card's `## Plan` section. Which rule failed in that run is unknown.

Correction (2026-12-02): an earlier version of this section said the cause was a card plan held in an
unmerged PhD PR. That was never checked and is wrong.

Effect: a rejected coordinator turn becomes diagnosable, and a recurring format fault can be fixed.
Sketch: have `parse_plan` yield a fixed rejection code (not-json, wrong-keys, unknown-ref, size) and
record the code with the skip; never record the model's text.

## C. Code: expired-retry provider re-probe on parked ticks **[controller]**

A 15-minute codex transport cooldown parked the whole codex-executor queue at 13:47–14:19Z;
`retry_after` expired at 14:05 but parked ticks never re-probed (cache-only gate; the probe
runs only on an advance). A manual resume forced it. The designed `provider-health override`
route works but needs the operator.
Effect: parks self-lift on time; no operator babysitting.
Sketch: in the lifecycle-tick health prefetch (src/lazy_usage_runtime.py provider gate
section), when `retry_after < now` and `state != ok`, re-probe before consulting the cache
(codex: the non-billable app-server rate-limit read).

## D. Code: parked-recheck turns must not burn the no-delivery budget **[controller]**

A parked run charged `no_delivery_turns` 2 → 7 of 8 across rechecks without dispatching
anything — one more parked hour would have killed the run on `max_no_delivery_turns` while
healthy. Parked-recheck ticks should not count toward the no-delivery cap (they are
observation, not failed work).
Effect: runs survive provider parks of any length; the cap keeps its meaning (failed work, not
waiting).
Sketch: the idle/frontier branch's `_charge(run, no_delivery_turns=1)` call (visible in
src/lazy_usage_runtime.py:1849 region) — skip the charge when the pause reason is
frontier/provider parking; test with a synthetic parked tick sequence.

## E. Code: queue visibility should not depend on deploys **[controller]**

Cards reach the frontier only via the deploy working tree
(`refresh_frontier` → `portfolio.resolve_roots(get_app_root())`); merging to dev is invisible
until a deploy. Observed twice today: a post-merge "no eligible frontier" pause cleared only by
a manual deploy (`deploy/dev-20261201`). Either re-read `origin/dev` in `refresh_frontier` or
add a post-merge deploy hook.
Effect: queue reflects merges immediately; removes a recurring manual step and its failure
mode (stale clone → wasted tranches).

## F. Policy: verification-first spending **[advisor]**

While verification debts are high (the 5d540fd6 advisor read owed_by_gate.verification at 13;
the ledger snapshot at writing time shows 16 unverified outcomes), spend paid calls verifying
existing implementations before opening new fronts. (Consistent with the adopted ordering
hints already steering the coordinator this way.)
Sketch: admission preference in the coordinator candidate ordering (`_candidates` /
build_prompt) — rank verification-eligible cards above reconnaissance when owed verification
debts exceed a configured threshold.

## G. Prompt: re-check Zotero availability and execution-host resolution **[advisor]**

`requires_zotero_unavailable` (2) and `execution_host_unresolved` (2) skips recur silently;
a prompt/preflight change to re-verify these before skipping would either restore eligible
cards or produce a precise owner ask.

## Context numbers at writing time

Open PRs: odysseus 16, obsidian-PhD 89 (corrected 2026-12-02; an earlier query was capped at 30), misumi 4. Ledger: 11 awaiting_approval,
16 unverified, 5 owner_acceptance, 2 protected_handoff. Codex weekly 98% (parks until
2026-12-05 14:23Z). Advisor: 2 verdicts, 6 hints auto-adopted, 4 proposals (this document).
