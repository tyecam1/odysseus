"""Exercise the phone reply, owner ledger, evaluator and audit together."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from core.database import LazyUsageRun
from src import lazy_usage_advisor, lazy_usage_runtime as runtime
from src import merge_audit, merge_control, merge_evaluation_stage as stage, merge_evaluator
from src import owner_inbox, owner_inbox_runtime, owner_ledger
from tests.test_lazy_usage_runtime import activate, db  # noqa: F401
from tests.test_merge_evaluator import BASE, HEAD, evidence, family, file  # noqa: F401
from tests.test_owner_inbox import Phone, T0, home, write_channel  # noqa: F401


OWNER = "operator"
REPO = "tyecam1/odysseus"


def standing_grant(db, *, actor="owner"):
    return owner_ledger.record(
        db, owner=OWNER, kind="approval", task_ref="odysseus:policy/autonomous-merge-grant",
        task_id=merge_control.GRANT_ID, scope_sha256=merge_control.grant_scope(merge_evaluator.load_policy(), "odysseus"),
        actor=actor, via="fixture", model="test-model" if actor == "advisor" else None,
    )


def pull():
    return {"number": 42, "state": "open", "draft": False, "labels": [], "changed_files": 1,
            "base": {"ref": "dev", "sha": BASE, "repo": {"full_name": REPO}}, "head": {"sha": HEAD}}


def veto(text="stop S0"):
    def model(*args):
        pytest.fail("the reserved veto label must be recognized without a model")

    parsed = owner_inbox.interpret(text, {"items": {}}, 100, model)
    assert parsed["do"] == {"op": "suspend_merges"}
    _, status = owner_inbox_runtime.apply_factory(OWNER)(parsed["do"], {}, "reply-digest")
    assert status == "done"


@pytest.mark.parametrize("reply", ["stop S0", "pause #S0", "S0: stop", "#s0 pause"])
def test_phone_veto_is_prospective_and_owner_scoped(db, reply):
    before = merge_control.suspended(db, OWNER)
    veto(reply)
    assert before is False
    assert merge_control.suspended(db, OWNER)
    assert not merge_control.suspended(db, "different-owner")


@pytest.mark.parametrize("change,action,reason", [
    ("veto", "PARK", "owner_merge_veto"),
    ("revoke", "OWNER_TAP", "standing_grant_inactive"),
    ("audit", "PARK", "merge_audit_failed"),
])
def test_observer_fences_the_next_plan_even_if_state_changes_during_github_reads(
        db, evidence, home, monkeypatch, change, action, reason):
    grant = standing_grant(db)
    # Only the asserted sweep may be pending: keep C2's activation evaluation out of the queue.
    monkeypatch.setattr(runtime.fix_rounds, "REPOS", frozenset())
    run_id = activate(db)
    for record in evidence["verification_evidence"] + evidence["review_evidence"]:
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(runtime, "_merge_cards", lambda *args: {"odysseus": {"owner:card": evidence}})
    evaluate = stage.evaluate_batch
    applied = False

    def phone_veto():
        phone = Phone()
        channel = write_channel(home)
        state = home / "inbox.json"

        def cycle(now):
            return owner_inbox.cycle(
                OWNER, gather=list, author=lambda _: None, parse=lambda *_: pytest.fail("unexpected model"),
                apply=owner_inbox_runtime.apply_factory(OWNER), digest_facts=dict, state_path=state,
                channel_path=channel, clock=lambda: now, transport={"send": phone.send, "fetch": phone.fetch},
            )

        cycle(T0)
        phone.say("stop S0", T0 + 1)
        cycle(T0 + 2)
        assert any("Autonomous merges are suspended." in message["body"] for message in phone.sent)

    def github(path, deadline, *, pages=False):
        nonlocal applied
        if path.endswith("/files?per_page=100"):
            if not applied and change == "veto":
                phone_veto()
            if not applied and change == "revoke":
                assert owner_ledger.revoke(db, grant, OWNER)
            applied = True
            return [file()]
        return [pull()] if pages else pull()

    monkeypatch.setattr(stage, "evaluate_batch",
                        lambda scope, cards, policy, **kwargs: evaluate(scope, cards, policy, family=family, source=github))
    if change == "audit":
        db.get(LazyUsageRun, run_id).checkpoint = {"merge_ledger": {"invalid-live": {"mode": "live", "events": [{}]}}}
        db.commit()
    runtime.request_merge_sweep(db, run_id, OWNER, "dry-run")
    runtime._observe_merge_evaluation(db)
    run = db.get(LazyUsageRun, run_id)
    batch = run.checkpoint["merge_ledger"]["sweep:dry-run"]
    [outcome] = batch["events"]
    assert applied
    assert (outcome["action"], outcome["reason"]) == (action, reason)
    assert "publisher_plan" not in outcome
    report = lazy_usage_advisor.build_packet(db, run)["autonomous_merges"]
    assert report["suspended"] == (change == "veto")
    assert report["audit_ok"] == (change != "audit")
    if change == "revoke":
        runtime.request_merge_sweep(db, run_id, OWNER, "after-revocation")
        runtime._observe_merge_evaluation(db)
        next_batch = db.get(LazyUsageRun, run_id).checkpoint["merge_ledger"]["sweep:after-revocation"]
        assert next_batch["events"][0]["action"] == "OWNER_TAP"


def test_grant_must_come_from_owner_and_cover_current_policy(db):
    policy = merge_evaluator.load_policy()
    standing_grant(db, actor="advisor")
    assert merge_control.granted_repos(db, OWNER, policy) == set()
    standing_grant(db)
    assert merge_control.granted_repos(db, OWNER, policy) == {"odysseus"}
    policy["repositories"]["odysseus"]["base"] = "new-base"
    assert merge_control.granted_repos(db, OWNER, policy) == set()


def test_audit_rechecks_exact_head_receipts_and_preserves_history():
    merge = {**pull(), "merged": True, "merge_commit_sha": "e" * 40, "merged_by": {"login": "publisher"}}
    receipt = {"action": "MERGE", "repository": REPO, "pull_request": 42, "base_branch": "dev",
               "head_sha": HEAD, "merge_sha": merge["merge_commit_sha"], "comment_id": 91, "publisher": "publisher",
               "suite_run_id": "suite-1", "review_verdict_id": "review-1", "judge_id": "judge-1",
               "evidence": {
                   "suite": {"suite_run_id": "suite-1", "commit_sha": HEAD, "ref": "suite:1", "result": "pass"},
                   "review": {"review_verdict_id": "review-1", "commit_sha": HEAD, "ref": "review:1", "verdict": "APPROVE"},
                   "judge": {"judge_id": "judge-1", "commit_sha": HEAD, "ref": "judge:1", "verdict": "APPROVE",
                             "review_verdict_id": "review-1"},
               }}
    comment = {"id": 91, "user": {"login": "publisher"}, "issue_url": f"https://api.github.com/repos/{REPO}/issues/42",
               "body": stage.citation_comment(receipt)}
    responses = {f"repos/{REPO}/pulls/42": merge, f"repos/{REPO}/issues/comments/91": comment}
    checkpoints = stage.append_batch({}, "live:42", {"mode": "live", "events": [receipt]})
    for index in range(stage.HISTORY_LIMIT + 1):
        checkpoints = stage.append_batch(checkpoints, f"dry:{index}", {
            "mode": "dry-run", "at": f"2026-12-01T00:{index:02d}+00:00", "events": [],
        })
    ledger = checkpoints["merge_ledger"]
    assert len(ledger) == stage.HISTORY_LIMIT + 1
    assert "live:42" in ledger

    def source(path, deadline):
        return responses[path]

    assert merge_audit.verify([ledger], source=source) == {"ok": True, "verified": 1, "errors": {}}
    duplicate = merge_audit.verify([ledger, ledger], source=source)
    assert duplicate["errors"] == {"duplicate_merge_receipt": 1}
    missing = deepcopy(ledger)
    missing["live:42"]["events"][0]["judge_id"] = None
    assert merge_audit.verify([missing], source=source)["errors"] == {"verdict_chain_missing_or_unbound": 1}
    comment["issue_url"] = f"https://api.github.com/repos/{REPO}/issues/43"
    assert merge_audit.verify([ledger], source=source)["errors"] == {"github_citation_comment_mismatch": 1}
    merge["head"]["sha"] = BASE
    assert merge_audit.verify([ledger], source=source)["errors"] == {"github_merge_mismatch": 1}


def test_a_missing_grant_fences_merges_without_rewriting_the_evaluated_policy(db, monkeypatch):
    run_id = activate(db)
    seen = []

    def evaluate(scope, cards, policy, **kwargs):
        seen.append(policy["repositories"]["odysseus"]["policy"])
        return {"mode": "dry-run", "at": datetime.now(timezone.utc).isoformat(), "events": []}

    monkeypatch.setattr(runtime, "_merge_cards", lambda *args: {})
    monkeypatch.setattr(stage, "evaluate_batch", evaluate)
    runtime.request_merge_sweep(db, run_id, OWNER, "no-grant")
    runtime._observe_merge_evaluation(db)
    assert seen == ["autonomous"]
