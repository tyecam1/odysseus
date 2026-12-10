"""Read-only open-PR reconciliation for the lazyUsage sweep."""
from __future__ import annotations

import base64
import binascii
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic

from scripts import agentic_portfolio as portfolio
from scripts.agentic_context import MAX_CARD_BYTES
from src import merge_evaluation_stage as stage, merge_evaluator as evaluator
from src.task_verification import RECORD_ID

PHD_REPO = "obsidian-phd"
INTERVAL = timedelta(hours=6)
SWEEP_PREFIX = "sweep:"
PERIODIC_SWEEP_PREFIX = SWEEP_PREFIX + "periodic-"


def _open_pulls(row, deadline, source):
    pulls = source(f"repos/{row['github']}/pulls?state=open&per_page=100", deadline, pages=True)
    seen = {}
    for pull in pulls:
        if not isinstance(pull, dict):
            raise stage.ObservationError("github_response_invalid")
        pr = stage._snapshot(pull)
        number = pr["number"]
        if (type(number) is not int or number < 1 or pr["state"] != "open" or pr["repo"] != row["github"]
                or not evaluator._sha(pr["head_sha"]) or not evaluator._sha(pr["base_sha"])):
            raise stage.ObservationError("github_response_invalid")
        if number in seen and stage._snapshot(seen[number]) != pr:
            raise stage.ObservationError("conflicting_pr_observations")
        seen[number] = pull
    return list(seen.values())


def _complete_diff(pr, deadline, source):
    endpoint = f"repos/{pr['repo']}/pulls/{pr['number']}"
    observed = stage._observe_files(pr, endpoint, deadline, source)
    files = observed["files"]
    if (type(observed["changed_files"]) is not int or len(files) != observed["changed_files"]
            or evaluator._paths(files) is None or len({file["filename"] for file in files}) != len(files)):
        raise stage.ObservationError("pr_file_inventory_incomplete")
    return files


def _card_id(repo, sha, deadline, source):
    blob = source(f"repos/{repo}/git/blobs/{sha}", deadline)
    size = blob.get("size")
    content = blob.get("content")
    if (blob.get("sha") != sha or blob.get("encoding") != "base64" or type(size) is not int
            or not 0 <= size <= MAX_CARD_BYTES or not isinstance(content, str)
            or len(content) > 2 * MAX_CARD_BYTES):
        raise stage.ObservationError("card_blob_unverified")
    try:
        raw = base64.b64decode("".join(content.split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise stage.ObservationError("card_blob_unverified") from exc
    git_object = f"blob {len(raw)}\0".encode() + raw
    if len(raw) != size or hashlib.sha1(git_object, usedforsecurity=False).hexdigest() != sha:
        raise stage.ObservationError("card_blob_unverified")
    try:
        meta, _ = portfolio.split_card(raw.decode("utf-8-sig"))
    except ValueError:
        return None
    task_id = meta.get("task_id")
    if meta.get("status") == "ready" and isinstance(task_id, str) and RECORD_ID.fullmatch(task_id):
        return task_id
    return None


def _embedded_cards(pr, deadline, source):
    prefix = portfolio.LAYOUT[PHD_REPO][0] + "/ready/"
    cards = set()
    cache = {}
    for file in _complete_diff(pr, deadline, source):
        path = file["filename"]
        if not path.startswith(prefix) or file["status"] == "removed":
            continue
        name = path.removeprefix(prefix)
        try:
            portfolio.parse_ref(f"{PHD_REPO}:ready/{name}")
        except ValueError:
            continue
        sha = file.get("sha")
        if not evaluator._sha(sha):
            raise stage.ObservationError("card_blob_unverified")
        tree = _tree(pr["repo"], pr["head_sha"], deadline, source, cache)
        entry = tree.get(path)
        if entry is None or entry[2] != sha:
            raise stage.ObservationError("card_blob_unverified")
        if entry[0] != "blob" or entry[1] not in {"100644", "100755"}:
            continue
        if task_id := _card_id(pr["repo"], sha, deadline, source):
            cards.add(task_id)
    return sorted(cards)


def _inspect_embedded(pulls, entries, source):
    # Process the least recently attempted PRs first. A large queue or a
    # persistently unreadable PR must not prevent other cards from appearing.
    pending = [pr for pr in pulls if "embedded_card_ids" not in entries[str(pr["number"])]]
    pending.sort(key=lambda pr: (entries[str(pr["number"])].get("card_scan_at") or "", pr["number"]))
    deadline = monotonic() + stage.READ_BUDGET_SECONDS

    def scan(pr):
        try:
            return {"embedded_card_ids": _embedded_cards(pr, deadline, source), "card_scan_error": None}
        except stage.ObservationError as exc:
            return {"card_scan_error": str(exc)}

    if pending:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for pr, result in zip(pending, pool.map(scan, pending)):
                if result.get("card_scan_error") != "github_read_budget_exhausted":
                    result["card_scan_at"] = entries[str(pr["number"])]["last_seen_at"]
                entries[str(pr["number"])].update(result)


def _tree(repo, sha, deadline, source, cache):
    key = (repo, sha)
    if key in cache:
        return cache[key]
    commit = source(f"repos/{repo}/git/commits/{sha}", deadline)
    tree = commit.get("tree")
    tree_sha = tree.get("sha") if isinstance(tree, dict) else None
    if commit.get("sha") != sha or not evaluator._sha(tree_sha):
        raise stage.ObservationError("commit_tree_unverified")
    result = source(f"repos/{repo}/git/trees/{tree_sha}?recursive=1", deadline)
    if result.get("sha") != tree_sha or result.get("truncated") is not False or not isinstance(result.get("tree"), list):
        raise stage.ObservationError("commit_tree_unverified")
    entries = {}
    for entry in result["tree"]:
        if (not isinstance(entry, dict) or not evaluator._path(entry.get("path"))
                or not evaluator._sha(entry.get("sha")) or entry["path"] in entries
                or not isinstance(entry.get("type"), str) or not isinstance(entry.get("mode"), str)):
            raise stage.ObservationError("commit_tree_unverified")
        entries[entry["path"]] = (entry["type"], entry["mode"], entry["sha"])
    cache[key] = entries
    return entries


def _landed(pr, deadline, source, cache):
    files = _complete_diff(pr, deadline, source)
    if not files:
        return False
    head = _tree(pr["repo"], pr["head_sha"], deadline, source, cache)
    base = _tree(pr["repo"], pr["base_sha"], deadline, source, cache)
    for file in files:
        path = file["filename"]
        if file["status"] == "removed":
            if path in head:
                raise stage.ObservationError("head_diff_unverified")
            if path in base:
                return False
            continue
        entry = head.get(path)
        if entry is None or entry[0] != "blob" or entry[2] != file.get("sha"):
            raise stage.ObservationError("head_diff_unverified")
        if entry != base.get(path):
            return False
        if file["status"] == "renamed" and (file["previous_filename"] in head or file["previous_filename"] in base):
            return False
    latest = source(f"repos/{pr['repo']}/pulls/{pr['number']}", deadline)
    if stage._snapshot(latest) != pr:
        raise stage.ObservationError("pr_changed_during_observation")
    return True


def _classifications(batch, inventories, source):
    snapshots = {(repo, pr["number"]): pr for repo, pulls in inventories.items()
                 for pr in pulls}
    cache = {}
    deadline = monotonic() + stage.READ_BUDGET_SECONDS
    classifications = {}
    for event in batch["events"]:
        key = (event["repo_id"], event.get("pull_request"))
        pr = snapshots.get(key)
        if pr is None or pr["head_sha"] != event.get("head_sha"):
            continue
        action = event["action"]
        classification = event.get("sweep_classification") or {"FIX": "fix-now", "MERGE": "merge-ready"}.get(
            action, "owner-tap")
        if action in {"MERGE", "FIX"}:
            try:
                landed = _landed(pr, deadline, source, cache)
            except stage.ObservationError as exc:
                classification = "owner-tap"
                event.pop("publisher_plan", None)
                event.update(evaluator.decision("PARK", str(exc)))
                landed = False
            if landed:
                classification = "superseded"
                stage.park_superseded(event, pr)
        event["sweep_classification"] = classification
        classifications[key] = {"classification": classification, "reason": event["reason"]}
    return classifications


def observe(repo_scope, cards, policy, prior, *, family, source=None):
    """Share one open inventory with C1 and return the per-repo visibility ledger."""
    if source is None:
        source = stage._get
    deadline = monotonic() + stage.READ_BUDGET_SECONDS
    inventory, snapshots = {}, {}
    for repo in repo_scope:
        row = (policy.get("repositories") or {}).get(repo, {})
        try:
            if row.get("policy") not in {"autonomous", "owner-tap"}:
                raise stage.ObservationError("repository_policy_unavailable")
            inventory[repo] = _open_pulls(row, deadline, source)
            snapshots[repo] = [stage._snapshot(pull) for pull in inventory[repo]]
        except stage.ObservationError as exc:
            inventory[repo] = exc
    batch = stage.evaluate_batch(repo_scope, cards, policy, family=family, source=source, inventory=inventory,
                                 visibility_ledger=prior)
    classifications = _classifications(batch, snapshots, source)
    at = batch["at"]
    ledger = {}
    for repo in repo_scope:
        previous = prior.get(repo, {})
        if isinstance(inventory[repo], stage.ObservationError):
            ledger[repo] = {**previous, "last_attempt_at": at, "error": str(inventory[repo])}
            continue
        entries = {}
        for pr in snapshots[repo]:
            number = str(pr["number"])
            old = previous.get("pulls", {}).get(number, {})
            same_head = old.get("head_sha") == pr["head_sha"]
            entry = {
                "pull_request": pr["number"], "head_sha": pr["head_sha"], "base_sha": pr["base_sha"],
                "outcome": "delivered-unmerged", "first_seen_at": old["first_seen_at"] if same_head else at,
                "last_seen_at": at, **classifications[(repo, pr["number"])],
            }
            if repo == PHD_REPO:
                entry["card_scan_at"] = old.get("card_scan_at")
                if same_head and old.get("base_sha") == pr["base_sha"] and "embedded_card_ids" in old:
                    entry["embedded_card_ids"] = old["embedded_card_ids"]
            entries[number] = entry
        if repo == PHD_REPO:
            _inspect_embedded(snapshots[repo], entries, source)
        ledger[repo] = {"last_attempt_at": at, "observed_at": at, "error": None, "pulls": entries}
    return batch, ledger


def inventory_stale(observed, now):
    stamp = evaluator._stamp(observed.get("observed_at"))
    return observed.get("error") is not None or stamp is None or not timedelta(0) <= now - stamp < INTERVAL


def embedded_queue(ledger, known_task_ids, now):
    """Project owner-only items by task ID without creating dispatchable cards."""
    observed = ledger.get(PHD_REPO, {})
    stale = inventory_stale(observed, now)
    known = {task_id.casefold() for task_id in known_task_ids if isinstance(task_id, str)}
    records = []
    for pr in sorted(observed.get("pulls", {}).values(), key=lambda entry: entry["pull_request"]):
        for task_id in pr.get("embedded_card_ids", ()):
            if task_id.casefold() in known:
                continue
            known.add(task_id.casefold())
            records.append({"repo_id": PHD_REPO, "bucket": "ready", "status": "ready", "task_id": task_id,
                            "eligible": "owner-tap", "source": "pull_request", "pull_request": pr["pull_request"],
                            "head_sha": pr["head_sha"], "inventory_stale": stale})
    return records
