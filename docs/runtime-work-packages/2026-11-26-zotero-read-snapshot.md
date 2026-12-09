# Zotero read-only snapshot

Codex `gpt-6.2-sol` implemented the owning card
`odysseus:ready/2026-11-26-zotero-read-snapshot.agent-task.md` under
`estate-queue-priority-execution@v2` from Odysseus base
`b87720ae6fc33c0b4be5c758a99e2bf0c1046884`.

## Runtime

`requires_zotero_read: true` uses a verified snapshot on the lab host. The
existing feasibility gate reports `zotero_snapshot_missing`,
`zotero_snapshot_stale` or `zotero_snapshot_invalid` when it cannot use one.
Repository reconnaissance can run without a snapshot. Either
`requires_zotero_write: true` or legacy `requires_zotero: true` keeps the
existing `requires_zotero_unavailable` gate, including when both read and
write are declared.

`python -m src.zotero_snapshot /absolute/path/to/zotero.sqlite` publishes an
SQLite backup, `library.json`, `library.bib` and `manifest.json` together.
The manifest records UTC creation time, source path, count of exported
bibliographic items, and SHA-256 digests for the database and both exports.
The bundle stays private to the lab account. The database includes Zotero's
internal records. The exports contain bibliography metadata, and the
builder copies no attachment files or Better BibTeX cache. Attachment
retrieval continues through its existing owner-governed path. Generated
BibTeX citation keys use the library ID and Zotero item key.

Set `ODYSSEUS_ZOTERO_SNAPSHOT_DIR` to override the default
`${ODYSSEUS_DATA_DIR}/zotero/snapshots`. Set
`ODYSSEUS_ZOTERO_SNAPSHOT_MAX_AGE_HOURS` to override 48 hours. The runtime pins
the verified bundle for each consuming dispatch, supplies its hash and date
to the worker for inclusion in produced artifacts, and records that
provenance in the execution ledger. The helper opens the pinned copy with
SQLite `mode=ro`.

For an authoritative database directly reachable from the lab, set
`ODYSSEUS_ZOTERO_SOURCE_DB` to its absolute path in the deployed service
environment. When enabled, the existing in-process task scheduler refreshes
at startup and every 24 hours. A failed backup leaves prior snapshots
available through their configured age limit. Each successful publish removes snapshot directories older than seven days.

## Protected handoff

The documented lab mirror at `/home/agent/projects/data/zotero.sqlite`
opened read-only and its schema supported the export query. Its observed
file modification date was 2026-05-26. Freshness relative to the current
laptop library has no supporting evidence.

The laptop Zotero library operator owns this `protected_handoff`. Quit Zotero
and prepare a consistent standalone copy of `zotero.sqlite` from the laptop's
configured Zotero data directory. Transfer that file daily while the audited
work is active. Stage the copy privately on the lab, then rename it into
`hz2-workstation:/home/agent/projects/odysseus-aoteru/data/zotero/incoming/zotero.sqlite`.

Publish each fresh transfer by invoking `python -m src.zotero_snapshot` with
the destination file as its argument from the deployed Odysseus checkout and
service environment. Keep automatic refresh disabled for a periodically
copied input so a missed transfer lets the last snapshot expire. Recheck after
the first owner-authorized copy is published on the deployed runtime.

## Five-card fixture dry run

The five `review/` cards with legacy `requires_zotero: true` were read
from the PhD checkout at `e5f3c282a5e4c63e2eba189c990cd2e540c09a23`. The run
used a fresh local fixture snapshot and a stubbed eligible reviewer route. Each trial substituted
`requires_zotero_read: true` for the legacy flag in memory and used the
runtime feasibility check. This was a deterministic test with no model
dispatch and no owner-card mutations.
The PhD checkout's existing BibTeX parser recovered the fixture citekey,
which matched the item parsed from the JSON export.

| PhD review card | Existing metadata | In-memory read trial |
| --- | --- | --- |
| `2026-07-06-j1-section-3-evidence-pass` | `requires_zotero_unavailable` | Feasible |
| `2026-07-28-j1-cross-field-comparator-context-scout` | `requires_zotero_unavailable` | Feasible |
| `2026-07-28-j1-section-3-unsupported-claims-repair` | `requires_zotero_unavailable` | Feasible |
| `2026-08-02-zotero-broken-reference-repair-classification` | `requires_zotero_unavailable` | `execution_host_not_a_worker` |
| `2026-08-11-evidence-system-v3-local-validation` | `requires_zotero_unavailable` | `execution_host_not_a_worker` |

Fixture provenance: `967864a6389f2da91fe75b3e61fd6136302c693318f1e8e9ae4f6dab3b396d40`
at `2026-11-29T01:07:47.084882+00:00`. The trial checks only runtime
feasibility. The PhD owner controls metadata changes and the two laptop
placements. Live acceptance remains with the five deployed-path runs.

## Verification and delivery

The snapshot and delivery test files passed under the lab Python 3.12
environment (63 tests). Those checks used no model inference.
An additional SQLite fixture check preserved a committed WAL row in the
standalone verified copy.

The standard full pytest invocation stalled when the sandbox blocked
asyncio's wakeup socket with `EPERM`. A temporary test runner used a local
OS pipe for asyncio wakeups and ran all 11,056 tests. It reported 10,917
passed, 66 skipped, 5 xfailed, 65 failed and 3 errors. All 68 failing or
erroring test IDs reproduced the same outcome on the unchanged base in the
same sandbox. The full-suite verification gate remains open.

The broader related files reported 508 passed, 1 skipped and 2 failures.
Both failures in `test_lazy_usage_reliability.py` reproduced on a separate
checkout of the unchanged base. One stopped in `stopping` rather than
reaching `budget_exhausted`. The other omitted the failure ledger entry
after an operator stop.

The independent gate is `V3_INDEPENDENT_MODEL_ADJUDICATION`. Sol shares the
implementer's OpenAI family. Estate preflight rejected GLM-Flash as
unqualified on `hz2-workstation` and recommended the existing read-only GLM
lane. The sandbox could not reach the registered backend and had no
configured estate client for dispatch. At the end of the lab run (29 November), independent review, PR publication, merge, deployed refresh and live acceptance were pending.
