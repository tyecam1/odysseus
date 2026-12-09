"""Read-only verification of publisher receipts in the existing C1 ledger."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from time import monotonic

from src import merge_evaluation_stage as stage, merge_evaluator as evaluator


def _receipt_error(event, source, deadline):
    if not isinstance(event, dict) or event.get("action") != "MERGE":
        return "invalid_merge_event"
    repo = event.get("repository")
    if (not isinstance(repo, str)
            or stage.parse_pr_url(f"https://github.com/{repo}/pull/1") != (repo.casefold(), "1")
            or type(event.get("pull_request")) is not int or event["pull_request"] < 1
            or type(event.get("comment_id")) is not int or event["comment_id"] < 1
            or not evaluator._sha(event.get("head_sha")) or not evaluator._sha(event.get("merge_sha"))
            or not evaluator._text(event.get("base_branch")) or not evaluator._text(event.get("publisher"))):
        return "merge_receipt_incomplete"
    evidence = event.get("evidence")
    if not isinstance(evidence, dict):
        return "verdict_chain_missing_or_unbound"
    for record, key in (("suite", "suite_run_id"), ("review", "review_verdict_id"), ("judge", "judge_id")):
        attestation = evidence.get(record)
        if (not evaluator._record_id(event.get(key)) or not isinstance(attestation, dict)
                or attestation.get(key) != event[key] or attestation.get("commit_sha") != event["head_sha"]
                or not evaluator._text(attestation.get("ref"))):
            return "verdict_chain_missing_or_unbound"
    if (evidence["suite"].get("result") != "pass"
            or evidence["review"].get("verdict") not in ("APPROVE", "CHANGES_REQUIRED")
            or evidence["judge"].get("verdict") != "APPROVE"
            or evidence["judge"].get("review_verdict_id") != event["review_verdict_id"]):
        return "verdict_chain_does_not_authorize_merge"
    endpoint = f"repos/{repo}"
    number = event["pull_request"]
    try:
        pull = source(f"{endpoint}/pulls/{number}", deadline)
        comment = source(f"{endpoint}/issues/comments/{event['comment_id']}", deadline)
    except stage.ObservationError:
        return "github_merge_evidence_unavailable"
    if not isinstance(pull, dict) or not isinstance(comment, dict):
        return "github_merge_evidence_unavailable"
    snapshot = stage._snapshot(pull)
    merger = pull.get("merged_by")
    if (pull.get("merged") is not True or pull.get("merge_commit_sha") != event["merge_sha"]
            or snapshot["number"] != number or snapshot["repo"] != repo
            or snapshot["head_sha"] != event["head_sha"] or snapshot["base_branch"] != event["base_branch"]
            or not isinstance(merger, dict) or merger.get("login") != event["publisher"]):
        return "github_merge_mismatch"
    author = comment.get("user")
    if (comment.get("id") != event["comment_id"] or not isinstance(author, dict)
            or author.get("login") != event["publisher"]
            or comment.get("issue_url") != f"https://api.github.com/{endpoint}/issues/{number}"
            or comment.get("body") != stage.citation_comment(event)):
        return "github_citation_comment_mismatch"
    return None


def verify(ledgers, *, source=stage._get, budget_seconds=stage.READ_BUDGET_SECONDS):
    """Verify every live receipt, including those outside the dry-run window."""
    deadline = monotonic() + budget_seconds if budget_seconds is not None else None
    verified, seen, errors = 0, set(), {}

    def fail(reason):
        errors[reason] = errors.get(reason, 0) + 1

    for ledger in ledgers:
        if not isinstance(ledger, dict):
            fail("invalid_merge_ledger")
            continue
        for batch in ledger.values():
            if not isinstance(batch, dict) or not isinstance(batch.get("events"), list):
                fail("invalid_merge_batch")
                continue
            events = batch["events"]
            if batch.get("mode") == "dry-run":
                if not stage.is_dry_run_batch(batch):
                    fail("invalid_dry_run_event")
                continue
            if batch.get("mode") != "live" or not events:
                fail("invalid_merge_batch")
                continue
            for event in events:
                receipt_deadline = deadline if deadline is not None else monotonic() + stage.READ_BUDGET_SECONDS
                error = _receipt_error(event, source, receipt_deadline)
                if error:
                    fail(error)
                    continue
                key = (event["repository"].casefold(), event["pull_request"])
                if key in seen:
                    fail("duplicate_merge_receipt")
                    continue
                seen.add(key)
                verified += 1
    return {"ok": not errors, "verified": verified, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="lab SQLite database or read-only snapshot")
    parser.add_argument("--owner", required=True, help="owner principal whose merge ledger to check")
    parser.add_argument("--require-merges", action="store_true", help="fail when there is no verified live merge")
    args = parser.parse_args()
    try:
        uri = args.database.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            rows = db.execute("""SELECT json_extract(checkpoint, '$.merge_ledger') FROM lazy_usage_runs
                                 WHERE created_by = ? AND json_type(checkpoint, '$.merge_ledger') IS NOT NULL""", (args.owner,))
            result = verify((json.loads(value) if value is not None else None for (value,) in rows),
                            budget_seconds=None)
    except (sqlite3.Error, ValueError):
        result = {"ok": False, "verified": 0, "errors": {"audit_ledger_unavailable": 1}}
    if args.require_merges and not result["verified"]:
        result["errors"]["no_live_merges_verified"] = 1
        result["ok"] = False
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
