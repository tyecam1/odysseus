from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

import pytest
import yaml

from src import lazy_usage_advisor as advisor
from src import lazy_usage_development as dev
from src import lazy_usage_runtime as rt
from src import owner_inbox
from tests.test_lazy_usage_runtime import LAB, activate, db, frontier  # existing runtime/lease fixtures


REPO = "odysseus"
SLUG = "tyecam1/odysseus"
QUEUE = Path("automation/review/agent-tasks")
SHA = "f" * 40
CLEAN = {"task_type": "implementation", "execution_mode": "implementation", "priority": "high",
         "allowed_paths": ["src/**"], "result_path": "docs/result.md"}


def card(root, name, bucket="ready", **meta):
    path = root / QUEUE / bucket / (name + ".agent-task.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = {"task_id": name, "title": name, "status": bucket, **CLEAN, **meta}
    path.write_text(f"---\n{yaml.safe_dump(fields)}---\nA bounded owning task.\n", encoding="utf-8")
    return f"{REPO}:{bucket}/{path.name}"


def hashes(root):
    return {path.relative_to(root): sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


def pr(number=1, **extra):
    return {"number": number, "state": "open", "merged_at": None, "merge_sha": None, "head_sha": SHA,
            "branch": "topic", "head_repo": SLUG, "labels": ["self-generated"], **extra}


def test_triage_classifies_all_inbox_cards_and_preserves_canonical_hashes(tmp_path):
    card(tmp_path, "ready", "inbox")
    card(tmp_path, "scope", "inbox", allowed_paths=[], result_path="")
    card(tmp_path, "original", title="Original fix")
    card(tmp_path, "duplicate", "inbox", title=" ORIGINAL  fix ")
    card(tmp_path, "old", "inbox")
    card(tmp_path, "replacement", supersedes=["old"])
    card(tmp_path, "owner", "inbox", owner_gate_class="physical_labour")
    bad = tmp_path / QUEUE / "inbox" / "unreadable.md"
    bad.write_text("Missing frontmatter", encoding="utf-8")
    before = hashes(tmp_path)

    inventory, warnings = dev.snapshot({REPO: tmp_path})
    report = dev.triage(REPO, inventory, warnings.get(REPO, ()))
    assert report["counts"] == {"duplicate": 1, "superseded": 1, "owner_class": 1,
                                "ready_as_is": 1, "needs_scope": 2}
    dev.write_triage(tmp_path, report)
    after = hashes(tmp_path)
    output = dev.OUTPUT / REPO / "inbox.json"
    assert set(after) - set(before) == {output}
    assert {path: after[path] for path in before} == before
    assert json.loads((tmp_path / output).read_text()) == report
    assert next(p for p in report["proposals"] if p["disposition"] == "duplicate")["related_card"].endswith(
        "original.agent-task.md")


def test_triage_refuses_symlinked_output_directory(tmp_path):
    review = tmp_path / "automation/review"
    review.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (review / "triage").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        dev.write_triage(tmp_path, {"repo": REPO})
    assert not list(outside.iterdir())


def test_gated_frontier_orders_unblocking_and_evidenced_reservoir(tmp_path):
    zotero = card(tmp_path, "zotero", "blocked", priority="critical", blocked_by="zotero-snapshot")
    attest = card(tmp_path, "attest", priority="high")
    repair = card(tmp_path, "repair", priority="medium")
    repin = card(tmp_path, "z-host", priority="medium")
    failed = card(tmp_path, "failure", priority="low")
    merged = card(tmp_path, "merged", "done", linked_pr=17, priority="low")
    unmerged = card(tmp_path, "unmerged", linked_pr=18, priority="critical")
    card(tmp_path, "z-drift", priority="high",
         development_signals=[{"kind": "documentation_drift", "count": 2, "evidence": "docs/drift.md"}])
    card(tmp_path, "a-flake", priority="low",
         development_signals=[{"kind": "flaky_test", "count": 3, "evidence": "tests/flakes.json"}])
    card(tmp_path, "prompt", priority="critical",
         development_signals=[{"kind": "challenger_prompt", "count": 1, "evidence": "evals/parent.json"}])
    card(tmp_path, "retro", priority="critical",
         development_signals=[{"kind": "retrospective", "count": 4, "evidence": "docs/attempts.md"}])
    card(tmp_path, "human", priority="critical", executor="human", blocked_by="zotero-snapshot")
    card(tmp_path, "finished-human", "done", executor="human")
    card(tmp_path, "protected", owner_gate_class="security", blocked_by="zotero-snapshot")
    for source in ("docs/drift.md", "tests/flakes.json", "evals/parent.json", "docs/attempts.md"):
        evidence = tmp_path / source
        evidence.parent.mkdir(exist_ok=True)
        evidence.write_text("Fixture evidence", encoding="utf-8")
    card(tmp_path, "unsupported-metric", development_signals=[
        {"kind": "flaky_test", "count": 2, "evidence": "tests/missing.json"},
    ])

    inventory, warnings = dev.snapshot({REPO: tmp_path})
    skips = {attest: "reviewer_model_not_attested", repair: "write_scope_missing", failed: "failure_backoff",
             repin: "execution_host_unresolved"}
    debts = [{"task_ref": ref, "gate": "verification", "commit_sha": SHA} for ref in (merged, unmerged)]
    prs = {REPO: (SLUG, [pr(17, state="closed", merged_at="2026-11-29T00:00:00Z"), pr(18)])}
    candidates, refused = dev.plan(inventory, warnings, skips, {"owed_reviews": debts}, prs.get)

    assert not refused
    assert [item["kind"] for item in candidates] == [
        "zotero_snapshot", "attestation_backfill", "card_repair", "host_repin", "failure_diagnosis",
        "verification_debt", "documentation_drift", "flaky_test", "challenger_prompt", "retrospective",
        "owner_preparation",
    ]
    assert candidates[0]["parent"] == zotero
    assert "zotero-read-snapshot" in candidates[0]["dependency"]
    assert candidates[5]["citation"]["pr"] == 17
    assert candidates[8]["dependency"] == "prompt-library"
    assert candidates[-1]["citation"] == {"blocker": "owner_labour"}


def test_generation_guardrails_refuse_uncited_duplicate_capped_and_external_work(tmp_path):
    ref = card(tmp_path, "gated", "blocked", blocked_by="missing-work")
    inventory, warnings = dev.snapshot({REPO: tmp_path})
    for_open = {REPO: (SLUG, [pr(1), pr(2), pr(3, state="closed")])}
    proposals, _ = dev.plan(inventory, warnings, {}, {}, for_open.get)
    proposal = proposals[0]
    assert proposal["parent"] == ref

    uncited = {**proposal, "citation": {}}
    external = {**proposal, "id": "external", "repo": "outside"}
    candidates, refused = dev.admit_candidates([uncited, external], inventory, warnings, for_open.get)
    assert not candidates
    assert refused == {proposal["id"]: "development_citation_missing", "external": "development_repo_not_internal"}

    candidates, refused = dev.admit_candidates([proposal], inventory, warnings, {}.get)
    assert not candidates and refused == {proposal["id"]: "development_pr_inventory_unavailable"}

    for_open[REPO][1].append(pr(4))
    candidates, refused = dev.admit_candidates([proposal], inventory, warnings, for_open.get)
    assert not candidates and refused == {proposal["id"]: "development_pr_cap"}

    card(tmp_path, "promoted-child", "inbox", development_proposal_id=proposal["id"])
    inventory, warnings = dev.snapshot({REPO: tmp_path})
    candidates, refused = dev.admit_candidates([proposal], inventory, warnings, for_open.get)
    assert not candidates and refused == {proposal["id"]: "development_duplicate"}


def test_pr_provenance_uses_card_link_and_existing_estate_branch(tmp_path):
    ref = card(tmp_path, "child", "ready", self_generated=True, linked_pr=12)
    inventory, warnings = dev.snapshot({REPO: tmp_path})
    branch = f"task/lazyusage-{'a' * 8}-{'b' * 4}-{'c' * 4}-{'d' * 4}-{'e' * 12}-{sha256(ref.encode()).hexdigest()[:10]}"
    prs = [pr(11), pr(12, labels=[]), pr(13, labels=[], branch=branch),
           pr(14, labels=[], branch=branch, head_repo="fork/odysseus")]
    assert dev.admission(REPO, inventory, warnings, {REPO: (SLUG, prs)}.get) == "development_pr_cap"
    assert dev.admission(REPO, inventory, warnings, {REPO: (SLUG, prs[1:])}.get) is None


def test_pr_inventory_reads_all_pages_and_fails_closed_on_bad_data(monkeypatch):
    def raw(number, labels):
        return {"number": number, "state": "open", "merged_at": None, "merge_commit_sha": None,
                "head": {"sha": SHA, "ref": "topic", "repo": {"full_name": SLUG}},
                "labels": [{"name": label} for label in labels]}

    pages = [[raw(1, ["self-generated"])], [raw(2, [])]]

    def run(argv, **kwargs):
        assert argv == ["gh", "api", "--paginate", "--slurp", f"repos/{SLUG}/pulls?state=all&per_page=100"]
        assert kwargs["check"]
        from subprocess import CompletedProcess
        return CompletedProcess(argv, 0, json.dumps(pages), "")

    monkeypatch.setattr(dev.subprocess, "run", run)
    registry = {"repos": [{"id": REPO, "remote": f"https://github.com/{SLUG}.git"}]}
    slug, rows = dev.pr_inventory(registry, REPO)
    assert slug == SLUG and [row["number"] for row in rows] == [1, 2]
    pages[1][0].pop("labels")
    assert dev.pr_inventory(registry, REPO) is None


def test_live_advance_proposes_on_no_dispatch_and_owner_preempts_at_checkpoint(db, frontier, monkeypatch):
    add, _ = frontier
    gated = add("gated", blocked_by="zotero-snapshot")
    root = rt.refresh_frontier([REPO])["roots"][REPO]
    card(root, "inbox", "inbox")
    monkeypatch.setattr(dev, "pr_inventory", lambda *args: (SLUG, []))
    run_id = activate(db)
    view = rt.advance(db, run_id)
    checkpoint = view["checkpoint"]
    candidate, retrospective = checkpoint["development_proposals"]
    assert candidate["parent"] == gated["ref"]
    assert candidate["kind"] == "zotero_snapshot"
    assert retrospective["citation"] == {"metric": "gated_task_count", "count": 1}
    assert not checkpoint.get("in_flight_execution_id")
    assert (root / dev.OUTPUT / REPO / "inbox.json").is_file()

    run = rt._load(db, run_id)
    packet = advisor.build_packet(db, run)
    assert packet["development_proposals"] == [{k: p[k] for k in ("id", "kind", "parent")}
                                                for p in (candidate, retrospective)]
    generated = add("generated", priority="critical", development_proposal_id=candidate["id"])
    assert rt._choose(rt.refresh_frontier([REPO]), run)[0] == generated
    owner = add("owner", priority="low")

    rt._checkpoint(run, in_flight_execution_id="existing-worker")
    rt.preempt_development_at_checkpoint(run)
    assert run.checkpoint["development_proposals"] == [candidate, retrospective]
    rt._checkpoint(run, in_flight_execution_id=None)
    rt.preempt_development_at_checkpoint(run)
    assert run.checkpoint["development_proposals"] == []
    assert candidate["id"] in run.checkpoint["development_history"]
    assert rt._choose(rt.refresh_frontier([REPO]), run)[0] == owner


def test_owner_originated_task_bypasses_unavailable_pr_evidence(db, frontier, monkeypatch):
    add, _ = frontier
    add("generated", priority="critical", self_generated=True)
    root = rt.refresh_frontier([REPO])
    run = rt._load(db, activate(db))
    monkeypatch.setattr(dev, "pr_inventory", lambda *args: None)
    assert rt._choose(root, run) is None
    assert set(run.checkpoint["skipped"].values()) == {"development_pr_inventory_unavailable"}

    owner = add("owner", priority="low")
    monkeypatch.setattr(dev, "pr_inventory", lambda *args: pytest.fail("owner selection needed PR inventory"))
    assert rt._choose(rt.refresh_frontier([REPO]), run)[0] == owner


def test_weekly_digest_reports_recent_unique_proposal_ids_within_existing_budget():
    start = datetime(2026, 11, 29, 12)
    proposals = [{"id": f"dev-{n:016x}", "parent": "odysseus:ready/card.md", "kind": "card_repair"} for n in range(40)]
    old = {"development_history": dev.remember({}, proposals[:1], start - timedelta(days=8))}
    fresh = {"development_history": dev.remember({}, proposals[1:], start)}
    ids = dev.weekly_items([old, fresh, fresh], start - timedelta(days=7))
    assert Counter(ids) == Counter(p["id"] for p in proposals[1:])
    title, body = owner_inbox._digest_text({"weekly_development": ids, "run": "Last run paused."}, [])
    assert title == "Daily digest"
    assert f"Self-generated proposals in the last 7 days: {ids[0]}" in body
    assert ids[-1] not in body and "more in run status)" in body
    assert len(body) <= owner_inbox.MAX_DIGEST_BODY
