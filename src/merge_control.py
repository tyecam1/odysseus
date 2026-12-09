"""Prospective owner authority for the existing C1 merge evaluation."""
from __future__ import annotations

import hashlib
import json

from src import merge_evaluator, owner_ledger

VETO_LABEL = "S0"  # Phone inbox item labels start at one.
VETO_ID = "suspend-autonomous-merges"
VETO_REF = f"policy:{VETO_ID}"
VETO_SCOPE = hashlib.sha256(VETO_REF.encode()).hexdigest()
GRANT_ID = "autonomous-merge-grant"


def suspend(db, owner, reply_digest):
    return owner_ledger.record(
        db, owner=owner, kind="decline", task_ref=VETO_REF, task_id=VETO_ID,
        scope_sha256=VETO_SCOPE, actor="owner", via="phone-reply",
        rationale="owner suspended future autonomous merges", reply_digest=reply_digest,
    )


def suspended(db, owner):
    return any(row.get("task_ref") == VETO_REF and row.get("scope_sha256") == VETO_SCOPE
               and row.get("actor") == "owner" and row.get("kind") == "decline"
               for row in owner_ledger.active(db, owner, task_id=VETO_ID))


def grant_scope(policy, repo_id):
    """Bind a standing grant to the repository target and the policy it permits."""
    bound = {**policy, "repositories": {repo_id: policy["repositories"][repo_id]}}
    return hashlib.sha256(json.dumps(bound, sort_keys=True).encode()).hexdigest()


def granted_repos(db, owner, policy):
    rows = policy["repositories"]
    granted = set()
    for decision in owner_ledger.active(db, owner, task_id=GRANT_ID):
        repo_id = decision.get("repo")
        row = rows.get(repo_id, {})
        if (row.get("policy") == "autonomous" and decision.get("kind") == "approval"
                and decision.get("actor") == "owner" and decision.get("task_ref") == f"{repo_id}:policy/{GRANT_ID}"
                and decision.get("scope_sha256") == grant_scope(policy, repo_id)):
            granted.add(repo_id)
    return granted


def effective_policy(policy, grants):
    return {**policy, "repositories": {
        repo_id: {**row, "policy": "owner-tap"}
        if row.get("policy") == "autonomous" and repo_id not in grants else row
        for repo_id, row in policy["repositories"].items()
    }}


def fence_batch(batch, *, grants, veto, audit):
    """Apply the last owner and audit check before retaining a publisher plan."""
    events = []
    for event in batch["events"]:
        if event["action"] != "MERGE":
            events.append(event)
            continue
        if event["repo_id"] not in grants:
            decision = merge_evaluator.decision("OWNER_TAP", "standing_grant_inactive")
        elif veto:
            decision = merge_evaluator.decision("PARK", "owner_merge_veto")
        elif not audit["ok"]:
            decision = merge_evaluator.decision("PARK", "merge_audit_failed")
        else:
            events.append(event)
            continue
        blocked = {key: value for key, value in event.items() if key != "publisher_plan"}
        events.append({**blocked, **decision})
    return {**batch, "events": events, "merge_control": {
        "suspended": veto, "audit_ok": audit["ok"], "verified_merges": audit["verified"],
        "audit_errors": audit["errors"],
    }}
