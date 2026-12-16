# lazyUsage refinement proposals — consolidation of advisor learnings and controller findings (2026-12-01)

Source: advisor learnings store (15 entries — 8 adopted ordering/lane hints, 7 proposed
owner/PR-path items; runs c989e02b, 03609101, 5d540fd6 — Opus verdicts `narrow` twice after
the 2026-11-29 lane repair) plus controller observations across the same runs. Consolidated
into one decision surface at the owner's discretion; nothing here dispatches work — each item
becomes a card/policy change only on owner approval via the normal PR path. Seven proposals:
four advisor-proposed (A, B, F, G) and three controller findings (C, D, E), plus twenty-four
findings (H-AE; O is owner-reported), added between 2026-12-09 and 2026-12-16. Items marked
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

Update 2026-12-16: the same charge probably ended run 73a75f9d on `max_no_delivery_turns` (8) at 3 paid
calls, about an hour after it started. Its three executions each ended without a delivery the
runtime counts (one `awaiting_approval`, two `unverified`; their evidence was merged as #422 and #423
in the following minutes), which charged 3. From 04:33 UTC its turns found no eligible card and
parked at the 300 s recheck, which would account for the other 5 (the counter read 5 at 04:45 and
8 when the run ended, by 05:01); the skip reasons of those turns were not read, so that cause is an
inference. The provider-window half of this finding now exists: a turn is charge-free only when a
card was skipped for `provider_usage_window` (it parks at 900 s). A provider whose health is not
allowed, for example a stated account-limit reset (finding X), is still charged, as is the frontier
half described above. The counter is shared with failed turns and no-delivery executions and
resets only on a clean delivery, so the empty turns a run can take are 8 minus the counter when the
wait begins (five here, by that inference). Each empty turn made no paid call in this run and charges one tool call.
Sketch addition: key the charge-free park on the skip codes for owner approval, owed verification
and provider health (a card left `awaiting_approval` within one activation is recorded as
`attempted_this_activation`, which would need to be included), and bound the uncharged wait by
`max_tool_calls` and the seven-day `max_seconds`. This would change item 4 of the
bounded-persistent-continuation card ("eight consecutive no-delivery continuation turns" and its
"do not wait forever or repeatedly poll" rule); that card's current NOT YET decision concerns
restart and disconnect persistence, not this charge.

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

## Addendum 2026-12-09: findings from the 7-9 December supervision **[controller]**

Each item below was verified from execution records, the runtime code or a reproduced test
failure. As with A-G, nothing here dispatches work; under AGENTS.md "Decision authority" each
becomes a card or a change through the normal chain.

## H. Code: read-only advisory dispatches time out at a fixed 180 s on large cards **[controller]**

Two large PhD reconnaissance cards (daily human sign-off; J1 Christmas reactivation) failed in each activation cited here with `codex exec timed out after 180.0s` (executions `2faa569b`, `1978c3a5`;
provider healthy). Each failure is charged as a no-delivery turn, and the one-hour failure
backoff lets the same cards fail again in the next activation: runs `8b99277e` and `da665a46`
ended on `max_no_delivery_turns` while other work was eligible. Run `ea4e5a50` on 9 December added two more cards with the same timeout (executions `e403da6c`, `0ec460ba`): four cards now fail this way.
Effect: activations stop dying on the same two cards.
Sketch: implement the ready card `2026-11-26-read-only-liveness-and-dispatch-admission`
(design merged as #323: an inactivity timeout plus a ceiling). Until then, back a card off for
longer after consecutive timeouts of the same kind.

## I. Code: the advisor checkpoint spends a paid call while the Claude lane is failing **[controller]**

Runs `4f383e19` and `c864c1da` reached their tranche, made the advisor call and recorded
`advisor_failed_auth_failed`: one paid call charged to the run budget per tranche with no verdict (the runtime charges before calling; provider billing for the failed authentication is not shown), while the lab Claude
lane was `auth_failed`. (Before #376, checkpoints were also skipped entirely whenever a
recovered lease left a stale `lease_release_debt`.)
Effect: no paid call is spent on an advisor that cannot answer; the reason is recorded instead.
Sketch: in `advisor.can_review`, consult `estate_router.provider_allows_dispatch("claude")`
and skip with a recorded reason when the lane is `auth_failed`.

## J. Policy: the controller's reviews and the lab writer share one Codex 5-hour window **[controller]**

On 7 December, controller-side Sol reviews took the account's 5-hour window to 100%. The lab
write `5656d761` then failed with `quota_exhausted` during its full-suite step, its deliverables written but uncommitted (see K); the
recovery debt blocked the advisor for the rest of that run.
Effect: fewer writes start without room to finish (the estimate is conservative, not a guarantee), and controller reviews leave room
for the lab.
Sketch: write admission requires headroom for a whole write by the conservative token
estimate, not only "window not nearly spent"; the controller caps its own review runs (proposed: stop at 60% of the window while a lab run is active). Record both in the routing contract.

## K. Code: a write that times out after writing its deliverables leaves them uncommitted **[controller]**

The agent-lobby card failed twice (`5656d761` on a usage limit, `fc9feeca` at the 30-minute
execution limit). Both times all six deliverables were written but uncommitted, because the
writer was still in its full-suite step; the controller recovered them by hand (published and
merged as #375).
Effect: a timeout late in a write keeps finalisable work.
Sketch: the writer commits its deliverables before its own full-suite step, or the full suite
runs out-of-band after finalisation (the controller already re-runs it per head).

## L. Code: an interactive laptop card was re-adjudicated by the lab **[controller]**

A PhD card with `execution_host: laptop` and `execution_mode: interactive`, in `running/`,
was dispatched for reconnaissance by the lab run and recorded `awaiting_approval`.
Effect: cards that only a laptop session can execute never consume lab dispatches.
Sketch: confirm why `execution_host_not_a_worker` did not apply (the card sits in `running/`,
not `ready/`), and make the static blocker cover it.

## M. Test hygiene: an autouse conftest fixture must not request the shared `monkeypatch` **[controller]**

Pipeline C3 (#381) added an autouse fixture in `tests/conftest.py` that requested
`monkeypatch`. That moved the shared fixture's teardown after test modules' own autouse
fixtures, so `tests/test_upload_limits_centralized.py` reloaded its module while the test's
invalid environment was still set: 14 errors in a full-suite run, reproduced and fixed on
#381 (patch and restore by hand).
Effect: global test fixtures do not change other tests' teardown order.
Sketch: one line in the testing guidance; optionally a lint for `monkeypatch` in autouse
conftest fixtures.

## N. Policy: a NOT YET acceptance parks the rest of the card **[controller]**

On 10 December, a run scoped to odysseus and misumi found no eligible work. Of 34 skipped cards, 11 were
`awaiting_owner_acceptance`, and 13 cards in all were partial deliveries that the Opus acceptance decision had judged
NOT YET with a named next step. Nothing queues the remaining increment again. The full-scope runs ea4e5a50 and 96a39c5f (9-10 December) spent their
turns on approval-gated PhD cards, whose reconnaissance timed out (H), and both ended on `max_no_delivery_turns`.
Effect: partial deliveries keep moving without owner input, as the decision rule intends.
Sketch: a NOT YET decision records its next step as the card's next increment, as C2 does for PR residuals; it adds
no new gate or card type.

## O. Ops: the lab's GitHub credential is invalid **[owner]**

`gh auth status` on the lab reports an invalid token. `merge_evaluation_stage._get` shells out to `gh api`, so on
10 December every repository in run a6924eb4's activation batch and first periodic sweep parked
`github_read_unavailable`. Lab pushes have failed with `Invalid username or token` since at least 26 November (checked on executions
19fc4b65, 26 November, and 97e6ccc6, 29 November); those deliveries were published from the laptop instead.
Effect: once fixed, the pipeline can observe real PRs and lab deliveries publish themselves.
Sketch: the owner re-authenticates `gh` on the lab. Report GitHub read and push auth as a provider state, the way
Claude's `auth_failed` is reported, so the digest shows it instead of every observation parking silently.

## P. Test hygiene: stacked stages need each other's tests at every integration **[controller]**

Integrating C3 after C2 broke a C3 test: C2 queues an `activation` merge evaluation, so two stages were pending,
not one. Integrating C4 broke a C4 fence test the same way, and a C2 test once C4 fenced MERGE on the standing grant.
The conflict specs did not foresee either.
Effect: stacked deliveries integrate in one pass.
Sketch: for stacked stages, the gate is the union of every stage's test files. Observer tests assert on a named
stage id, not on "the only pending entry".

## Q. Test hygiene: one live systemd test flakes in full-suite runs **[controller]**

`tests/test_estate_worker_units_live.py::test_u67_real_unit_setsid_grandchild_keeps_the_cgroup_populated` failed once in
the C4 full suite and passed on 5 reruns across two commits, and the next full suite at the same commit passed (11217); no changed file
touches it. The cause is not established.
Effect: full-suite gates stop failing on a test failure that does not reproduce on rerun.
Sketch: retry live-unit tests once, or run them outside the full-suite gate.

## R. Ops: the advisory deadline is too short for large recon cards **[controller]**

(Same defect as finding H, 2026-12-09, now cleanly isolated.)

With the lint crash fixed (obsidian-PhD #726, 2026-12-14), the J1 Christmas card's
advisory still failed: `codex exec timed out after 180.0s` while fetching PR after PR
through the GitHub MCP for its genuinely large reconnaissance (run 8a2da04d, execution
0a0f3cfe, 2026-12-14 19:47 UTC). The same card and the research-logging and
daily-signoff cards failed with the same deadline on 2026-12-12 (run d8fbc483,
executions 0aab7d4b/0d7fb23f/0e5323f7), while the lint crash also hid this cause. The
180 s advisory deadline has not changed since these cards were queued; whether it fits
reconnaissance cards of this size is the open question.
Effect: large recon cards stop failing for a phantom reason and stop burning runs.
Sketch: the advisory timeout constant in the runtime's codex exec call (the deadline
that produced the 180.0s error) could become per-execution-mode (larger for
reconnaissance-class cards), or a card-declared advisory budget consumed through the
existing run budget machinery.
Observed live: run 8a2da04d, execution 0a0f3cfe, 2026-12-14 19:47 UTC.

## S. Policy: CI on a different Python than the runtime hides version bugs **[controller]**

`Scripts/automation/drafting_targets.py` in obsidian-PhD used `PurePosixPath.full_match`
(Python 3.13+). On 2026-12-12, on the lab venv (3.12.13), the module's own test suite
`Scripts.automation.tests.test_agent_task_lint` failed 26 of 27 with exactly this
AttributeError, and every lazyUsage advisory reaching the lint failed in that day's
runs (run d8fbc483: three cards, executions 0aab7d4b/0d7fb23f/0e5323f7); the same
revision's CI `gate` check (ci-gate.yml, Python 3.14) passed, so for that revision CI
was green while the runtime failed. The call predates this observation; how long the
gap went undetected is not established. Fixed in obsidian-PhD PR #726 by vendoring
CPython's own translation (nine review rounds; equivalence fuzzed on both interpreters).
Effect: green CI stops certifying code for an interpreter it never ran on.
Sketch: the lab gate pattern for a repo (the odysseus `gate_ody.sh` approach: merge the
PR head onto dev in a throwaway worktree and run the suite with the lab venv) should
also run the repo's own unit tests on that venv, so an interpreter-specific failure
shows at the gate; when CI's interpreter differs from the runtime's, treat CI as
necessary but not sufficient. Never hand-roll a stdlib translation - vendor the
stdlib's own and differential-test it.

## T. Hygiene: line endings and parity claims in API-published files **[controller]**

Two review rounds of obsidian-PhD #726 caught: (1) blobs published through the Git Data API carried
CRLF despite `.gitattributes` mandating `*.py text eol=lf` - the API stores bytes, so the
authoring machine's endings leak through; (2) a parity claim stated "identical on every
supported Python", which is false for Unicode case folding, where each interpreter's
`re.IGNORECASE` follows its own Unicode tables.
Effect: published files obey the repo's text policy, and claims state their exact scope.
Sketch: encode explicitly (LF) before creating blobs through the API; scope parity
claims to what was verified, naming the axes (ASCII paths/globs exact; Unicode folding
per-interpreter).

## U. Policy: confirm which provider failed before parking the decision chain **[controller]**

On 2026-12-15 the Opus decision step for PR #415 failed with HTTP 429 and a weekly limit
resetting 2026-12-20 20:14, after Sol had approved the exact head; the controller read it as
an Opus outage and parked #415, then #417. The limit was the GLM pool's, not the Opus
provider's, and genuine Opus decided both PRs within hours (#417 merged the same day). No
Opus outage was observed. The gap remains for a real one: the chain has a sanctioned
substitute for the Sol step (a labelled same-family GLM-5.3 review) but none for the Opus step.
Effect: a decision step is parked only on evidence that its own provider failed, and a real
outage is decided once instead of per PR.
Sketch: Before parking, confirm the error came from the step's own provider (its error
source and one probe call); then record "Sol-approved, awaiting Opus" as an explicit parked state with the exact
head and the provider's stated reset time, in the places the workflow already records
the chain (the PR description's decision-chain section and, for card work, the card's
Progress check); the owner's stand-in decision, if given, goes in the owner's standing-rules
record, not in a PR; keep producing Sol-approved work meanwhile;
and have the owner decide once whether a labelled GLM-5.3 decision may stand in for the
Opus step during an outage (never inferred by the controller). Re-run the Opus step on
the original head when the provider returns, and re-verify the head has not moved.

## V. Test hygiene: a gate wrapper must print the pass count, not the last output line **[controller]**

The lab gate wrapper (`gate_ody.sh`, odysseus pattern) prints `tail -1` of pytest and already
passes `-q`. On 2026-12-15 a full-suite request for PR #417 added a second `-q` (`-x -q`),
so pytest ran as `-qq`, which prints no final count line; the last line was the warnings
footer, `tests=[-- Docs: https://docs.pytest.org/...]`, a line with no pass count that does
not show whether the run completed or passed. (Checked with a trivial warning-emitting
test: one `-q` ends with the count line, `-qq` ends with the docs URL and no count.) (The suite was
then rerun and its real summary, `11322 passed`, was read directly.)
Effect: "full suite green" is recorded only from a finished pytest process's exit status 0
together with its completed summary line containing a pass count. Pytest omits a `failed`
count on success, so the check is the exit status plus a pass count, never a pattern that
also matches a failing summary.
Sketch: have the wrapper refuse a caller verbosity flag that would silence the summary (a
second `-q`), capture pytest's exit status (`rc=${PIPESTATUS[0]}`), print `rc`
and the summary line together, and treat a missing summary or non-zero `rc` as a gate
failure rather than a pass. When a job is started detached (a shell `&` inside a background
task), the completion notice belongs to the wrapper, not the job: wait on a file the job
writes only when it has finished (its `rc` file), not on an output file that can exist
while pytest is still running.

## W. Ops: a paginated read's per-call timeout bounds the whole inventory **[controller]**

Before PR #419, the lazyUsage periodic sweep never set `last_success_at` while obsidian-PhD
#607 (1,993 changed files, 20 pages at 100 per page) was open: its card scan ended
`github_read_unavailable`, leaving the sweep at 25 of 26 PRs (runs 9736d472 and 2ef50d40,
2026-12-11). The first diagnosis blamed the file count and page size. Measurement showed
the actual cause: `merge_evaluation_stage._get` runs a paginated read as one
`gh api --paginate --slurp` subprocess with `timeout=min(8, remaining)`, so the 8 s covers
all 20 pages together. On the lab on 2026-12-15 the full read took 13.3 s and 16.5 s. A
read-only experiment through the real `pr_visibility._embedded_cards` for #607 failed
after exactly 8.0 s with the then-current code and completed in 15.5 s with a 30 s ceiling
for paginated reads. After #419 was merged and deployed (2026-12-15), the first periodic
sweep of a fresh run recorded `last_success_at` at 21:49 UTC, and that run's pull-request
ledger shows obsidian-PhD #607 last seen at 21:48:57 UTC with `card_scan_error: null` and
its embedded card id recorded, and all 34 open obsidian-PhD PRs in the ledger with a
recorded card scan and no scan error. This is one run, not a soak.
Effect: a sweep over a very large PR completes instead of staying incomplete, and a
timeout is sized from a measured duration rather than from a guess about the cause.
Sketch: PR #419 gives paginated reads a separate 30 s ceiling (single reads keep 8 s; the
shared 45 s budget still bounds both). Headroom at GitHub's 3,000-file cap is an
extrapolation (about 20-25 s), not a measurement. A timeout that wraps a paginated
subprocess is a per-inventory bound that looks like a per-call bound: size it from the
operation's measured duration, and record that duration in the observation so an inventory
that is growing toward its ceiling is visible before it times out.

## X. Ops: a provider's account-level limit is classified as a 15-minute rate limit **[controller]**

On 2026-12-15 the GLM account's weekly-or-monthly limit was exhausted (the message states a
reset of 2026-12-20 20:14:26 in a zone the provider does not state; read here as UTC+8, which
would be 12:14 UTC, an inference described in the sketch). Times below are UTC. The lab made
four failed GLM launches against it: executions 249f3b5d, ce43edd8 and dac3ade2 in run 628db4c7
(parked at 21:41, 22:11 and 22:52) and one more at 23:13 in its successor run 3fc311b9
(identified here by run and time only). Run 3fc311b9's counters record one paid call for its
launch; run 628db4c7's counters could not be rechecked when this was written, so budget use is
not claimed for its three launches. No provider billing record was checked for any of the four
launches, so what the provider charged is not claimed. The dac3ade2 launch, on a reconnaissance card, took 179 s. After the 22:11 failure the recorded
provider health was `rate_limited`, "provider rate limited", with a retry 15 minutes after that
outcome (22:26:09); the next launch was admitted under that snapshot. Run 628db4c7's ledger
labels its launches `quota_parked` and its pause reason reads "provider-stated reset pending",
although no reset was parsed. Captured from the launcher in the mode the lab uses
(`--output-format json`) while exhausted: `is_error: true`, `api_error_status: 429`,
`duration_ms: 182043` (presumably the CLI's own 429 retries) and a result of `API Error: Request
rejected (429) ... [1310][Weekly/Monthly Limit Exhausted. Your limit will reset at 2026-12-20
20:14:26]`. The launcher path maps any 429 to `rate_limited` from the API status alone, and the
provider-outcome classifier gives `rate_limited` a 15-minute retry; the stated-reset parser
sits only in the usage-limit branch and reads "try again at", which is Codex's wording.
Intended effect: no launch against the exhausted pool before the interpreted reset, instead of
the 15-minute retry recorded after the 22:11 failure (the four failed launches were 30, 41 and 21
minutes apart), so failed probes stop costing paid-call budget and up to a launch timeout.
Whether that holds, and how the pool recovers, is for verification after the reset: a successful
launch after the inferred reset shows recovery, the provider's usage page shows the quota status,
and that no launch was admitted before the reset needs the admission or execution records.
Sketch: PR #420 treats a 429 whose result, after a short prefix such as `API Error: Request
rejected (429) · `, is the `[1310]` limit-exhausted message as
`quota_exhausted` with its stated reset, through the existing quota branch and its seven-day
cap, and records that in the outcome the health is classified from. It reads the stamp in the
inferred zone and rounds it up to the minute; a stamp already past (while the provider still
reports the limit) is recorded as an assumed one-hour wait; every other 429 keeps its short
retry. The zone
comes from the request id in the same message, which appears to embed the server clock (its
leading digits read as a date and time): two captures were
within a second of exactly eight hours ahead of UTC. That is an inference for the stamp, not a
statement by the provider. If the real reset is later than the inferred one, probes after the
inferred time each get an assumed one-hour wait before the next retry is eligible (actual launch
timing also depends on scheduling and admission); if earlier, the pool reopens late. Checks still
owed: a successful launch after 2026-12-20 12:15 UTC would show recovery, the provider's usage page
would show the quota status, and the admission records would show whether anything was admitted
before the reset.

## Y. Policy: check evidence statements against primary files before review, not after **[controller]**

Three errors on 2026-12-15 each reached review as a statement that did not match its primary
record, as later checks showed; the first also survived four Sol rounds whose packets carried it:
(1) two cards recorded Sol's verdicts on one PR (#362) the wrong way round and with the wrong date (CHANGES_REQUIRED and APPROVE swapped between two heads; 10 December
for 7 December). It was introduced by the fix to a Sol P1 on that very row in the first round,
passed four Sol rounds (one per head), and was found by Opus from the verdict files and commit
times. Correcting the date then left two reference ids (one per card, each in two fields) still
carrying the old date, which made the next Sol check fail and cost one more round. (2) Finding U
recorded a misread provider error as an Opus outage; Sol approved it with the provider and the
parked status marked unchecked. The error code in the captured message exposed it, and it was corrected
at the Opus step. (3) Finding V gave a cause for a missing pass count that was wrong; a
three-line test showed the real one (a duplicate `-q` making `-qq`; see V).
Intended effect: verdict, head and date errors like (1) are caught by a cheap check at packet
build, and (2) and (3) by the evidence and reproduction rules below, instead of by repeated
review rounds, so review budget goes to real defects. Review rounds and the lab's own advisories draw on one
Codex window, which ran out twice that day (UTC resets 22:17 and 2026-12-16 03:21).
Sketch: at packet-build time, verify each "verdict V at commit C on date D" statement against
the named verdict file (first line and file date) and the commit's own time, where the verdict
record is bound to that head; when a fact is corrected, search the whole diff for every derived
form of it (dates inside ids, summaries, descriptions) before the next round; read a provider
error by its own error code and wording, which needs its own evidence check; and record a cause
only when it has been reproduced, otherwise label it a hypothesis.

## Z. Ops: GitHub Actions has recorded no completed run on the main repository since 2026-11-06 **[controller]**

Read from the Actions API on 2026-12-16 (about 04:50 UTC, times UTC): the odysseus repository
is public, not archived or disabled, with Actions enabled and every action allowed. It lists ten
workflows as active: nine workflow files (CI, secret scan, PR-description check, dependency
review, container scans and others) and GitHub's Copilot pull-request reviewer. Its most recent
completed run is "ci / PR checks" on 2026-11-06 16:54; one "dynamic" Copilot run has been queued
since 2026-11-18 11:07, and a query for runs created from 2026-11-07 to 2026-12-16 returned that
queued run only, although at least 100 pull requests were opened in the period. The workflow files
were last changed on 2026-10-25. The obsidian-PhD repository, which is private and has the same
owner, has its most recent run on 2026-12-15 22:53, which makes an account-wide minutes limit
unlikely; misumi defines no workflows. The pull requests checked on 2026-12-16 (#418 to #424)
report no check runs, check suites or statuses, and `dev` has no branch protection and no rulesets.
AGENTS.md's chain step "Deterministic checks pass on the exact head or evidence (required checks,
tests, lint)" was therefore met on its required-checks part only vacuously; tests still ran on the
lab (the full suite ran at #420's exact head). The cause is not determined from the data read: a
repository or account setting, or a stuck queue, are possible. Effect: the secret scan (gitleaks
with its default rules, so credentials only) has not run on any pull request in this period, so
credential checking rests on the reviewers' own scans. The workflows read from `dev` on 2026-12-16
include no check for personal details or hostnames, so the AGENTS.md rule against personal details from
private sources, and the controller's own no-hostnames checklist item, rest on reviewers whether or
not Actions runs. The PR-description check
script requires Summary, Linked Issue, Type of Change and "How to Test" sections and an "I searched"
box; the descriptions of #420 to #424 lack the last four, so they would be expected to fail it if it
ran, which is read from the script and the descriptions, not observed. Sketch: the owner looks at the repository's Actions settings
and notifications; meanwhile the Opus decision step records its scan of the added lines in the PR's
decision-chain section; and the merge-evaluation sweep could report "workflows defined, no
completed run in N days" as a controller blocker so the gap is seen when it starts, not weeks later.

## AA. Policy: evidence text needs a claims pass before the first Sol round **[controller]**

Four pull requests were reviewed on 2026-12-16 (#420, code; #421 to #423, docs and evidence);
between them they took 14 Sol review calls (one verdict file each): five CHANGES_REQUIRED rounds on
the controller-written #420 and #421 and three on #423, which a lazyUsage Codex execution wrote. For #423, Sol's rounds returned CHANGES_REQUIRED on sentences that said more than
their record: continuity of a restart finding through the write's finalisation (the join named
only the process that served a later resume), a budget reason that read as confirming a stored cap
the packet did not tie it to, and a wall-clock cap described as authorised when the owner's recorded
instruction removed time limits and did not name the seven-day value (Opus later ruled that the
2026-11-26 instruction covers a finite seven-day backstop). For #422, Sol approved the first head,
but Opus decided NO because a status line added by an earlier fix said the 2026-12-07 section was
not yet Sol-verified, which the card's own recorded Sol verdict on PR #371 contradicts: the
pre-review introduced that error and the decision step caught it. The Opus pre-review before Sol
found factual points Sol, without the repository, could not (PR #317's content); Sol found the scope
overclaims the pre-review had tolerated. Effect: Sol calls are spent on sentence scope that a pass
over the text can list. Sketch: extend Y with a claims pass at packet-build time: list every
sentence that contains "verified", "authorised", "all", "passed", "no X" or a count, and name the
record that carries each; the executor's prompt asks it to state the observed window and cite the
record inline; the Opus pre-review runs to clean before the first Sol call, and a fix made after it
gets the same pass.

## AB. Hygiene: lazyUsage executor commits on public branches carry a personal author address **[controller]**

Commits made by lazyUsage executions (checked on the two of 2026-12-16 and on five executor
commits of 2026-12-10 and 2026-12-11, whose ids are kept in the controller's notes) have an author
address that is not a noreply address; on the two commits of 2026-12-16 the committer address is
the same. It is a consumer-mail address, which this record treats as personal. The authors of the
last 100 commits on `dev` all use a noreply address. The address is deliberately not quoted here. The two
squash merge commits checked (#422 and #423) have a noreply author and no trailer carrying it in
their messages; that every squash merge does so is not established. The branch commits stay visible on the pull request pages of a public
repository. Sketch: set the executor's git identity to the noreply address in the lab execution
environment (a lab configuration change that needs an operator with lab access), and have the
controller check each squash commit's author and body for an address after the merge, passing an
explicit body at merge so the default list of co-authors is not used.

## AC. Ops: the Codex weekly window was at 4% remaining on 2026-12-16 **[controller]**

`am usage` at 2026-12-16 04:37 UTC reported Codex's primary five-hour window with 68% remaining
(resets 08:26) and its secondary weekly window with 4% remaining, resetting 2026-12-19 12:09, so
the weekly window opened about 2026-12-12 12:09 if it is seven days. In that window this
controller's Sol verdict files include 25 on 2026-12-15 and 2026-12-16 (14 of them on 2026-12-16
for #420 to #423) and 14 earlier ones from 2026-12-12 12:09 onwards on obsidian-PhD #726 and odysseus #413, #415 and
#416; two lab
Codex executions of 2026-12-16 are traceable (fbd16033 and 10a98dfd, about 8 and 5 minutes), and
the lab's own Codex advisories and executions use the same Codex account (the premise of finding Y's
scoped Codex-window statement). How the 96% was divided is not measured: a re-read
at 04:49 returned the same 04:37 observation, so a per-call cost cannot be read from it. The
owner's routing rule falls back from Codex to GLM, and the GLM pool is unusable until its stated
reset (about 2026-12-20), so if the weekly allowance is used up before its reset on 2026-12-19 the
Sol step has no second lane until then. Sketch: read `am usage` before a Sol batch and record the remaining
percentage in the batch's output; run one Sol round per head after the Opus pre-review is clean
(AA); keep the last of the window for code and security heads; let docs-only evidence heads wait for
the reset when the weekly window is below an agreed floor, instead of consuming it. The floor is an
owner choice, since the owner's instruction of 2026-12-10 is no usage ceiling and a stop only on
real limit errors.

## AD. Data: no per-finding Opus ruling joined to a Sol call was located, so the replay's labelled set is empty **[controller]**

The lazyUsage run of 2026-12-16 implemented the next step of the Sol-packet-efficiency card's NOT YET
decision (PR #422). In the lab routing log from 2026-12-02 to 2026-12-16 04:16 UTC it counted 46
observed launches: 26 generic `codex-cli` and 20 attested `gpt-6.2-sol`; of the 20, 15 carry neither
subject nor head, 2 head only, 3 both. No Opus ruling joined to any of them by subject, head and
finding was located in the record checked, so the labelled set is empty and all four replay
arms are unrun. Two further limits follow from how the calls are made: Sol calls the controller
makes from the laptop run outside the lab, so the lab's routing log would not be expected to record
them (the eight controller Sol calls on #420 and #421 made between 03:26 and 03:44 were not among
the three subject-and-head records, which is consistent with that but does not show it, since
records lacking subject or head were not matched to them), so the log may not be the universe of
review calls; and the rulings and verdicts of this cycle are prose in
pull request descriptions, with the verdict files on the controller's machine. Sketch: extend the
existing review-receipt format (the receipts under `automation/review/agent-tasks/review-receipts/`
pre-date the window) with subject, head, finding id, severity and ruling, and have the controller's
Sol batch write the call's identifier and head beside each verdict, so a ruling can be joined to a
call.

## AE. Code: skipped chain steps (verification, acceptance) were not dispatched while Codex was open **[controller]**

On 16 December, with `am usage` reporting the Codex weekly window at 98% remaining at 21:13 UTC (finding AC's 04:37 reading was 4%; the change in reported headroom is not explained here), a fresh run (644c3432, dev 489d6a39) dispatched nothing:
0 paid calls, 8 no-delivery turns and 9 tool calls, ended `budget_exhausted` on `max_no_delivery_turns` 38 minutes
after it started (finding D's charge, at the 300 s recheck). Its checkpoint's `skipped` map (read from `am lazy status`;
this is how to read skip reasons) listed 40 cards (the map keeps at most 40, so these counts are lower bounds): `awaiting_owner_approval` 11, `awaiting_owner_acceptance` 8,
`execution_host_not_a_worker` 6, `awaiting_verification` 4, `requires_zotero_unavailable` 3,
`execution_host_unresolved` 3, `protected_handoff` 2, `write_scope_missing` 2, `requires_mcp_unavailable` 1.
Twelve of the 40 (8 acceptance, 4 verification) wait on steps that AGENTS.md's decision-authority chain (deterministic checks, then Sol, then Opus) decides rather than the owner, and the run dispatched none of them. Its owed-review list held 38 items,
25 of them of the same kind (11 verification, 10 owner_acceptance, 4 independent_review) and 13 waiting on owner approval.
Finding N covers partial deliveries judged NOT YET; it does not cover a step that runs a verification or an acceptance
decision for an owed item.
Finding F (rank verification first) and A's last sentence assume a verification that can be dispatched; this finding is that this run dispatched no verification for its owed debts, and the claims pass found no step that would (see below).
Effect: in this run no paid call was made while Codex was open and 12 skipped cards waited on these steps; whether those
cards were otherwise eligible was not checked.
Sketch: add a step that runs the owed chain step on the recorded head (deterministic checks, then a Sol call tagged with
subject, head and function), returns the result for the controller to record on the card, and queues the Opus decision.
In the runtime, `_recent_blocker` (src/lazy_usage_runtime.py) returns both codes from an owed debt, to stop a finalised
write being implemented again, and the debt clears only from records on the owner card (passing `verification_evidence`,
a settled status or an Opus `acceptance_decision`) or an explicit supersession; the Opus claims pass found no step that
dispatches either for such a debt, but did not read every dispatch path. Both
acceptance paths come from an owed `owner_acceptance` debt (after recorded verification, or after a
`delivered_pending_acceptance` outcome at the same revision), not from the card's own gate; which path each of the 8
took was not read. Not checked: what the 9 host skips share (the earlier host findings may cover them).

## Context numbers at writing time

Open PRs: odysseus 16, obsidian-PhD 89 (corrected 2026-12-02; an earlier query was capped at 30), misumi 4. Ledger: 11 awaiting_approval,
16 unverified, 5 owner_acceptance, 2 protected_handoff. Codex weekly 98% (parks until
2026-12-05 14:23Z). Advisor: 2 verdicts, 6 hints auto-adopted, 4 proposals (this document).
