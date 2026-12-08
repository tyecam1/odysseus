# Agent lobby notes ledger implementation package

Draft for future promotion by the estate controller. The owning task keeps its existing delivery and acceptance authority. [Charter](../../docs/agent-lobby/charter.md), [ledger design](../../docs/agent-lobby/notes-ledger-design.md), [threat model](../../docs/agent-lobby/threat-model.md)

## Entry conditions

Record the accepted owner-communication revision, the resulting Discord decision-card and fallback de-duplication policy, and the exact promoted scope. Confirm identity binding, read/write/triage permissions, retention and the default-off configuration before activation. Use the existing lease and worker qualification checks and a fake sender for implementation and verification. Apply the 25 November authorization to reuse the existing mirror within the promoted scope. External permission changes, custody of the webhook URL and the household trial remain owner decisions. [Owner-communication task](agent-tasks/ready/2026-11-21-owner-communication-grapheneos-inbox-restricted-email.agent-task.md)

## Candidate change surfaces

| Surface | Intended change |
| --- | --- |
| `src/agent_lobby_notes.py` and `core/database.py` | Implement typed provenance, admission and disposition. Use the existing persistence layer for notes, bounded de-duplication and atomic mirror delivery state. Confirm how storage migrations and rollback work on the target runtime. |
| `routes/estate_routing_routes.py` and existing auth middleware | Reuse authenticated request handling with dedicated scope checks, tenant/repository isolation and server-verified agent identity. Fail closed if the existing identity cannot attest the run and model. Keep personal notes access outside this route. |
| `src/lazy_usage_runtime.py` and `src/owner_decisions.py` | Integrate a bounded delivery step into the existing lifecycle. Expose only a narrow server-side `NOTE` send boundary after promotion, reusing the existing credential custody and transport. Preserve decision rendering, de-duplication and inbox behavior. A retired decision projection must leave the reusable sender intact. |
| `tests/test_agent_lobby_notes.py`, `tests/test_agent_lobby_notes_routes.py`, `tests/test_owner_decisions.py` and existing owner-inbox and alert tests | Verify storage, auth, retention, rendering, delivery and rollback with an injected fake transport and the current decision and alert regressions. |

Offline consolidation, digest presentation and broadening note intake each require their own intake review under the charter. They are outside the first implementation slice.

## Verification and release evidence

1. Prove default-off read, write and send behavior. Exercise scope, tenant, repository and source isolation, provenance mismatch, any signed provenance binding and rejection of anonymous access in bypass modes.
2. Exercise hostile content, malformed pointers, forged provenance and prohibited sensitive data using synthetic fixtures. Verify `NOTE` rendering, no mentions or previews, and no note body or private URL in logs, API errors or worker inputs.
3. Exercise simultaneous submissions, matching and conflicting retries, repeated finding IDs across revisions, delivery claims, uncertain transport failures, restart, retention and restored state. Demonstrate that current and previously delivered owner-attention items are suppressed by the accepted channel policy. Run the existing decision, inbox and alert tests with the outbound notes path both disabled and enabled against the fake.
4. Disable while work is queued and while a send is in flight. Verify the ledger's disposition survives, canceled work stays canceled on restart and the existing owner flows continue. Document any irreversible effect before a live mirror decision.
5. Run the deterministic checks and obtain independent verification and the owning acceptance decision on the reviewed revision. For live use within the promoted scope, record merge, deployed revision, permitted real-path exercise and rollback before claiming rollout. Keep the Misumi trial owner-gated.
