#!/usr/bin/env python3
"""Propose metadata fixes from the existing queues and read-only reviewer records."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from uuid import uuid4

import yaml

try:
    from . import agentic_context as cards, agentic_portfolio as portfolio
except ImportError:
    import agentic_context as cards
    import agentic_portfolio as portfolio
    sys.path.insert(0, str(cards.ROOT))

from src.task_verification import (FULL_SHA, MODEL, RECORD_ID, acceptance_criteria, collect_verification,
                                   verification_recorded)


OUTPUT = Path("automation/review/card-hygiene")
PR_URL = re.compile(r"https://(?:api\.)?github\.com/(?:repos/)?([^/]+/[^/]+)/pulls?/(\d+)(?:/reviews)?\Z")

OWNER_FIELDS = {
    "owner_gate_class_required": ("owner_gate_class",),
    "host_required_reason_missing": ("execution_host", "host_required_reason"),
    "mechanical_executor_for_judgement": ("executor",),
    "event_date_expired": ("event_date", "status"),
    "event_date_invalid": ("event_date",),
}


def routing_records(path: Path):
    """Read the router's tagged, launched review calls from a SQLite database."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT id, task_class, concrete_model, escalation_reason FROM routing_decisions "
            "WHERE status = 'complete' AND concrete_model IS NOT NULL AND instr(escalation_reason, ' |call=') > 0"
        )
        for record_id, task_class, model, reason in rows:
            try:
                call = json.loads(reason.rsplit(" |call=", 1)[1])
            except ValueError:
                continue
            if (isinstance(call, dict) and call.get("v") == 1 and call.get("launched") is True
                    and call.get("launch_id") and isinstance(model, str) and "sol" in model.casefold()):
                yield {"source": "sol_call", "record_id": record_id, "concrete_model": model,
                       "subject": call.get("subject"), "head_sha": call.get("head_sha"),
                       "review": task_class in ("review", "code_review", "independent-review",
                                                "pr-review", "independent_review")}


def fallback_records(path: Path):
    header, _ = cards.split_card(path.read_text(encoding="utf-8-sig"))
    if isinstance(header.get("fallback_lane"), str) and header["fallback_lane"].strip():
        yield {**header, "source": "fallback_header"}


def pr_records(path: Path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("expected a JSON array of PR review records")
    for row in rows:
        if isinstance(row, dict) and row.get("submitted_at") and row.get("state") in (
            "APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED",
        ):
            yield {"source": "pr_review", "record_id": str(row.get("node_id") or row.get("id") or ""),
                   "concrete_model": row.get("concrete_model"), "head_sha": row.get("commit_id"),
                   "pull_request_url": row.get("pull_request_url"), "state": row["state"]}


def _matches(pattern: re.Pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _pr(value):
    match = PR_URL.fullmatch(value) if isinstance(value, str) else None
    return (match[1].casefold(), match[2]) if match else None


def reviewer_attestation(records: list[dict], ref: str, meta: dict, repo_slug: str) -> dict | None:
    """Return a model identity only from a structured record bound to this review."""
    repo = ref.split(":", 1)[0]
    task_id = meta.get("task_id") or cards._task_key(ref.split("/", 1)[1])
    link = meta.get("linked_pr") or meta.get("pull_request_url")
    linked_pr = (repo_slug.casefold(), str(link)) if type(link) is int and link > 0 else _pr(link)
    if linked_pr and linked_pr[0] != repo_slug.casefold():
        linked_pr = None
    expected_head = meta.get("review_head_sha") or meta.get("head_sha") or meta.get("commit_sha")
    matches = {}
    for record in records:
        source = record.get("source")
        model = record.get("concrete_model") or record.get("reviewer_model")
        record_id, head = record.get("record_id"), record.get("head_sha")
        if not (_matches(MODEL, model) and _matches(RECORD_ID, record_id) and _matches(FULL_SHA, head)):
            continue
        if expected_head is not None and head != expected_head:
            continue
        subject = record.get("subject")
        if source == "sol_call":
            matched = subject == f"{repo}:review:{task_id}" or (
                record.get("review") is True and (
                    subject == f"{repo}:task:{task_id}"
                    or (bool(linked_pr) and subject == f"{repo}:pr:{linked_pr[1]}")
                )
            )
        elif source == "fallback_header":
            matched = record.get("task_ref") == ref
        elif source == "pr_review":
            matched = bool(linked_pr) and _pr(record.get("pull_request_url")) == linked_pr
        else:
            matched = False
        if matched:
            key = (source, record_id)
            attestation = {"source": source, "record_id": record_id, "model": model, "head_sha": head}
            if key in matches and matches[key] != attestation:
                return None
            matches[key] = attestation
    if not matches or len({row["head_sha"] for row in matches.values()}) != 1:
        return None
    return matches[min(matches)]


def protected_handoff(path: Path, reason: str) -> dict:
    return {"kind": "protected_handoff", "path": str(path), "reason": reason}


def ci_verification_records(runs, ref, repo_slug, commit_sha):
    """Normalize the repository's current GitHub Actions CI workflow runs."""
    for run in runs:
        if not isinstance(run, dict) or run.get("name") != "CI" or run.get("head_sha") != commit_sha:
            continue
        repository = run.get("repository")
        if not isinstance(repository, dict) or repository.get("full_name") != repo_slug:
            continue
        # A pull-request run's nominated head does not attest its checkout.
        checkout = run["checkout_sha"] if "checkout_sha" in run else commit_sha if run.get("event") == "push" else None
        yield {"source": "github_actions", "id": str(run.get("id") or ""), "workflow": "CI",
               "task_ref": ref, "commit_sha": commit_sha, "checkout_sha": checkout,
               "conclusion": run.get("conclusion") if run.get("status") == "completed" else "pending"}


def review_verification_records(records, ref, meta, repo_slug, commit_sha):
    """Reuse attestation matching and require a submitted, structured verdict."""
    outcomes = {"APPROVE": "approved", "APPROVED": "approved", "CHANGES_REQUIRED": "changes_requested",
                "CHANGES_REQUESTED": "changes_requested", "DISMISSED": "dismissed",
                "APPROVE_WITH_CONDITIONS": "conditional"}
    for record in records:
        if record.get("source") == "pr_review":
            outcome = record.get("state")
        elif record.get("source") == "fallback_header":
            outcome = record.get("verdict")
        else:
            continue
        conclusion = outcomes.get(outcome) if isinstance(outcome, str) else None
        if not conclusion:
            continue
        proof = reviewer_attestation([record], ref, {**meta, "review_head_sha": commit_sha}, repo_slug)
        if proof:
            yield {"source": proof["source"], "id": proof["record_id"], "commit_sha": proof["head_sha"],
                   "model": proof["model"], "task_ref": ref, "conclusion": conclusion}


def git_output(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          encoding="utf-8").stdout


def committed_cards(root: Path, revision: str, queue_rel: str) -> dict[str, list[str]]:
    """Index card basenames at a Git revision even if their queue buckets moved."""
    commit = git_output(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").strip()
    paths = git_output(root, "ls-tree", "-rz", "--name-only", commit, "--", queue_rel)
    result = {}
    for path in paths.split("\x00"):
        if path.endswith(".md"):
            result.setdefault(cards._task_key(path), []).append(path)
    return result


def registered_criteria(root: Path, queue_rel: str, name: str, meta: dict, first_work_sha: str):
    """Read the card as it was before the attested first work commit."""
    if not _matches(FULL_SHA, first_work_sha):
        raise ValueError("first work commit must be a full SHA")
    revisions = git_output(root, "rev-list", "--parents", "-1", first_work_sha, "--").split()
    if len(revisions) != 2 or revisions[0] != first_work_sha:
        raise ValueError("first work commit must have one parent")
    parent = revisions[1]
    matches = []
    for path in committed_cards(root, parent, queue_rel).get(cards._task_key(name), []):
        old_meta, _ = cards.split_card(git_output(root, "show", f"{parent}:{path}"))
        if old_meta.get("task_id") == meta.get("task_id"):
            matches.append(acceptance_criteria(old_meta.get("acceptance_criteria")))
    if len(matches) > 1:
        raise ValueError("ambiguous pre-work card")
    return matches[0] if matches else None


def criteria_findings(root, queue_rel, name, meta, *, new_card, first_work_sha):
    mode = str(meta.get("execution_mode") or "").lower()
    task_type = str(meta.get("task_type") or "").lower()
    if "implementation" not in mode and "implementation" not in task_type:
        return []
    criteria = acceptance_criteria(meta.get("acceptance_criteria"))
    if criteria is None and new_card:
        return [{"code": "acceptance_criteria_missing", "reason": "Register checkable acceptance criteria before work."}]
    if criteria is None or first_work_sha is None:
        return []
    try:
        before = registered_criteria(root, queue_rel, name, meta, first_work_sha)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return [{"code": "acceptance_criteria_history_unavailable",
                 "reason": "The attested first work commit or its parent card could not be read."}]
    if before != criteria:
        return [{"code": "acceptance_criteria_late",
                 "reason": "The current criteria were not registered before the first work commit."}]
    return []


def verification_proposal(ref, meta, snapshot, source_records=()):
    """Use the existing metadata proposal shape and owner-card verification gate."""
    sha = snapshot.get("commit_sha")
    verdict = collect_verification(sha, task_ref=ref, evidence_ref=snapshot.get("evidence_ref"),
                                   implementer_model=snapshot.get("implementer_model"),
                                   records=[*snapshot.get("records", []), *source_records],
                                   deployments=snapshot.get("deployments"))
    current = meta.get("verification_evidence")
    if current is None:
        current = []
    if not isinstance(current, list):
        verdict["missing"].append("valid_card_verification_evidence")
        return {"commit_sha": sha, "missing": verdict["missing"], "recorded": False}, {}
    recorded = verification_recorded(meta, sha)
    evidence = verdict["evidence"]
    return ({"commit_sha": sha, "missing": verdict["missing"], "recorded": recorded},
            {"verification_evidence": [*current, evidence]} if evidence and not recorded else {})


def sweep_repo(repo: str, root: Path, records: list[dict], as_of: date, repo_slug: str, *,
               base_cards: dict | None = None, verification_snapshots: dict | None = None,
               ci_runs: list | None = None) -> dict:
    queue_rel, buckets = portfolio.LAYOUT[repo]
    handoffs, proposals, snapshot = [], [], []
    counts = Counter()
    try:
        queue = cards.queue_path(root, Path(queue_rel))
    except (OSError, ValueError) as exc:
        handoffs.append(protected_handoff(root / queue_rel, type(exc).__name__))
    else:
        for bucket in buckets:
            try:
                # A missing optional bucket is allowed; a non-directory bucket is unreadable.
                bucket_path = queue / bucket
                if cards.bucket_folder(queue, bucket) is None and bucket_path.exists():
                    raise NotADirectoryError(bucket_path)
                names = cards.card_names(queue, bucket)
            except (OSError, ValueError) as exc:
                handoffs.append(protected_handoff(queue / bucket, exc.label if isinstance(exc, cards.Refused)
                                                  else type(exc).__name__))
                continue
            for name in names:
                path = queue / bucket / name
                try:
                    content = cards.read_card(queue, bucket, name)
                    meta, _ = cards.split_card(content)
                    snapshot.append((bucket, name, meta, hashlib.sha256(content.encode("utf-8")).hexdigest()))
                except (OSError, ValueError) as exc:
                    reason = exc.label if isinstance(exc, cards.Refused) else type(exc).__name__
                    handoffs.append(protected_handoff(path, reason))

    parents = cards.referenced_parents(meta for _, _, meta, _ in snapshot)
    verifications = {}
    for bucket, name, meta, digest in snapshot:
        ref = f"{repo}:{bucket}/{name}"
        findings = cards.hygiene_findings(meta, name=name, bucket=bucket, parents=parents, as_of=as_of)
        edits, fields, actions = {}, set(), []
        work = (verification_snapshots or {}).get(ref, {})
        if repo == "odysseus":
            findings.extend(criteria_findings(root, queue_rel, name, meta,
                                              new_card=base_cards is not None and cards._task_key(name) not in base_cards,
                                              first_work_sha=work.get("first_work_sha")))
            if "commit_sha" in work:
                sha = work["commit_sha"]
                sources = [*ci_verification_records(ci_runs or [], ref, repo_slug, sha),
                           *review_verification_records(records, ref, meta, repo_slug, sha)]
                verifications[ref], verification_edit = verification_proposal(ref, meta, work, sources)
                if verification_edit:
                    findings.append({"code": "verification_evidence_complete",
                                     "reason": "The current machine records verify this exact work commit."})
                    edits.update(verification_edit)
        for finding in findings:
            code = finding["code"]
            fields.update(OWNER_FIELDS.get(code, ()))
            if code == "approval_scope_missing":
                fields.update(cards.missing_approval_fields(meta))
            if code == "executable_container":
                edits["execution_mode"] = "container"
        if bucket == "review":
            attestation = reviewer_attestation(records, ref, meta, repo_slug)
            recorded = meta.get("reviewer_attestation")
            if attestation and recorded != attestation:
                edits["reviewer_attestation"] = attestation
                findings.append({"code": "reviewer_attestation_backfill",
                                 "reason": "Record the reviewer identity and machine record for the reviewed revision."})
            elif not attestation:
                findings.append({"code": "reviewer_model_not_attested",
                                 "reason": "A unique, revision-bound machine record for the reviewer is unavailable."})
                actions.append({"kind": "bounded_re_review",
                                "scope": "Review the card's current deliverable once on a qualified independent lane and log its record ID."})
        if findings:
            counts.update(finding["code"] for finding in findings)
            proposals.append({
                "card": ref, "card_text_sha256": digest, "findings": findings,
                "metadata_patch": {"set": edits, "needs_evidence": sorted(fields)},
                "follow_up": actions,
            })
    report = {"repo": repo, "as_of": as_of.isoformat(), "scanned": len(snapshot), "counts": dict(counts),
              "protected_handoffs": handoffs, "proposals": proposals}
    if verification_snapshots:
        report["mechanical_verification"] = verifications
    return report


def write_proposals(root: Path, report: dict) -> None:
    """Replace a proposal set atomically, using only directories beneath OUTPUT."""
    if report["repo"] not in portfolio.LAYOUT:
        raise ValueError("unknown proposal repository")
    fd = cards._open_dir_nofollow(root.resolve(strict=True))
    tmp = f".proposals-{uuid4().hex}.tmp"
    created = False
    try:
        for part in (*OUTPUT.parts, report["repo"]):
            try:
                os.mkdir(part, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        out_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        created = True
        with os.fdopen(out_fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=True, sort_keys=True)
            stream.write("\n")
        os.replace(tmp, "proposals.json", src_dir_fd=fd, dst_dir_fd=fd)
        created = False
    finally:
        if created:
            os.unlink(tmp, dir_fd=fd)
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=portfolio.ROOT)
    parser.add_argument("--misumi-root", type=Path)
    parser.add_argument("--obsidian-phd-root", type=Path)
    parser.add_argument("--repo", choices=tuple(portfolio.LAYOUT), action="append")
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    parser.add_argument("--routing-db", type=Path, help="Read-only SQLite source with tagged Sol call records.")
    parser.add_argument("--fallback-header", action="append", type=Path, default=[],
                        help="Trusted machine-generated review report with a structured fallback-lane header.")
    parser.add_argument("--pr-reviews", action="append", type=Path, default=[],
                        help="Trusted PR review JSON export with structured concrete_model when the source attests it.")
    parser.add_argument("--base-ref", help="Check new Odysseus cards relative to this Git revision (default HEAD).")
    parser.add_argument("--verification-snapshot", type=Path,
                        help="Controller-owned exact-commit records and first-work SHAs keyed by Odysseus task ref.")
    parser.add_argument("--ci-runs", type=Path, help="Trusted GitHub Actions workflow-runs JSON export for Odysseus.")
    parser.add_argument("--dry-run", action="store_true", help="Print the report without writing proposals.")
    args = parser.parse_args()
    root = args.repo_root.resolve(strict=True)
    roots, unavailable = portfolio.resolve_roots(root, {
        "misumi": args.misumi_root, "obsidian-phd": args.obsidian_phd_root,
    })
    sources = [(path, pr_records) for path in args.pr_reviews]
    sources += [(path, fallback_records) for path in args.fallback_header]
    if args.routing_db:
        sources.append((args.routing_db, routing_records))
    records, handoffs = [], []
    for path, load in sources:
        try:
            records.extend(list(load(path)))
        except (OSError, ValueError, sqlite3.Error) as exc:
            handoffs.append(protected_handoff(path, type(exc).__name__))

    verification_snapshots = None
    if args.verification_snapshot:
        try:
            verification_snapshots = json.loads(args.verification_snapshot.read_text(encoding="utf-8"))
            if not isinstance(verification_snapshots, dict) or any(
                    not ref.startswith("odysseus:") or not isinstance(entry, dict)
                    or not isinstance(entry.get("records", []), list) for ref, entry in verification_snapshots.items()):
                raise ValueError("expected Odysseus task refs keyed to verification snapshots")
        except (OSError, ValueError) as exc:
            parser.error(f"invalid verification snapshot: {exc}")
    ci_runs = None
    if args.ci_runs:
        try:
            export = json.loads(args.ci_runs.read_text(encoding="utf-8"))
            if not isinstance(export, dict) or not isinstance(export.get("workflow_runs"), list):
                raise ValueError("expected a workflow_runs array")
            ci_runs = export["workflow_runs"]
        except (OSError, ValueError) as exc:
            parser.error(f"invalid CI workflow export: {exc}")

    with (root / "config/repositories.yaml").open(encoding="utf-8") as stream:
        slugs = {entry["id"]: entry["remote"].removeprefix("https://github.com/").removesuffix(".git")
                 for entry in yaml.safe_load(stream)["repos"] if entry["id"] in portfolio.LAYOUT}
    incomplete = False
    for repo in args.repo or portfolio.LAYOUT:
        if repo in roots:
            base_cards = None
            if repo == "odysseus":
                try:
                    base_cards = committed_cards(root, args.base_ref or "HEAD", portfolio.LAYOUT[repo][0])
                except (OSError, ValueError, subprocess.CalledProcessError):
                    if args.base_ref:
                        parser.error("could not read Odysseus cards at --base-ref")
            report = sweep_repo(repo, roots[repo], records, args.as_of, slugs[repo], base_cards=base_cards,
                                verification_snapshots=verification_snapshots if repo == "odysseus" else None,
                                ci_runs=ci_runs if repo == "odysseus" else None)
        else:
            configured = {"misumi": args.misumi_root, "obsidian-phd": args.obsidian_phd_root}[repo]
            queue = Path(portfolio.LAYOUT[repo][0])
            path = configured / queue if configured else queue
            report = {"repo": repo, "as_of": args.as_of.isoformat(), "scanned": 0, "counts": {},
                      "proposals": [], "protected_handoffs": [protected_handoff(path, unavailable[repo])]}
        report["protected_handoffs"].extend(handoffs)
        incomplete |= bool(report["protected_handoffs"])
        if args.dry_run:
            print(json.dumps(report))
        else:
            write_proposals(root, report)
            print(json.dumps({key: report[key] for key in ("repo", "scanned", "counts", "protected_handoffs")}))
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
