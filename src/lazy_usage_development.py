"""Evidence-bound suggestions for a gated lazy-usage frontier.

Only inbox reports are written to disk. Development suggestions are run
checkpoint evidence and require the owning repository's usual intake path.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import uuid4

from scripts import agentic_context as cards
from scripts import agentic_portfolio as portfolio

OUTPUT = Path("automation/review/triage")
PR_LIMIT = 3
ARCHIVE = ("done", "rejected", "superseded", "cancelled")
TERMINAL = frozenset({"done", "completed", "rejected", "superseded", "closed", "cancelled", "canceled"})
HUMAN = frozenset({"human", "handoff", "human-approval", "human-handoff"})
REPAIR_CODES = frozenset({"no_deliverable_surface", "write_scope_missing", "deliverable_outside_review_area"})
HOST_CODES = frozenset({"execution_host_unresolved", "execution_host_not_a_worker", "execution_host_not_selected",
                        "requires_local_model_unavailable", "requires_mcp_unavailable", "requires_web_unavailable"})
FAILURE_CODES = frozenset({"failure_backoff", "failed", "repeated_failure", "failure_diagnosis"})
SIBLINGS = {
    "zotero_snapshot": "2026-11-26-zotero-read-snapshot",
    "attestation_backfill": "2026-11-26-card-hygiene-validator-and-sweeper",
    "card_repair": "2026-11-26-card-hygiene-validator-and-sweeper",
    "verification_debt": "2026-11-26-mechanical-verification-and-advisor-acceptance",
}
TIERS = {
    "zotero_snapshot": 0, "attestation_backfill": 0, "card_repair": 0, "host_repin": 0, "failure_diagnosis": 0,
    "verification_debt": 1,
    "flaky_test": 2, "documentation_drift": 2,
    "challenger_prompt": 3,
    "retrospective": 4,
    "owner_preparation": 5,
}
METRICS = {
    "flaky_test": "nonreproducible_test_failures",
    "documentation_drift": "documentation_mismatches",
    "challenger_prompt": "parent_prompt_eval_failures",
    "retrospective": "repeated_gated_attempts",
}
# Scope evidence is structured. No prose from task bodies or provider errors
# becomes an advisor instruction or a candidate's evidence reference.
CODE = re.compile(r"[a-z][a-z0-9_-]{0,119}\Z", re.I)
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
EXECUTION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
SLUG = re.compile(r"[\w.-]+/[\w.-]+\Z", re.ASCII)
PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)\Z", re.I | re.ASCII)
PROPOSAL_ID = re.compile(r"dev-[0-9a-f]{16}\Z")
LAZY_BRANCH = re.compile(r"task/lazyusage-[0-9a-f-]{36}-([0-9a-f]{10})\Z")


@dataclass(frozen=True)
class Card:
    repo: str
    root: Path
    bucket: str
    name: str
    meta: dict
    digest: str
    error: str = ""

    @property
    def ref(self):
        return f"{self.repo}:{self.bucket}/{self.name}"

    @property
    def key(self):
        return _task_key(self.meta.get("task_id")) or _task_key(self.name)

    @property
    def terminal(self):
        return self.bucket in ARCHIVE or _fold(self.meta.get("status")) in TERMINAL

    @property
    def priority(self):
        return _fold(self.meta.get("priority"))


def _fold(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def _task_key(value):
    if not isinstance(value, str):
        return ""
    return cards._task_key(value).split(":")[-1].casefold()


def _local_key(value, repo):
    if isinstance(value, str) and ":" in value and value.partition(":")[0] != repo:
        return ""
    return _task_key(value)


def _list(value):
    return value if isinstance(value, list) else [value] if isinstance(value, str) else []


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _priority(value):
    return portfolio.PRIORITY.get(_fold(value), 9)


def generated(meta):
    return meta.get("self_generated") is True or _matches(PROPOSAL_ID, meta.get("development_proposal_id"))


def _human(card):
    return (card.bucket == "blocked-human" or any(_fold(card.meta.get(k)) in HUMAN
            for k in ("executor", "execution_mode", "task_type")))


def _owner_class(card):
    meta = card.meta
    return (_human(card) or cards.owner_gate_tier(meta) == "owner" or meta.get("disposition") == "human_gated"
            or bool(meta.get("owner_gate") or meta.get("protected_gate")))


def _protected(card):
    return _owner_class(card) or card.meta.get("approval_required") is True


def snapshot(roots):
    """Read canonical cards and their archives through the portfolio's safe readers."""
    found, warnings = [], defaultdict(list)
    for repo, root in roots.items():
        if repo not in portfolio.LAYOUT:
            continue
        queue_rel, buckets = portfolio.LAYOUT[repo]
        try:
            queue = cards.queue_path(root, Path(queue_rel))
        except (OSError, ValueError):
            warnings[repo].append("queue_unreadable")
            continue
        for bucket in (*buckets, *ARCHIVE):
            try:
                if cards.bucket_folder(queue, bucket) is None and (queue / bucket).exists():
                    raise NotADirectoryError
                names = cards.card_names(queue, bucket)
            except (OSError, ValueError):
                warnings[repo].append(f"{bucket}:bucket_unreadable")
                continue
            for name in names:
                try:
                    # The archive buckets are local-only and need the same filename restrictions.
                    portfolio.parse_ref(f"{repo}:inbox/{name}")
                except ValueError:
                    warnings[repo].append(f"{bucket}:unsupported_filename")
                    continue
                digest = ""
                try:
                    content = cards.read_card(queue, bucket, name)
                    digest = sha256(content.encode("utf-8")).hexdigest()
                    meta, _ = cards.split_card(content)
                except (OSError, ValueError) as exc:
                    error = exc.label if isinstance(exc, cards.Refused) else "unreadable_card"
                    found.append(Card(repo, root, bucket, name, {}, digest, error))
                else:
                    found.append(Card(repo, root, bucket, name, meta, digest))
    return found, dict(warnings)


def _fields(card, parents):
    meta = card.meta
    findings = [row["code"] for row in cards.hygiene_findings(
        meta, name=card.name, bucket=card.bucket, parents=parents)]
    for field in ("task_id", "title", "task_type"):
        if not _fold(meta.get(field)):
            findings.append("missing_" + field)
    if card.priority not in portfolio.PRIORITY:
        findings.append("missing_priority")
    if _fold(meta.get("status")) not in {"inbox", "open", "ready", "proposed"}:
        findings.append("status_needs_reconciliation")
    if meta.get("blocked_by"):
        findings.append("blocked_by")
    mode = _fold(meta.get("execution_mode"))
    if mode == "implementation" or _fold(meta.get("task_type")) == "implementation":
        paths = meta.get("allowed_paths")
        if not _fold(meta.get("result_path")) and not (isinstance(paths, list) and paths and all(map(_fold, paths))):
            findings.append("write_scope_missing")
        if not _fold(meta.get("result_path")) and not meta.get("outputs"):
            findings.append("result_path_missing")
    return findings


def triage(repo, inventory, warnings=()):
    """Use explicit relationships and exact same-owner identity/title matches."""
    rows = [card for card in inventory if card.repo == repo and not card.error]
    parents = cards.referenced_parents(card.meta for card in rows)
    by_key, by_title, superseded = defaultdict(list), defaultdict(list), defaultdict(list)
    # Non-inbox cards take precedence over duplicate inbox copies.
    for card in sorted(rows, key=lambda c: (c.bucket == "inbox", c.ref)):
        by_key[card.key].append(card)
        if title := _fold(card.meta.get("title")):
            by_title[title].append(card)
        if not card.terminal:
            for prior in _list(card.meta.get("supersedes")):
                superseded[_local_key(prior, repo)].append(card)

    proposals = []
    for card in inventory:
        if card.repo != repo or card.bucket != "inbox":
            continue
        meta = card.meta
        title = _fold(meta.get("title"))
        relationships = _list(meta.get("duplicate_of")) + _list(meta.get("duplicates"))
        explicit = next((peer for value in relationships for peer in by_key[_local_key(value, repo)]
                         if peer.ref != card.ref), None)
        duplicate = explicit or next((peer for peer in (*by_key[card.key], *by_title[title])
                          if peer.ref != card.ref and (peer.bucket != "inbox" or peer.ref < card.ref)), None)
        successor = next((peer for peer in (*by_key[_local_key(meta.get("superseded_by"), repo)], *superseded[card.key])
                          if peer.ref != card.ref), None)
        relates_to, findings = None, []
        if card.error:
            disposition, findings = "needs_scope", [card.error]
        elif (_fold(meta.get("status")) == "superseded" or successor
              or (_fold(meta.get("status")) in {"done", "completed"} and meta.get("acceptance_evidence"))):
            disposition, relates_to = "superseded", successor.ref if successor else None
        elif duplicate:
            disposition, relates_to = "duplicate", duplicate.ref if duplicate else None
        elif _owner_class(card):
            disposition = "owner_class"
        else:
            findings = _fields(card, parents)
            disposition = "needs_scope" if findings else "ready_as_is"
        item = {"card": card.ref, "card_text_sha256": card.digest, "disposition": disposition, "findings": findings}
        if relates_to:
            item["related_card"] = relates_to
        proposals.append(item)
    return {"repo": repo, "counts": dict(Counter(row["disposition"] for row in proposals)), "warnings": list(warnings),
            "proposals": proposals}


def write_triage(root, report):
    """Atomically replace only the advisor report; refuse links in its directory chain."""
    repo = report["repo"]
    if repo not in portfolio.LAYOUT:
        raise ValueError("unknown triage repository")
    fd = cards._open_dir_nofollow(root.resolve(strict=True))
    tmp = f".inbox-{uuid4().hex}.tmp"
    created = False
    try:
        for part in (*OUTPUT.parts, repo):
            try:
                os.mkdir(part, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        created = True
        with os.fdopen(out, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=True)
            stream.write("\n")
        os.replace(tmp, "inbox.json", src_dir_fd=fd, dst_dir_fd=fd)
        created = False
    finally:
        if created:
            os.unlink(tmp, dir_fd=fd)
        os.close(fd)


def _linked_pr(meta, slug):
    link = meta.get("linked_pr") or meta.get("pull_request_url")
    if type(link) is int and link > 0:
        return link
    match = PR_URL.fullmatch(link) if isinstance(link, str) else None
    return int(match[2]) if match and match[1].casefold() == slug.casefold() else None


def _branch_suffix(ref):
    return sha256(ref.encode()).hexdigest()[:10]


def _self_generated_prs(inventory, repo, slug, prs):
    promoted = [c for c in inventory if c.repo == repo and generated(c.meta)]
    links = {_linked_pr(c.meta, slug) for c in promoted}
    suffixes = {_branch_suffix(f"{repo}:{bucket}/{c.name}") for c in promoted
                for bucket in portfolio.LAYOUT[repo][1]}
    return {pr["number"] for pr in prs if pr["state"] == "open" and (
        pr["number"] in links or "self-generated" in pr["labels"]
        or (pr["head_repo"] == slug.casefold() and (match := LAZY_BRANCH.fullmatch(pr["branch"]))
            and match[1] in suffixes)
    )}


def pr_inventory(registry, repo):
    """Read the complete, paginated PR inventory via existing GitHub CLI access."""
    entry = next((r for r in registry.get("repos", []) if r["id"] == repo), {})
    remote = entry.get("remote", "")
    if repo not in portfolio.LAYOUT or not remote.startswith("https://github.com/"):
        return None
    slug = remote.removeprefix("https://github.com/").removesuffix(".git")
    if not _matches(SLUG, slug):
        return None
    try:
        result = subprocess.run(
            ["gh", "api", "--paginate", "--slurp", f"repos/{slug}/pulls?state=all&per_page=100"],
            capture_output=True, text=True, timeout=30, check=True,
        )
        pages = json.loads(result.stdout)
        if not isinstance(pages, list) or not pages or any(not isinstance(page, list) for page in pages):
            return None
        prs = []
        for page in pages:
            for row in page:
                number, state, head, labels = (row[k] for k in ("number", "state", "head", "labels"))
                if type(number) is not int or number <= 0 or state not in {"open", "closed"}:
                    return None
                prs.append({
                    "number": number, "state": state, "merged_at": row["merged_at"], "merge_sha": row["merge_commit_sha"],
                    "head_sha": head["sha"], "branch": head["ref"], "head_repo": ((head["repo"] or {}).get("full_name") or "").casefold(),
                    "labels": [label["name"] for label in labels],
                })
        if len({pr["number"] for pr in prs}) != len(prs):
            return None
        return slug, prs
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError, AttributeError):
        return None


def admission(repo, inventory, warnings, pull_requests):
    if repo not in portfolio.LAYOUT:
        return "development_repo_not_internal"
    if any(warning == "queue_unreadable" or warning.endswith(":bucket_unreadable")
           for warning in warnings.get(repo, ())):
        return "development_card_inventory_incomplete"
    record = pull_requests(repo)
    if record is None:
        return "development_pr_inventory_unavailable"
    slug, prs = record
    if len(_self_generated_prs(inventory, repo, slug, prs)) >= PR_LIMIT:
        return "development_pr_cap"
    return None


def _proposal(card, kind, **citation):
    # Identity stays stable when the same parent moves to another bucket.
    identity = sha256(f"{card.repo}/{card.key}/{kind}".encode()).hexdigest()[:16]
    proposal = {"id": f"dev-{identity}", "repo": card.repo, "parent": card.ref,
                "kind": kind, "priority": card.priority, "citation": citation}
    if kind in {"failure_diagnosis", "retrospective", "owner_preparation"}:
        proposal["execution_mode"] = "read-only"
    return proposal


def _unblocking(card, skips, findings, failure, by_key):
    meta = card.meta
    skip = skips.get(card.ref)
    blockers = [key for value in _list(meta.get("blocked_by"))
                if _matches(CODE, key := _local_key(value, card.repo))]
    for blocker in blockers:
        peer = by_key.get((card.repo, blocker))
        if peer and (_protected(peer) or peer.terminal):
            continue
        if blocker in {"zotero_snapshot", "zotero-snapshot", SIBLINGS["zotero_snapshot"]}:
            yield _proposal(card, "zotero_snapshot", blocker=blocker)
        elif blocker in {"reviewer-attestation", "attestation_backfill", "reviewer_model_not_attested"}:
            yield _proposal(card, "attestation_backfill", blocker=blocker)
        elif blocker in {"card-hygiene", "card_repair", SIBLINGS["card_repair"]}:
            yield _proposal(card, "card_repair", blocker=blocker)
        elif blocker in HOST_CODES or blocker in {"host-repin", "host_repin"}:
            yield _proposal(card, "host_repin", blocker=blocker)
        elif not peer or peer.bucket in {"blocked", "inbox"} or peer.ref in skips:
            yield _proposal(card, "failure_diagnosis", blocker=blocker)
    if meta.get("requires_zotero") is True or skip == "requires_zotero_unavailable":
        yield _proposal(card, "zotero_snapshot", blocker="requires_zotero_unavailable")
    if skip == "reviewer_model_not_attested":
        yield _proposal(card, "attestation_backfill", blocker=skip)
    if skip in REPAIR_CODES or findings:
        yield _proposal(card, "card_repair", blocker=skip if skip in REPAIR_CODES else findings[0])
    if skip in HOST_CODES:
        yield _proposal(card, "host_repin", blocker=skip)
    if skip in FAILURE_CODES or (isinstance(skip, str) and skip.startswith("assessment_")):
        yield _proposal(card, "failure_diagnosis", blocker=skip)
    elif failure:
        yield _proposal(card, "failure_diagnosis", blocker="recorded_task_failure")


def _verified_debt(card, debts, pr_record):
    if pr_record is None:
        return
    slug, prs = pr_record
    linked = _linked_pr(card.meta, slug)
    if linked is None and (card.meta.get("linked_pr") or card.meta.get("pull_request_url")):
        return
    for debt in debts:
        commit = debt.get("commit_sha")
        if debt.get("gate") not in {"verification", "independent_review"} or not _matches(GIT_SHA, commit):
            continue
        matches = [p for p in prs if (linked is None or p["number"] == linked) and p["state"] == "closed"
                   and p["merged_at"] and commit in (p["head_sha"], p["merge_sha"])]
        if len(matches) == 1:
            yield _proposal(card, "verification_debt", metric="merged_verification_debt",
                            pr=matches[0]["number"], commit_sha=commit)


def _evidence_exists(card, source):
    if not isinstance(source, str) or not source:
        return False
    path = Path(source)
    if path.is_absolute() or ".." in path.parts or not all(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) for part in path.parts):
        return False
    try:
        parent = cards.queue_path(card.root, path.parent)
        return stat.S_ISREG((parent / path.name).lstat().st_mode)
    except (OSError, ValueError):
        return False


def _reservoir(card, debts, pull_requests, ledger):
    if debts:
        yield from _verified_debt(card, debts, pull_requests(card.repo))
    if card.terminal:
        return
    if _protected(card):
        if _human(card) or card.meta.get("owner_gate_class") == "physical_labour":
            yield _proposal(card, "owner_preparation", blocker="owner_labour")
        return
    for signal in _list(card.meta.get("development_signals")):
        if not isinstance(signal, dict):
            continue
        kind, value, source = signal.get("kind"), signal.get("count"), signal.get("evidence")
        if not isinstance(kind, str) or kind not in METRICS or type(value) is not int or value <= 0:
            continue
        # Structured, same-repo owner evidence. No free-form action or source URL is carried.
        if _evidence_exists(card, source):
            yield _proposal(card, kind, metric=METRICS[kind], count=value, evidence=source)
    if ledger.get("outcome") in {"failed", "no_delivery"} and _matches(EXECUTION_ID, ledger.get("execution_id")):
        yield _proposal(card, "retrospective", metric="observed_no_delivery", count=1, execution=ledger["execution_id"])


def admit_candidates(candidates, inventory, warnings, pull_requests):
    """Apply citation, existing-card de-duplication and per-repository WIP gates."""
    existing_ids = {c.meta.get("development_proposal_id") for c in inventory
                    if _matches(PROPOSAL_ID, c.meta.get("development_proposal_id"))}
    existing_ids.update(c.key for c in inventory if _matches(PROPOSAL_ID, c.key))
    existing_children = {(c.repo, _task_key(c.meta.get("parent_task")), c.meta.get("development_kind"))
                         for c in inventory if _matches(CODE, c.meta.get("development_kind"))}
    eligible, refused = [], {}
    seen = set()
    holds = {repo: admission(repo, inventory, warnings, pull_requests) for repo in {c["repo"] for c in candidates}}
    for candidate in sorted(candidates, key=lambda c: (TIERS[c["kind"]], _priority(c["priority"]))):
        identity, repo = candidate["id"], candidate["repo"]
        if identity in seen:
            continue
        citation = candidate.get("citation") or {}
        parent = _task_key(candidate["parent"])
        reason = holds[repo]
        if not (_matches(CODE, citation.get("blocker")) or _matches(CODE, citation.get("metric"))):
            reason = "development_citation_missing"
        elif identity in existing_ids or (repo, parent, candidate["kind"]) in existing_children:
            reason = "development_duplicate"
        if reason:
            refused[identity] = reason
        else:
            eligible.append(candidate)
            seen.add(identity)
            refused.pop(identity, None)
    return eligible, refused


def plan(inventory, warnings, skips, checkpoint, pull_requests):
    """Build proposals in tier then parent priority order from the gated snapshot."""
    candidates = []
    gated = defaultdict(list)
    by_key = {(c.repo, c.key): c for c in inventory if not c.error}
    owed = defaultdict(list)
    for debt in checkpoint.get("owed_reviews") or []:
        if isinstance(debt, dict) and isinstance(debt.get("task_ref"), str):
            repo, _, ref = debt["task_ref"].partition(":")
            owed[repo, _task_key(ref)].append(debt)
    referenced = {repo: cards.referenced_parents(c.meta for c in inventory if c.repo == repo)
                  for repo in portfolio.LAYOUT}
    for card in inventory:
        if card.error or card.bucket == "inbox" or generated(card.meta):
            continue
        ledger = (checkpoint.get("ledger") or {}).get(card.ref) or {}
        if not card.terminal and not _protected(card):
            if card.ref in skips or card.bucket == "blocked":
                gated[card.repo].append(card)
            findings = [row["code"] for row in cards.hygiene_findings(
                card.meta, name=card.name, bucket=card.bucket, parents=referenced[card.repo])]
            candidates.extend(_unblocking(card, skips, findings, ledger.get("outcome") == "failed", by_key))
        if not card.terminal or card.bucket == "done":
            debts = owed[card.repo, card.key]
            if card.key != _task_key(card.name):
                debts = debts + owed[card.repo, _task_key(card.name)]
            candidates.extend(_reservoir(card, debts, pull_requests, ledger))
    explicit_retrospectives = {c["repo"] for c in candidates if c["kind"] == "retrospective"}
    for repo, parents in gated.items():
        if repo not in explicit_retrospectives:
            parent = min(parents, key=lambda card: _priority(card.priority))
            candidates.append(_proposal(parent, "retrospective", metric="gated_task_count", count=len(parents)))
    eligible, refused = admit_candidates(candidates, inventory, warnings, pull_requests)
    for candidate in eligible:
        sibling = SIBLINGS.get(candidate["kind"])
        if sibling:
            card = by_key.get(("odysseus", sibling))
            candidate["dependency"] = card.ref if card else f"odysseus:ready/{sibling}.agent-task.md"
        if candidate["kind"] == "challenger_prompt":
            candidate["dependency"] = "prompt-library"
    return eligible, refused


def remember(checkpoint, candidates, now):
    history = dict(checkpoint.get("development_history") or {})
    for candidate in candidates:
        history.setdefault(candidate["id"], {"kind": candidate["kind"], "parent": candidate["parent"],
                                             "proposed_at": now.isoformat()})
    return history


def weekly_items(checkpoints, since):
    threshold = since.isoformat()
    return sorted({identity for cp in checkpoints for identity, row in (cp or {}).get("development_history", {}).items()
                   if _matches(PROPOSAL_ID, identity) and isinstance(row, dict)
                   and isinstance(row.get("proposed_at"), str) and row["proposed_at"] >= threshold})


def weekly_line(items, remaining_chars):
    if not items:
        return ""
    prefix = "Self-generated proposals in the last 7 days: "
    if len(prefix) + len(str(len(items))) + len(" (see run status)") > remaining_chars:
        return ""
    selected, used, suffix = [], len(prefix), ""
    for index, item in enumerate(items):
        remaining = len(items) - index - 1
        overflow = f" (+{remaining} more in run status)" if remaining else ""
        used += len(item) + (2 if selected else 0)
        if used + len(overflow) > remaining_chars:
            break
        selected.append(item)
        suffix = overflow
    return prefix + (", ".join(selected) + suffix if selected else f"{len(items)} (see run status)")
