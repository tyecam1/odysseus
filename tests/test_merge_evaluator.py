from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from src import merge_evaluation_stage as stage, merge_evaluator as merge

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
HEAD, BASE, OTHER = "a" * 40, "b" * 40, "c" * 40


def family(provider):
    return {"codex": "openai", "haiku": "anthropic", "terra": "openai"}.get(provider)


def file(path="src/app.py", *, additions=1, deletions=0, **fields):
    return {"filename": path, "status": "modified", "additions": additions, "deletions": deletions, **fields}


@pytest.fixture
def evidence():
    return {
        "author_provider": "codex", "owner_launch": False, "linked_pr": 42,
        "protected_gate_scan": {"ref": "scan:1", "verified_by": "controller", "commit_sha": HEAD,
                                "checks": {gate: False for gate in merge.GATE_CHECKS}},
        "verification_evidence": [{"ref": "build:1", "verified_by": "lab", "commit_sha": HEAD,
                                   "suite_run_id": "suite-1", "result": "pass", "completed_at": NOW.isoformat()}],
        "review_evidence": [{"ref": "review:1", "reviewer_provider": "haiku", "commit_sha": HEAD,
                             "review_verdict_id": "review-1", "verdict": "APPROVE", "completed_at": NOW.isoformat()}],
    }


def pull(policy, repo="odysseus", **fields):
    row = policy["repositories"].get(repo, {})
    return {"repo": row.get("github"), "base_branch": row.get("base"), "number": 42, "state": "open", "draft": False,
            "head_sha": HEAD, "base_sha": BASE, "labels": [], "files": [file()], "changed_files": 1, **fields}


def evaluate(evidence, repo="odysseus", **fields):
    policy = merge.load_policy()
    return merge.evaluate(repo, pull(policy, repo, **fields), evidence, policy, now=NOW, family=family)


def assert_park(outcome, reason):
    assert outcome["action"] == "PARK"
    assert outcome["reason"] == outcome["debt"]["reason"] == reason


def test_green_approve_and_changes_required(evidence):
    assert evaluate(evidence) == {"action": "MERGE", "reason": "verdict_chain_approved", "suite_run_id": "suite-1",
                                  "review_verdict_id": "review-1", "judge_id": None}
    evidence["review_evidence"][0]["verdict"] = "CHANGES_REQUIRED"
    assert evaluate(evidence)["action"] == "FIX"


@pytest.mark.parametrize("gate", sorted(merge.GATE_CHECKS))
def test_each_protected_gate_parks_before_owner_labels(evidence, gate):
    evidence["protected_gate_scan"]["checks"][gate] = True
    assert_park(evaluate(evidence, labels=["owner-launch"]), "protected_gate_hit")


def test_absent_scan_or_clear_launch_evidence_parks(evidence):
    del evidence["owner_launch"]
    assert_park(evaluate(evidence), "owner_launch_unverified")
    del evidence["protected_gate_scan"]["checks"]["people-consent"]
    assert_park(evaluate(evidence), "protected_gate_scan_missing_or_unbound")


def test_suite_freshness_boundary_and_drift(evidence):
    suite = evidence["verification_evidence"][0]
    suite["completed_at"] = (NOW - timedelta(days=1)).isoformat()
    assert evaluate(evidence)["action"] == "MERGE"
    suite["completed_at"] = (NOW - timedelta(days=1, seconds=1)).isoformat()
    assert_park(evaluate(evidence), "suite_stale")
    suite["commit_sha"] = OTHER
    assert_park(evaluate(evidence), "suite_missing_or_unbound")
    evidence["delivery_sha"] = OTHER
    assert_park(evaluate(evidence), "delivery_head_drift")


def test_future_latest_or_failed_suite_cannot_greenlight(evidence):
    suite = evidence["verification_evidence"][0]
    evidence["verification_evidence"] += [{**suite, "result": "fail", "suite_run_id": "suite-2",
                                          "completed_at": (NOW + timedelta(seconds=1)).isoformat()}]
    assert_park(evaluate(evidence), "suite_missing_or_unbound")
    suite["completed_at"] = (NOW - timedelta(seconds=1)).isoformat()
    evidence["verification_evidence"][-1]["completed_at"] = NOW.isoformat()
    assert_park(evaluate(evidence), "suite_not_green")


def test_review_must_be_independent_current_and_unambiguous(evidence):
    review = evidence["review_evidence"][0]
    for change in ({"reviewer_provider": "terra"}, {"commit_sha": OTHER}, {"review_verdict_id": None}):
        invalid = {**evidence, "review_evidence": [{**review, **change}]}
        assert_park(evaluate(invalid), "independent_review_missing_or_unbound")
    evidence["review_evidence"] += [{**review, "verdict": "CHANGES_REQUIRED"}]
    assert_park(evaluate(evidence), "independent_review_missing_or_unbound")
    evidence["review_evidence"][0]["completed_at"] = (NOW - timedelta(seconds=1)).isoformat()
    assert evaluate(evidence)["action"] == "FIX"


def test_owner_policy_and_label_refusals(evidence):
    assert evaluate(evidence, labels=["Owner-Launch"])["action"] == "OWNER_TAP"
    assert evaluate({**evidence, "owner_launch": True})["action"] == "OWNER_TAP"
    assert evaluate(evidence, "obsidian-phd")["action"] == "OWNER_TAP"
    assert evaluate(evidence, "misumi")["action"] == "MERGE"
    assert evaluate(evidence, "misumi", files=[file("docs/owner.md")])["action"] == "OWNER_TAP"
    assert evaluate(evidence, "misumi", files=[file(status="renamed", previous_filename="OWNER.md")])["action"] == "OWNER_TAP"
    assert_park(evaluate(evidence, "unknown"), "unlisted_repository")
    assert_park(evaluate(evidence, "odysseus-upstream-lab"), "repository_forbidden")
    assert_park(evaluate(evidence, labels=None), "pr_state_or_target_unverified")
    assert_park(evaluate(evidence, base_branch="main"), "pr_state_or_target_unverified")


def test_docs_guard_inclusive_threshold_scope_and_exact_verdict_chain(evidence):
    docs = [file(f"docs/deep/{n}.md", additions=49, deletions=1) for n in range(5)]
    assert evaluate(evidence, files=docs, changed_files=5)["action"] == "MERGE"
    assert_park(evaluate(evidence, files=docs + [file("docs/one-more.md", additions=0)], changed_files=6),
                "docs_scope_or_size_exceeded")
    large = deepcopy(docs)
    large[0]["additions"] += 1
    assert_park(evaluate(evidence, files=large, changed_files=5), "docs_scope_or_size_exceeded")
    for path in ("automation/review/card.md", "docs/runtime-work-packages/proof.md", "docs/initialising-prompts/p.md",
                 "docs/large.txt"):
        assert_park(evaluate(evidence, files=[file(path)]), "docs_scope_or_size_exceeded")
    assert_park(evaluate(evidence, files=docs, changed_files=6), "diff_scope_unverified")
    assert_park(evaluate({**evidence, "review_evidence": []}, files=docs, changed_files=5),
                "independent_review_missing_or_unbound")


def test_docs_rename_checks_old_scope(evidence):
    files = [file("docs/release.md", status="renamed", previous_filename="AGENTS.md")]
    assert_park(evaluate(evidence, files=files), "docs_scope_or_size_exceeded")
    del files[0]["previous_filename"]
    assert_park(evaluate(evidence, files=files), "diff_scope_unverified")


def github_pull(number=42, **fields):
    return {"number": number, "state": "open", "draft": False, "labels": [], "head": {"sha": HEAD},
            "base": {"sha": BASE, "ref": "dev", "repo": {"full_name": "tyecam1/odysseus"}},
            "changed_files": 1, **fields}


def test_inventory_records_unlinked_pr_delivery_and_citing_dry_run(evidence):
    now = datetime.now(timezone.utc).isoformat()
    for key in ("verification_evidence", "review_evidence"):
        evidence[key][0]["completed_at"] = now
    refs = {"odysseus": {"card": evidence, "unlinked": {"delivery_sha": OTHER, "current_delivery": True}}}
    calls = []

    def source(path, deadline, *, pages=False):
        calls.append(path)
        return ([github_pull(), github_pull(43)] if "state=open" in path else
                [file()] if "/files" in path else github_pull())

    batch = stage.evaluate_batch(["odysseus"], refs, merge.load_policy(), family=family, source=source)
    approved, unlinked_pr, delivery = batch["events"]
    assert batch["mode"] == "dry-run"
    assert approved["publisher_plan"] == {"operation": "merge_pull_request", "repository": "tyecam1/odysseus",
                                          "pull_request": 42, "expected_head_sha": HEAD, "expected_base_sha": BASE,
                                          "comment": "Suite run id: suite-1\nReview verdict id: review-1\n"
                                                     "Judge id: not applicable for APPROVE"}
    assert_park(unlinked_pr, "protected_gate_scan_missing_or_unbound")
    assert_park(delivery, "delivery_open_pr_unverified")
    assert len(calls) == 3
    checkpoint = stage.append_batch({}, "tranche:1", batch)
    assert stage.append_batch(checkpoint, "tranche:1", {}) is checkpoint


def test_github_observation_failure_is_audited_and_does_not_drop_delivery():
    def source(*args, **kwargs):
        raise stage.ObservationError("github_read_unavailable")

    refs = {"odysseus": {"card": {"delivery_sha": HEAD, "current_delivery": True}}}
    events = stage.evaluate_batch(["odysseus"], refs, merge.load_policy(), family=family, source=source)["events"]
    assert_park(events[0], "github_read_unavailable")
    assert_park(events[1], "delivery_open_pr_unverified")


def test_diff_race_parks_even_if_first_snapshot_would_merge(evidence):
    for key in ("verification_evidence", "review_evidence"):
        evidence[key][0]["completed_at"] = datetime.now(timezone.utc).isoformat()

    def source(path, deadline, *, pages=False):
        return ([github_pull()] if "state=open" in path else [file()] if "/files" in path else
                github_pull(labels=[{"name": "owner-launch"}]))

    batch = stage.evaluate_batch(["odysseus"], {"odysseus": {"card": evidence}}, merge.load_policy(),
                                 family=family, source=source)
    assert_park(batch["events"][0], "pr_changed_during_observation")


def test_inventory_parks_duplicate_pr_and_ambiguous_delivery(evidence):
    del evidence["linked_pr"]
    evidence.update(delivery_sha=HEAD, current_delivery=True)

    def source(path, deadline, *, pages=False):
        assert "state=open" in path
        return [github_pull(), github_pull(), github_pull(43)]

    events = stage.evaluate_batch(["odysseus"], {"odysseus": {"card": evidence}}, merge.load_policy(),
                                  family=family, source=source)["events"]
    assert_park(events[0], "duplicate_pr_observation")
    assert_park(events[1], "protected_gate_scan_missing_or_unbound")
    assert_park(events[2], "delivery_open_pr_unverified")


def test_owner_card_link_must_be_to_the_repository_and_pr():
    pr = {"number": 42, "head_sha": HEAD}
    assert stage._matches_pull({"linked_pr": "https://github.com/tyecam1/odysseus/pull/42"}, pr,
                               "tyecam1/odysseus", False)
    assert not stage._matches_pull({"linked_pr": "https://github.com/tyecam1/misumi/pull/42", "delivery_sha": HEAD}, pr,
                                   "tyecam1/odysseus", True)
