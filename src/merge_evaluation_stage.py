"""Read and record C1 decisions on the existing lazyUsage run checkpoint.

The only GitHub subprocess is a bounded GET. A MERGE decision records the
head-pinned request and citation text for the laptop publisher. C1 has no
path to send that request or its comment.
"""
from __future__ import annotations

import json
import os
import subprocess
from collections import Counter
from datetime import datetime, timezone
from time import monotonic

from scripts.card_hygiene_sweep import _pr as parse_pr_url
from src import merge_evaluator as evaluator

READ_BUDGET_SECONDS = 45
READ_TIMEOUT_SECONDS = 8
# A paginated read is ONE `gh api --paginate` subprocess for all its pages, so this
# per-call ceiling covers a whole inventory, not a page. Measured on the lab
# (2026-12-15): obsidian-PhD #607's 1,993 files (20 pages) take 13-17 s, and GitHub
# caps /files at 3,000 files (30 pages). READ_BUDGET_SECONDS still bounds every read.
PAGED_READ_TIMEOUT_SECONDS = 30
HISTORY_LIMIT = 10


class ObservationError(Exception):
    pass


def _get(path, deadline, *, pages=False):
    remaining = min(PAGED_READ_TIMEOUT_SECONDS if pages else READ_TIMEOUT_SECONDS, deadline - monotonic())
    if remaining <= 0:
        raise ObservationError("github_read_budget_exhausted")
    command = ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    if pages:
        command.extend(["--paginate", "--slurp"])
    try:
        result = subprocess.run([*command, path], capture_output=True, text=True, check=True,
                                env={**os.environ, "GH_PROMPT_DISABLED": "1"}, timeout=remaining)
        response = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ObservationError("github_read_unavailable") from exc
    if pages:
        if not isinstance(response, list) or any(not isinstance(page, list) for page in response):
            raise ObservationError("github_response_invalid")
        return [item for page in response for item in page]
    if not isinstance(response, dict):
        raise ObservationError("github_response_invalid")
    return response


def _snapshot(pull):
    labels, head, base = pull.get("labels"), pull.get("head"), pull.get("base")
    head = head if isinstance(head, dict) else {}
    base = base if isinstance(base, dict) else {}
    repository = base.get("repo")
    return {"number": pull.get("number"), "state": pull.get("state"), "draft": pull.get("draft"),
            "repo": repository.get("full_name") if isinstance(repository, dict) else None,
            "base_branch": base.get("ref"), "base_sha": base.get("sha"), "head_sha": head.get("sha"),
            "labels": [item.get("name") if isinstance(item, dict) else None for item in labels]
            if isinstance(labels, list) else None}


def _observe_files(pr, endpoint, deadline, source):
    """Confirm both ends and the owner labels again after reading the complete diff."""
    files = source(f"{endpoint}/files?per_page=100", deadline, pages=True)
    latest = source(endpoint, deadline)
    if _snapshot(latest) != pr:
        raise ObservationError("pr_changed_during_observation")
    return {**pr, "files": files, "changed_files": latest.get("changed_files")}


def citation_comment(outcome):
    return (f"Suite run id: {outcome['suite_run_id']}\n"
            f"Review verdict id: {outcome['review_verdict_id']}\n"
            f"Judge id: {outcome['judge_id'] or 'not applicable for APPROVE'}")


def _publisher_plan(pr, outcome):
    return {
        "operation": "merge_pull_request",
        "repository": pr["repo"],
        "pull_request": pr["number"],
        "expected_head_sha": pr["head_sha"],
        "expected_base_sha": pr["base_sha"],
        "comment": citation_comment(outcome),
    }


def _event(repo_id, pr, outcome, *, task_ref=None):
    event = {"repo_id": repo_id, "pull_request": pr.get("number"), "head_sha": pr.get("head_sha"),
             "task_ref": task_ref, **outcome}
    if outcome["action"] == "MERGE":
        event["publisher_plan"] = _publisher_plan(pr, outcome)
    return event


def park_superseded(event, pr):
    event.pop("publisher_plan", None)
    event.update(evaluator.decision("PARK", "superseded_closure_requires_authority"),
                 sweep_classification="superseded",
                 landed_content={"head_sha": pr["head_sha"], "base_sha": pr["base_sha"]})


def _matches_pull(card, pr, repository, unique_head):
    claims = [card[key] for key in ("linked_pr", "pull_request_url") if card.get(key)]
    if claims:
        expected = (repository.casefold(), str(pr["number"]))
        return all((repository.casefold(), str(claim)) == expected if type(claim) is int
                   else parse_pr_url(claim) == expected for claim in claims)
    return unique_head and bool(card.get("delivery_sha")) and card["delivery_sha"] == pr["head_sha"]


def evaluate_batch(repo_scope, cards, policy, *, family, source=None, inventory=None, visibility_ledger=None,
                   convert_fix=None):
    """Evaluate every observed open PR and account for every unmatched delivery.

    `cards` comes from owner checkouts and durable write finalization. It is
    keyed by logical repository and task reference. Missing or ambiguous
    associations never turn a PR's own claims into independent evidence.
    """
    if source is None:
        source = _get
    deadline = monotonic() + READ_BUDGET_SECONDS
    now = datetime.now(timezone.utc)
    events, fixes = [], []
    for repo_id in repo_scope:
        row = (policy.get("repositories") or {}).get(repo_id) or {}
        repo_cards = cards.get(repo_id, {})
        matched = set()
        if not row or row.get("policy") not in evaluator.POLICIES or row.get("policy") == "forbidden":
            events.append(_event(repo_id, {}, evaluator.evaluate(repo_id, {}, {}, policy, now=now, family=family)))
            pulls = []
        else:
            try:
                if inventory is None:
                    pulls = source(f"repos/{row['github']}/pulls?state=open&per_page=100", deadline, pages=True)
                else:
                    pulls = inventory[repo_id]
                    if isinstance(pulls, ObservationError):
                        raise pulls
            except ObservationError as exc:
                events.append(_event(repo_id, {}, evaluator.decision("PARK", str(exc))))
                pulls = []
        snapshots = [_snapshot(pull) for pull in pulls if isinstance(pull, dict)]
        if len(snapshots) != len(pulls):
            events.append(_event(repo_id, {}, evaluator.decision("PARK", "github_response_invalid")))
        counts = Counter(pr["number"] for pr in snapshots if type(pr["number"]) is int)
        heads = Counter(pr["head_sha"] for pr in snapshots if isinstance(pr["head_sha"], str))
        duplicate_numbers = set()
        for pr in snapshots:
            if type(pr["number"]) is int and counts[pr["number"]] > 1:
                if pr["number"] not in duplicate_numbers:
                    events.append(_event(repo_id, pr, evaluator.decision("PARK", "duplicate_pr_observation")))
                    duplicate_numbers.add(pr["number"])
                continue
            unique_head = isinstance(pr["head_sha"], str) and heads[pr["head_sha"]] == 1
            associations = [(ref, card) for ref, card in repo_cards.items()
                            if _matches_pull(card, pr, row["github"], unique_head)]
            matched.update(ref for ref, _ in associations)
            ref, card = associations[0] if len(associations) == 1 else (None, {})
            outcome = evaluator.evaluate(repo_id, pr, card, policy, now=now, family=family,
                                         residual_hook=convert_fix is not None)
            if len(associations) > 1 and outcome["action"] != "OWNER_TAP":
                outcome = evaluator.decision("PARK", "ambiguous_owner_card_association")
            elif (type(pr["number"]) is int and pr["number"] > 0 and
                  (outcome["reason"] == "diff_scope_unverified" or
                   convert_fix is not None and outcome["action"] == "FIX" or
                   row.get("owner_paths") and outcome["action"] == "PARK" and
                   outcome["reason"] != "protected_gate_hit")):
                try:
                    pr = _observe_files(pr, f"repos/{row['github']}/pulls/{pr['number']}", deadline, source)
                    outcome = evaluator.evaluate(repo_id, pr, card, policy, now=now, family=family,
                                                 residual_hook=convert_fix is not None)
                except ObservationError as exc:
                    citations = {key: outcome[key] for key in ("suite_run_id", "review_verdict_id") if key in outcome}
                    outcome = evaluator.decision("PARK", str(exc), **citations)
            previous = ((visibility_ledger or {}).get(repo_id, {}).get("pulls") or {}).get(str(pr["number"]), {})
            superseded = (outcome["action"] in {"MERGE", "FIX"} and previous.get("classification") == "superseded"
                          and previous.get("head_sha") == pr["head_sha"] and previous.get("base_sha") == pr["base_sha"])
            if outcome["action"] == "FIX" and convert_fix is not None and not superseded:
                current = evaluator.current_review(card, pr["head_sha"], now)
                merge_eligibility = evaluator.evaluate(repo_id, pr, card, policy, now=now, family=family, residual_hook=True,
                                                       redundant_review_id=outcome["review_verdict_id"])
                fixes.append((len(events), repo_id, pr, ref, card, current, outcome, merge_eligibility))
            event = _event(repo_id, pr, outcome, task_ref=ref)
            if superseded:
                park_superseded(event, pr)
            events.append(event)
        for ref, card in repo_cards.items():
            if ref not in matched and card.get("delivery_sha") and card.get("current_delivery"):
                outcome = evaluator.evaluate(repo_id, {}, card, policy, now=now, family=family)
                if outcome["reason"] == "pr_state_or_target_unverified":
                    outcome = evaluator.decision("PARK", "delivery_open_pr_unverified")
                events.append(_event(repo_id, {"head_sha": card["delivery_sha"]},
                                     outcome, task_ref=ref))
    for index, repo_id, pr, ref, card, review, outcome, merge_eligibility in fixes:
        converted = convert_fix(repo_id, pr, ref, card, review, outcome, merge_eligibility)
        events[index] = _event(repo_id, pr, converted, task_ref=ref)
    return {"mode": "dry-run", "at": now.isoformat(), "events": events}


def append_batch(checkpoint, stage_id, batch):
    """Append an idempotent audit event and all its PARK debt in the same checkpoint write."""
    ledger = dict(checkpoint.get("merge_ledger") or {})
    if stage_id in ledger:
        return checkpoint
    ledger[stage_id] = batch
    # Only proposed evaluations roll off. Live receipts and unexpected
    # entries stay available for the audit to verify or report.
    dry_runs = [key for key, value in ledger.items() if is_dry_run_batch(value)]
    discard = set(sorted(dry_runs, key=lambda key: ledger[key]["at"])[:-HISTORY_LIMIT])
    return {**checkpoint, "merge_ledger": {key: value for key, value in ledger.items() if key not in discard}}


def is_dry_run_batch(batch):
    return (isinstance(batch, dict) and batch.get("mode") == "dry-run"
            and isinstance(batch.get("at"), str) and isinstance(batch.get("events"), list)
            and all(isinstance(event, dict) and "merge_sha" not in event and "comment_id" not in event
                    for event in batch["events"]))
