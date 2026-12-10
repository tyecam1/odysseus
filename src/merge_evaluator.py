"""The C1 verdict chain. Decisions are data and cannot write to GitHub."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

import yaml

from scripts.card_hygiene_sweep import RECORD_ID
from src.runtime_paths import get_app_root

POLICIES = {"autonomous", "owner-tap", "forbidden"}
GATE_CHECKS = {"credential", "financial", "destructive", "people-consent"}
OWNER_LABELS = {"owner-launch", "owner-tap", "owner-docs"}
DOC_EXTENSIONS = {".md", ".markdown", ".mdx", ".rst", ".adoc"}
FILE_STATUSES = {"added", "removed", "modified", "renamed", "copied", "changed", "unchanged"}


def load_policy() -> dict:
    with (Path(get_app_root()) / "config" / "merge_policy.yaml").open(encoding="utf-8") as source:
        return yaml.safe_load(source)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value) is not None


def _stamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value.astimezone(timezone.utc) if isinstance(value, datetime) and value.tzinfo else None


def _matches(path, patterns):
    return any(fnmatchcase(path, pattern) or (pattern.startswith("**/") and fnmatchcase(path, pattern[3:]))
               for pattern in patterns)


def _docs_path(path):
    return path.startswith("docs/") or PurePosixPath(path).suffix.lower() in DOC_EXTENSIONS


def _path(value):
    return (_text(value) and "\\" not in value and not value.startswith("/") and
            all(part not in {"", ".", ".."} for part in value.split("/")))


def _paths(files):
    """A rename's source path is part of the scope and must be present."""
    paths = []
    for file in files:
        if (not isinstance(file, dict) or not _path(file.get("filename")) or
                not isinstance(file.get("status"), str) or file["status"] not in FILE_STATUSES):
            return None
        paths.append(file["filename"])
        if file.get("status") in {"renamed", "copied"} or "previous_filename" in file:
            if not _path(file.get("previous_filename")):
                return None
            paths.append(file["previous_filename"])
    return paths


def _evidence(entries, head):
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict) and entry.get("commit_sha") == head]


def _latest(entries, now):
    """An undated, future, or conflicting latest record cannot win by list order."""
    dated = [(_stamp(entry.get("completed_at")), entry) for entry in entries]
    if not dated or any(stamp is None or stamp > now for stamp, _ in dated):
        return None, None
    latest = max(stamp for stamp, _ in dated)
    tied = [entry for stamp, entry in dated if stamp == latest]
    return (tied[0], latest) if all(entry == tied[0] for entry in tied) else (None, None)


def decision(action, reason, **citations):
    result = {"action": action, "reason": reason, **citations}
    if action == "PARK":
        result["debt"] = {"reason": reason}
    return result


def _record_id(value):
    return isinstance(value, str) and RECORD_ID.fullmatch(value) is not None


def current_review(card, head, now):
    return _latest(_evidence(card.get("review_evidence"), head), now)[0]


def sol_model(provider):
    return isinstance(provider, str) and re.fullmatch(r"gpt-[0-9]+(?:\.[0-9]+)?-sol(?:-[a-z0-9.-]+)?", provider.lower())


def evaluate(repo_id, pr, card, policy, *, now, family, residual_hook=False, redundant_review_id=None):
    """Evaluate one owner-card evidence chain against a current GitHub PR observation.

    The worker result, a historical approval and a green check on another
    revision cannot stand in for a head-bound owner-card record.
    """
    row = (policy.get("repositories") or {}).get(repo_id) or {}
    mode = row.get("policy")
    if mode not in POLICIES:
        return decision("PARK", "unlisted_repository")
    if mode == "forbidden":
        return decision("PARK", "repository_forbidden")
    card = card or {}
    scan = card.get("protected_gate_scan")
    checks = scan.get("checks") if isinstance(scan, dict) else None
    if (card.get("protected_gate") or card.get("approval_required") is True or card.get("blocked_by") or
            card.get("owner_gate_class") not in (None, "none") or
            isinstance(checks, dict) and any(checks.get(gate) is True for gate in GATE_CHECKS)):
        return decision("PARK", "protected_gate_hit")

    labels = pr.get("labels")
    if card.get("owner_launch") is True or (isinstance(labels, list) and OWNER_LABELS.intersection(
            re.sub(r"[\s_-]+", "-", label.strip().casefold()) for label in labels if isinstance(label, str))):
        return decision("OWNER_TAP", "owner_label_or_launch")
    if mode == "owner-tap":
        return decision("OWNER_TAP", "repository_owner_tap")

    files = pr.get("files")
    paths = _paths(files) if isinstance(files, list) else None
    owner_paths = [pattern.casefold() for pattern in row.get("owner_paths", ())]
    if paths and any(_matches(path.casefold(), owner_paths) for path in paths):
        return decision("OWNER_TAP", "repository_owner_paths")

    head, base = pr.get("head_sha"), pr.get("base_sha")
    if (pr.get("repo") != row.get("github") or pr.get("state") != "open" or pr.get("draft") is not False or
            type(pr.get("number")) is not int or pr["number"] < 1 or not _sha(head) or not _sha(base) or
            pr.get("base_branch") != row.get("base") or not isinstance(labels, list) or
            not all(_text(label) for label in labels)):
        return decision("PARK", "pr_state_or_target_unverified")
    if card.get("status") in ("blocked", "rejected", "superseded", "closed", "cancelled", "canceled"):
        return decision("PARK", "owner_card_holds_delivery")
    if card.get("delivery_sha") is not None and card["delivery_sha"] != head:
        return decision("PARK", "delivery_head_drift")
    if (not isinstance(scan, dict) or scan.get("commit_sha") != head or
            not _text(scan.get("ref")) or not _text(scan.get("verified_by")) or
            not isinstance(checks, dict) or set(checks) != GATE_CHECKS or
            any(checks[key] is not False for key in GATE_CHECKS)):
        return decision("PARK", "protected_gate_scan_missing_or_unbound")
    if card.get("owner_launch") is not False:
        return decision("PARK", "owner_launch_unverified")
    scope_verified = bool(paths and type(pr.get("changed_files")) is int and len(files) == pr["changed_files"] and
                          all(type(file.get(key)) is int and file[key] >= 0 for file in files
                              for key in ("additions", "deletions")))
    if row.get("owner_paths") and not scope_verified:
        return decision("PARK", "diff_scope_unverified")

    suites = _evidence(card.get("verification_evidence"), head)
    suite, finished = _latest(suites, now)
    if (not suite or not _record_id(suite.get("suite_run_id")) or
            not all(_text(suite.get(key)) for key in ("ref", "verified_by"))):
        return decision("PARK", "suite_missing_or_unbound")
    max_age = policy.get("suite_max_age_seconds")
    if type(max_age) is not int or max_age <= 0 or now - finished > timedelta(seconds=max_age):
        return decision("PARK", "suite_stale")
    if not isinstance(suite.get("result"), str) or suite["result"].lower() != "pass":
        return decision("PARK", "suite_not_green")
    citations = {"suite_run_id": suite["suite_run_id"]}

    review = current_review(card, head, now)
    author = family(card["author_provider"]) if _text(card.get("author_provider")) else None
    reviewer = family(review.get("reviewer_provider")) if review else None
    verdict = review.get("verdict") if review else None
    changes_required = isinstance(verdict, str) and verdict.upper() == "CHANGES_REQUIRED"
    # The C2 path requires an independent Opus decision before acting on a
    # Codex author and Sol reviewer. A direct APPROVE still needs independence here.
    awaiting_opus = (residual_hook and repo_id in {"odysseus", "misumi"} and changes_required and
                     reviewer == "openai" and sol_model(review.get("reviewer_provider")))
    if (not review or not _record_id(review.get("review_verdict_id")) or
            not all(_text(review.get(key)) for key in ("ref", "reviewer_provider")) or
            not author or not reviewer or author == reviewer and not awaiting_opus):
        return decision("PARK", "independent_review_missing_or_unbound", **citations)
    citations.update(review_verdict_id=review["review_verdict_id"], judge_id=None)
    if changes_required and redundant_review_id != review["review_verdict_id"]:
        return decision("FIX", "review_changes_required", **citations)
    if not changes_required and (not isinstance(verdict, str) or verdict.upper() != "APPROVE"):
        return decision("PARK", "review_verdict_unclear", **citations)

    if not scope_verified:
        return decision("PARK", "diff_scope_unverified", **citations)
    if card.get("docs_only") is True or all(_docs_path(path) for path in paths):
        guard = policy.get("docs_only") or {}
        if (len(files) > guard.get("max_files", 0) or
                sum(file["additions"] + file["deletions"] for file in files) > guard.get("max_changed_lines", 0) or
                any(not _matches(path, guard.get("paths", ())) or _matches(path, guard.get("excluded_paths", ()))
                    for path in paths)):
            return decision("PARK", "docs_scope_or_size_exceeded", **citations)
    return decision("MERGE", "verdict_chain_approved", **citations)
