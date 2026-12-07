# Mobile owner inbox parser handoff

On 2026-12-02 the lab worktree was based on `4aaaec273c7cb5fca701d9b69b9140feea5c97ab`. The estate database confirmed that execution `f452d77f-4130-491e-8e45-aae2905fd3bc` was running the owning task under active lease `535824f7-f64a-4140-9f4d-acf3a21c36d1`. This is the parser slice permitted by the card’s ordering exception. The three fix-round PRs remain open with review holds. [Owning task](agent-tasks/ready/2026-11-29-mobile-complete-owner-surface.agent-task.md) · [Initialiser](../../docs/initialising-prompts/estate-queue-priority-execution-v2.md) · [PR #349](https://github.com/tyecam1/odysseus/pull/349) · [PR #350](https://github.com/tyecam1/odysseus/pull/350) · [PR #351](https://github.com/tyecam1/odysseus/pull/351)

## Parser and acknowledgement behaviour

- `approve O1-O8` expands to eight explicit labels. A missing, duplicate, stale or protected approval target refuses the batch before any action. The existing comma syntax accepts `approve P1,P3` and leaves P2 open.
- `approve 07: odysseus staged` resolves O7 and checks the supplied title against the displayed name or card line. A protected approval still requires the delivered confirmation and a subsequent reply.
- `@0049:3 O1` requests details using O1 on the current topic. The copied reference carries no decision verb.
- An unparsed reply gets examples of the accepted formats. Periodic recovery for unhandled entries in the retained log uses the same formats. It honours the acknowledgement cap, leaves an armed confirmation’s topic alone, retries failed sends, and appends evidence when the transport accepts an acknowledgement. Historical recovery never submits a decision.

## Verification and outstanding evidence

- The lab worktree passed 456 tests across `tests/test_owner_inbox.py`, `tests/test_owner_inbox_runtime.py` and `tests/test_owner_ledger.py` with umask `022`. `git diff --check` passed.
- The broader alert and checklist run passed 187 tests. Three alert transport fixtures could not create loopback HTTP sockets in this sandbox. The existing owner-decisions route test timed out in Starlette’s test client, and a minimal FastAPI test client request reproduced the timeout without the repository code.
- The inbox tests exercise the three reported forms, the comma list, a protected or invalid range, a mismatched title, topic isolation and a nine-entry historical replay. The replay uses synthetic inputs and an injected phone transport. It produced an acknowledgement for each entry and applied no decisions.
- The host-local evidence file held no entries dated November 29. Its state snapshot showed O2, O3 and O6 as `withdrawn`. A live acknowledgement of the nine reported messages and the required `answered` reconciliation still need evidence from the deployed path.
- The canonical preflight admitted deterministic tests on `hz2-workstation`. GLM-Flash was unqualified there, the Codex review route reported `provider codex: unknown: launch outcome not recorded`, and the registered Claude read-only launcher supports only Sonnet and Opus. V3 independent verification remains owed.
- HEAD still gathers only `owner_approval` debts for inbox candidates. The ledger’s active decision kinds are approval, decline, defer and escalate. Acceptance posting, S-labelled controller execution and outcome records, credential-gate decision posting, and reconciliation of valid in-card approvals remain behind the fix rounds.

The parser changes await governed finalisation, independent review, merge and deployment. The owning card stays `ready`. Acceptance or S-item live proof and a green lab suite on the owning task’s delivery commit remain pending.
