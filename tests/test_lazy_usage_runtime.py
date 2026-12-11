"""Durable activation controls and real DB admission/recovery boundaries."""
import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from tests.helpers.import_state import clear_fake_database_modules
from tests.helpers.sqlite_db import make_temp_sqlite

clear_fake_database_modules()
import core.database as cdb
from core.database import EstateExecution, LazyUsageChild, LazyUsageRun, ParkLease, utcnow_naive
from src import estate_router, estate_write_lane as lane, lazy_usage_runtime as rt, park_lease_ops
from routes.lazy_usage_routes import setup_lazy_usage_routes
from tests.helpers.fake_worker import FakeWorker

LAB = "hz2-workstation"


@pytest.fixture
def db(monkeypatch):
    factory, engine, tmpfile = make_temp_sqlite(cdb.Base.metadata)
    monkeypatch.setattr(cdb, "SessionLocal", factory)
    monkeypatch.setattr(estate_router, "current_host_id", lambda: LAB)
    monkeypatch.setattr(lane, "_trigger_background_reconcile", lambda: None)
    monkeypatch.setattr(lane, "_observe_worker_execution", lambda execution_id: None)
    session = factory()
    yield session
    session.close()
    engine.dispose()
    os.unlink(tmpfile.name)


def activate(db, scope=("odysseus",), **overrides):
    return rt.activate_run(db, "operator", list(scope), overrides)["id"]


def fail_dispatch(*args, **kwargs):
    pytest.fail("unexpected dispatch")


@pytest.fixture
def frontier(tmp_path, monkeypatch):
    records = []
    roots = {"odysseus": tmp_path / "odysseus"}
    (roots["odysseus"] / rt.portfolio.LAYOUT["odysseus"][0] / "ready").mkdir(parents=True)

    def add(name="a", write=False, repo="odysseus", **meta):
        root = roots.setdefault(repo, tmp_path / repo)
        queue = root / rt.portfolio.LAYOUT[repo][0] / "ready"
        queue.mkdir(parents=True, exist_ok=True)
        metadata = {"task_id": name, "title": name, "status": "ready", "priority": "high",
                    "execution_mode": "implementation" if write else "read-only",
                    # An implementation must name where its output lands.
                    **({"allowed_paths": ["src/**"]} if write else {}), **meta}
        import yaml
        (queue / (name + ".md")).write_text("---\n" + yaml.safe_dump(metadata) +
                                           "---\nRun the bounded owning task.\n")
        record = {"ref": f"{repo}:ready/{name}.md", "repo_id": repo, "bucket": "ready",
                  "task_id": name, "status": "ready", "priority": "high", "eligible": "unverified"}
        records.append(record)
        return record

    monkeypatch.setattr(rt, "refresh_frontier", lambda scope: {
        "roots": dict(roots), "records": list(records), "unavailable": {},
        "counts": {"odysseus": {"ready": len(records)}}, "warnings": []})
    monkeypatch.setattr(estate_router, "resolve_route", lambda *a, **kw: {
        "ok": False, "route": {"host": LAB, "executor": "none", "model_alias": "code-strong"},
        "hosts_checked": [{"host_id": LAB, "qualified_executors": ["local", "codex", "codex-write"]}]})
    monkeypatch.setattr(estate_router, "provider_allows_dispatch", lambda *a, **kw: {"allowed": True})
    monkeypatch.setattr(rt, "delegation_preflight", lambda units: {"ok": True})
    return add, records


def frozen(view):
    """run_dict equality without the live elapsed_seconds clock."""
    view = dict(view)
    view["counters"] = {k: v for k, v in view["counters"].items()
                        if k != "elapsed_seconds"}
    return view


def read_result(**extra):
    return {"ok": True, "executed": True, "deterministic_gate": "pass", **extra}


def test_table_created_and_ceiling_clamp_conflict(db):
    assert "lazy_usage_runs" in inspect(db.get_bind()).get_table_names()
    result = rt.activate_run(db, "operator", None, {k: v * 2 for k, v in rt.CEILINGS.items()})
    assert result["budgets"] == rt.CEILINGS
    assert result["repo_scope"] == list(rt.portfolio.LAYOUT)
    with pytest.raises(rt.RunError, match="already exists") as exc:
        activate(db)
    assert exc.value.status_code == 409
    assert db.query(LazyUsageRun).count() == 1


@pytest.mark.parametrize("overrides", [{"max_paid_calls": -1}, {"max_tool_calls": True}, {"other": 3}])
def test_invalid_budgets_fail_closed(db, overrides):
    with pytest.raises(rt.RunError):
        rt.activate_run(db, "operator", None, overrides)
    assert not db.query(LazyUsageRun).count()


def test_pause_resume_stop_and_owner(db):
    run_id = activate(db)
    assert rt.pause_run(db, run_id, "operator")["state"] == "paused"
    assert rt.resume_run(db, run_id, "operator")["state"] == "running"
    with pytest.raises(rt.RunError) as exc:
        rt.pause_run(db, run_id, "intruder")
    assert exc.value.status_code == 403
    result = rt.stop_run(db, run_id, "operator")
    assert result["state"] == "stopped"
    for function in (rt.pause_run, rt.resume_run):
        with pytest.raises(rt.RunError) as exc:
            function(db, run_id, "operator")
        assert exc.value.status_code == 409
    assert rt.advance(db, run_id) == result
    assert rt.stop_run(db, run_id, "operator") == result
    assert activate(db) != run_id


@pytest.mark.parametrize("state", sorted(rt.TERMINAL))
def test_terminal_rows_cannot_be_laundered(db, state):
    run_id = activate(db)
    row = db.get(LazyUsageRun, run_id)
    row.state, row.finished_at, row.terminal_reason = state, utcnow_naive(), "original"
    db.commit()
    before = rt.run_dict(row)
    for fn in (rt.pause_run, rt.resume_run):
        with pytest.raises(rt.RunError):
            fn(db, run_id, "operator")
    assert rt.stop_run(db, run_id, "operator") == before
    assert rt.advance(db, run_id) == before


@pytest.mark.parametrize("ceiling,counter", [
    ("max_seconds", None), ("max_paid_calls", "paid_calls"), ("max_tool_calls", "tool_calls"),
    ("max_no_delivery_turns", "no_delivery_turns"), ("max_repeat_failures", "repeated_failures")])
def test_all_five_budgets_survive_restart_and_forbid_dispatch(db, monkeypatch, ceiling, counter):
    run_id = activate(db)
    row = db.get(LazyUsageRun, run_id)
    if counter:
        row.counters = {**row.counters, counter: rt.CEILINGS[ceiling]}
    else:
        row.started_at = utcnow_naive() - timedelta(seconds=rt.CEILINGS[ceiling] + 1)
    db.commit()
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    monkeypatch.setattr(estate_router, "execute_write_via_worker", fail_dispatch)
    db.close()
    with cdb.SessionLocal() as restarted:
        result = rt.advance(restarted, run_id)
        assert result["state"] == "budget_exhausted"
        assert result["terminal_reason"] == ceiling
        assert rt.advance(restarted, run_id) == result
        with pytest.raises(rt.RunError):
            rt.resume_run(restarted, run_id, "operator")


def test_no_eligible_frontier_backs_off_without_spin(db, frontier, monkeypatch):
    add, _ = frontier
    add(protected_gate="operator_release")
    run_id = activate(db)
    calls = []
    original = rt.refresh_frontier
    monkeypatch.setattr(rt, "refresh_frontier", lambda scope: (calls.append(scope), original(scope))[1])
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    result = rt.advance(db, run_id)
    assert result["state"] == "paused"
    assert result["checkpoint"]["recheck_at"]
    for _ in range(5):
        rt.advance(db, run_id)
    assert len(calls) == 1
    row = db.get(LazyUsageRun, run_id)
    row.checkpoint = {**row.checkpoint, "recheck_at": (utcnow_naive() - timedelta(seconds=1)).isoformat()}
    db.commit()
    rt.advance(db, run_id)
    assert len(calls) == 2


@pytest.mark.parametrize("due_seconds", [-1, 300])
def test_operator_pause_clears_automatic_recheck_and_requires_resume(db, frontier, monkeypatch, due_seconds):
    add, _ = frontier
    add()
    run_id = activate(db)
    row = db.get(LazyUsageRun, run_id)
    rt._park(db, row, "automatic backoff")
    row.checkpoint = {**row.checkpoint, "recheck_at":
                      (utcnow_naive() + timedelta(seconds=due_seconds)).isoformat()}
    db.commit()
    paused = rt.pause_run(db, run_id, "operator")
    assert paused["checkpoint"]["recheck_at"] is None
    assert paused["checkpoint"]["next_action"] == "operator_resume"
    original_frontier = rt.refresh_frontier
    monkeypatch.setattr(rt, "refresh_frontier", fail_dispatch)
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    db.close()
    with cdb.SessionLocal() as restarted:
        for _ in range(3):
            assert frozen(rt.advance(restarted, run_id)) == frozen(paused)
        rt.resume_run(restarted, run_id, "operator")
        monkeypatch.setattr(rt, "refresh_frontier", original_frontier)
        calls = []
        monkeypatch.setattr(estate_router, "run_task", lambda task: (
            calls.append(task), read_result(usage={"paid_calls": 1, "tool_calls": 1}))[1])
        rt.advance(restarted, run_id)
        assert len(calls) == 1


def write_setup(db, monkeypatch):
    worker = FakeWorker(monkeypatch)

    def park(repo, host, branch, session_id):
        return park_lease_ops.park_repo(repo, host, "/w/feat", branch=branch, session_id=session_id)

    monkeypatch.setattr(park_lease_ops, "park_with_worktree", park)
    return worker


def test_restart_observes_one_actual_write_dispatch(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    worker = write_setup(db, monkeypatch)
    run_id = activate(db)

    def checkpoint_before_start(host, verb, payload):
        if verb == "start":
            with cdb.SessionLocal() as other:
                row = other.get(LazyUsageRun, run_id)
                assert row.checkpoint["in_flight_execution_id"] == payload["execution_id"]
                assert row.counters["paid_calls"] == 1

    worker.on_call = checkpoint_before_start
    result = rt.advance(db, run_id)
    execution_id = result["checkpoint"]["in_flight_execution_id"]
    assert execution_id
    db.close()
    with cdb.SessionLocal() as restarted:
        for _ in range(3):
            rt.advance(restarted, run_id)
    assert worker.verbs().count("start") == 1
    assert db.query(EstateExecution).count() == 1
    assert worker.executions[execution_id]["spawns"] == 1


def test_stop_uses_worker_cancel_and_preserves_unresolved_lease(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    worker = write_setup(db, monkeypatch)
    run_id = activate(db)
    first = rt.advance(db, run_id)
    execution_id = first["checkpoint"]["in_flight_execution_id"]
    cancelled = []

    def cancel(host, verb, payload, *, deadline_s):
        assert host == LAB and deadline_s <= 10
        if verb == "status":
            return {"result": worker._view(payload["execution_id"])}
        assert verb == "cancel"
        cancelled.append(payload["execution_id"])
        worker.set_state(payload["execution_id"], "failed", result={"ok": False, "error": "execution cancelled"})
        lane._apply_view(payload["execution_id"], worker._view(payload["execution_id"]))
        return {"result": {"killed": True}}

    monkeypatch.setattr(rt, "call_worker", cancel)
    stopped = rt.stop_run(db, run_id, "operator")
    assert stopped["state"] == "stopped"
    assert cancelled == [execution_id]
    db.expire_all()
    lease = db.query(ParkLease).one()
    assert lease.status == "active"  # existing unresolved-worktree gate wins
    assert stopped["checkpoint"]["lease_release_debt"]
    # Our own cancel is not evidence about the task (live 2026-11-20: a budget stop cancelled a healthy write).
    assert next(iter(stopped["checkpoint"]["ledger"].values()))["outcome"] == "interrupted"
    assert stopped["counters"]["repeated_failures"] == 0
    rt.advance(db, run_id)
    assert worker.verbs().count("start") == 1


def test_stop_before_dispatch_releases_exact_owned_lease(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    write_setup(db, monkeypatch)
    run_id = activate(db)

    def preflight(units):
        with cdb.SessionLocal() as other:
            rt.stop_run(other, run_id, "operator")
        return {"ok": True}

    monkeypatch.setattr(rt, "delegation_preflight", preflight)
    monkeypatch.setattr(estate_router, "execute_write_via_worker", fail_dispatch)
    rt.advance(db, run_id)
    rt.advance(db, run_id)
    assert db.get(LazyUsageRun, run_id).state == "stopped"
    assert db.query(ParkLease).one().status == "released"


@pytest.fixture
def pending_increment():
    sha = "a" * 40
    execution_id = "first-delivery"
    return {
        "acceptance_decision": {"outcome": "not_yet", "execution_id": execution_id, "commit_sha": sha,
                                "review_ref": "sol-review", "judge_ref": "opus-decision",
                                "next_step": "Handle the empty input in the existing parser.",
                                "next_step_paths": ["src/nested/parser.py"]},
        "review_evidence": [
            {"ref": "sol-review", "reviewer_provider": "gpt-6.2-sol",
             "commit_sha": sha, "verdict": "CHANGES_REQUIRED"},
            {"ref": "opus-decision", "reviewer_provider": "claude-opus-5-5",
             "commit_sha": sha, "execution_id": execution_id, "verdict": "NOT_YET"},
        ],
        "verification_evidence": [{"ref": "lab-suite", "verified_by": "lab", "commit_sha": sha, "result": "pass"}],
    }


def record_pending_delivery(db, run_id, ref, *, execution_id="first-delivery", gate="owner_acceptance",
                            after_verification=True):
    run = db.get(LazyUsageRun, run_id)
    sha = "a" * 40
    rt._ledger_put(run, ref, "old-card-revision", "implementation", "delivered_pending_acceptance",
                   execution_id, delivery_sha=sha)
    debt = {"task_ref": ref, "execution_id": execution_id, "commit_sha": sha, "gate": gate}
    if gate == "owner_acceptance":
        debt["acceptance_after_verification"] = after_verification
    elif gate == "verification":
        debt["evidence_gap"] = True
    rt._set_review_debts(run, [debt])
    db.commit()
    return debt


@pytest.mark.parametrize("gate", ["owner_acceptance", "verification"])
def test_not_yet_dispatches_only_the_next_step(db, frontier, monkeypatch, pending_increment, gate):
    add, _ = frontier
    ref = add(write=True, **pending_increment)["ref"]
    worker = write_setup(db, monkeypatch)
    run_id = activate(db)
    record_pending_delivery(db, run_id, ref, gate=gate)
    preflight_calls = []

    def preflight(units):
        preflight_calls.extend(units)
        assert worker.verbs().count("start") == 0
        return {"ok": True}

    monkeypatch.setattr(rt, "delegation_preflight", preflight)
    result = rt.advance(db, run_id)
    assert result["owed_reviews"] == []
    assert result["checkpoint"]["task_ref"] == ref
    assert result["checkpoint"]["write_scope"]["allowed"] == ["src/nested/parser.py"]
    unit, = preflight_calls
    assert unit["repo"] == "odysseus" and unit["paid_provider"] == "codex"
    assert unit["requires_repo_write"] is True
    assert ref in unit["objective"]
    assert pending_increment["acceptance_decision"]["next_step"] in unit["objective"]
    assert "Run the bounded owning task." not in unit["objective"]
    assert worker.verbs().count("start") == 1



def _forget_delivery_sha(db, run_id, ref):
    run = db.get(LazyUsageRun, run_id)
    ledger = dict(run.checkpoint["ledger"])
    ledger[ref] = {key: value for key, value in ledger[ref].items() if key != "delivery_sha"}
    rt._checkpoint(run, ledger=ledger)        # an entry written before delivery_sha was recorded
    db.commit()


@pytest.mark.parametrize("case", ["binds", "other_commit", "approval_gate", "other_execution", "conflicting"])
def test_not_yet_binds_a_legacy_ledger_entry_through_its_acceptance_debt(
        db, frontier, monkeypatch, pending_increment, case):
    add, _ = frontier
    ref = add(write=True, **pending_increment)["ref"]
    worker = write_setup(db, monkeypatch)
    run_id = activate(db)
    debt = record_pending_delivery(db, run_id, ref)
    debts = {"binds": [debt],
             "other_commit": [{**debt, "commit_sha": "b" * 40}],
             "approval_gate": [{**debt, "gate": "owner_approval"}],
             "other_execution": [{**debt, "execution_id": "another-delivery"}],
             "conflicting": [debt, {**debt, "commit_sha": "b" * 40, "gate": "owner_acceptance"}]}[case]
    run = db.get(LazyUsageRun, run_id)
    rt._set_review_debts(run, debts)
    db.commit()
    _forget_delivery_sha(db, run_id, ref)
    monkeypatch.setattr(rt, "delegation_preflight", lambda units: {"ok": True})
    result = rt.advance(db, run_id)
    entry = db.get(LazyUsageRun, run_id).checkpoint["ledger"][ref]
    if case == "binds":
        assert result["owed_reviews"] == []
        assert result["checkpoint"]["task_ref"] == ref
        assert result["checkpoint"]["write_scope"]["allowed"] == ["src/nested/parser.py"]
        assert entry["delivery_sha"] == "a" * 40
        assert worker.verbs().count("start") == 1
    else:
        assert result["owed_reviews"]
        assert "delivery_sha" not in entry                # nothing was bound to an ineligible debt
        if case == "approval_gate":
            assert any(d["gate"] == "owner_approval" for d in result["owed_reviews"])
        else:
            assert worker.verbs().count("start") == 0

@pytest.mark.parametrize("case", [
    "no_decision", "missing_sol", "missing_opus", "wrong_reviewer", "wrong_judge",
    "wrong_review_sha", "wrong_judge_execution", "wrong_verdict", "stale_decision", "wrong_debt", "same_sha_replay",
    "out_of_scope", "denied_path", "traversal", "glob_path", "empty_step",
])
def test_invalid_or_replayed_not_yet_keeps_acceptance_gate(db, frontier, monkeypatch, pending_increment, case):
    add, _ = frontier
    decision = pending_increment["acceptance_decision"]
    review, judge = pending_increment["review_evidence"]
    execution_id = "first-delivery"
    if case == "no_decision":
        del pending_increment["acceptance_decision"]
    elif case == "missing_sol":
        decision["review_ref"] = "unrecorded"
    elif case == "missing_opus":
        decision["judge_ref"] = "unrecorded"
    elif case == "wrong_reviewer":
        review["reviewer_provider"] = "gpt-6.2-terra"
    elif case == "wrong_judge":
        judge["reviewer_provider"] = "claude-sonnet-5-5"
    elif case == "wrong_review_sha":
        review["commit_sha"] = "b" * 40
    elif case == "wrong_judge_execution":
        judge["execution_id"] = "another-delivery"
    elif case == "wrong_verdict":
        judge["verdict"] = "APPROVE"
    elif case == "stale_decision":
        decision["execution_id"] = judge["execution_id"] = "unrelated-delivery"
    elif case == "same_sha_replay":
        execution_id = "later-delivery"
    elif case == "out_of_scope":
        decision["next_step_paths"] += ["tests/test_parser.py"]
    elif case == "denied_path":
        pending_increment["denied_paths"] = ["src/nested/parser.py"]
    elif case == "traversal":
        decision["next_step_paths"] = ["src/../tests/test_parser.py"]
    elif case == "glob_path":
        decision["next_step_paths"] = ["src/**"]
    elif case == "empty_step":
        decision["next_step"] = "  "
    ref = add(write=True, **pending_increment)["ref"]
    run_id = activate(db)
    debt = record_pending_delivery(db, run_id, ref, execution_id=execution_id,
                                   gate="verification" if case == "same_sha_replay" else "owner_acceptance")
    if case == "wrong_debt":
        execution_id = "earlier-delivery"
        debt = {**debt, "execution_id": execution_id}
        rt._set_review_debts(db.get(LazyUsageRun, run_id), [debt])
        db.commit()
    monkeypatch.setattr(rt, "delegation_preflight", fail_dispatch)
    result = rt.advance(db, run_id)
    remaining, = result["owed_reviews"]
    assert remaining["execution_id"] == execution_id
    assert remaining["gate"] == "owner_acceptance" and remaining["acceptance_after_verification"]
    if case != "same_sha_replay":
        assert remaining == debt
    assert result["checkpoint"]["skipped"][ref] == "awaiting_owner_acceptance"


@pytest.mark.parametrize("valid", [False, True])
@pytest.mark.parametrize("handoff", [False, True])
def test_not_yet_preserves_protected_gates(db, frontier, monkeypatch, pending_increment, valid, handoff):
    add, _ = frontier
    if not valid:
        pending_increment["acceptance_decision"]["judge_ref"] = "unrecorded"
    record = add(write=True, approval_required=True, executor="human" if handoff else "codex", **pending_increment)
    ref = record["ref"]
    run_id = activate(db)
    debt = record_pending_delivery(db, run_id, ref, gate="owner_approval")
    run = db.get(LazyUsageRun, run_id)
    acceptance = {**debt, "gate": "owner_acceptance", "acceptance_after_verification": True}
    rt._set_review_debts(run, [debt, acceptance])
    snapshot = rt.refresh_frontier(run.repo_scope)
    rt._resolve_met_debts(run, ref, snapshot)
    assert run.checkpoint["owed_reviews"] == [debt, acceptance]
    verdict = rt._assess(snapshot, run, record)
    if handoff:
        assert verdict["blocker"] == "protected_handoff"
    else:
        assert verdict["kind"] == "reconnaissance" and not verdict["delivers"]
        assert verdict["blocker"] == "awaiting_owner_acceptance"


def test_quota_error_parks_verbatim_debt_and_other_task_continues(db, frontier, monkeypatch):
    add, _ = frontier
    add("a")
    add("b")
    reset_at = (utcnow_naive().replace(microsecond=0) + timedelta(hours=2))
    retry_after = reset_at.isoformat() + "+00:00"
    error = ("You've hit your usage limit. Try again at "
             + reset_at.strftime("%H:%M on %Y-%m-%d") + ".")
    calls = []

    def execute(task):
        calls.append(task["objective"])
        if len(calls) == 1:
            return {"ok": False, "executed": True, "provider": "codex", "error": error,
                    "provider_health": {"state": "quota_exhausted", "retry_after": retry_after,
                                        "retry_after_assumed": False}}
        return read_result()

    monkeypatch.setattr(estate_router, "run_task", execute)
    run_id = activate(db)
    first = rt.advance(db, run_id)
    assert first["state"] == "running"
    debt = first["owed_reviews"][0]
    assert debt["error"] == error
    assert debt["retry_after"] == retry_after
    second = rt.advance(db, run_id)
    assert len(calls) == 2 and "ready/b.md" in calls[1]
    assert second["owed_reviews"][0] == debt
    assert "Run the bounded owning task" not in json.dumps(second["checkpoint"])


def quota_result(error="usage limit", retry_after="2000-01-01T00:00:00+00:00"):
    return {"ok": False, "executed": True, "provider": "codex", "error": error,
            "provider_health": {"state": "quota_exhausted", "retry_after": retry_after,
                                "retry_after_assumed": False}}


@pytest.mark.parametrize("owner_outcome", ["pending", "accepted", "terminal"])
def test_quota_debt_resolved_after_successful_retry(db, frontier, monkeypatch, owner_outcome):
    add, _ = frontier
    add()
    calls = []

    def execute(task):
        calls.append(task)
        return quota_result() if len(calls) == 1 else read_result(usage={"paid_calls": 1, "tool_calls": 1})

    monkeypatch.setattr(estate_router, "run_task", execute)
    run_id = activate(db)
    first = rt.advance(db, run_id)
    assert first["owed_reviews"][0]["error"] == "usage limit"
    if owner_outcome != "pending":
        monkeypatch.setattr(rt, "reconcile_task_status", lambda *a: {
            "delivered": owner_outcome == "accepted", "status": "done" if owner_outcome == "accepted" else "rejected"})
    result = rt.advance(db, run_id)
    assert len(calls) == 2
    assert not any(d.get("error") for d in result["owed_reviews"])
    if owner_outcome == "pending":
        assert len(result["owed_reviews"]) == 1
        assert result["owed_reviews"][0]["gate"] == "owner_acceptance"
    else:
        assert result["owed_reviews"] == []
    # An expired quota entry must not authorize another call at unchanged HEAD.
    rt.advance(db, run_id)
    assert len(calls) == 2


def test_repeated_quota_debt_keeps_newest_per_task_gate(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    calls = []

    def execute(task):
        calls.append(task)
        return quota_result("first" if len(calls) == 1 else "newest",
                            "2000-01-01T00:00:00+00:00" if len(calls) == 1 else "2999-01-01T00:00:00+00:00")

    monkeypatch.setattr(estate_router, "run_task", execute)
    run_id = activate(db)
    first = rt.advance(db, run_id)
    # Preserve compatibility with legacy checkpoints lacking gate labels,
    # including accumulated duplicates and an independent owner gate.
    row = db.get(LazyUsageRun, run_id)
    legacy = {k: v for k, v in first["owed_reviews"][0].items() if k != "gate"}
    owner = {**legacy, "gate": "owner_acceptance", "error": None, "retry_after": None}
    row.checkpoint = {**row.checkpoint, "owed_reviews": [legacy, {**legacy, "execution_id": "older"}, owner]}
    db.commit()
    result = rt.advance(db, run_id)
    assert len(calls) == 2
    assert len(result["owed_reviews"]) == 2
    verification = next(d for d in result["owed_reviews"] if d.get("error"))
    assert verification["error"] == "newest"
    assert verification["execution_id"] == result["checkpoint"]["last_execution_id"]
    assert verification["retry_after"] == "2999-01-01T00:00:00+00:00"
    assert owner in result["owed_reviews"]
    rt.advance(db, run_id)
    assert len(calls) == 2


@pytest.mark.parametrize("owner_status", ["accepted", "done", "completed", "rejected", "superseded", "closed", "cancelled", "missing"])
def test_frontier_reconciles_debt_without_retry_or_inferred_delivery(db, frontier, monkeypatch, owner_status):
    add, records = frontier
    record = add()
    monkeypatch.setattr(estate_router, "run_task", lambda task: quota_result())
    run_id = activate(db)
    first = rt.advance(db, run_id)
    assert len(first["owed_reviews"]) == 1
    if owner_status in {"accepted", "missing"}:
        root = rt.refresh_frontier(["odysseus"])["roots"]["odysseus"]
        queue = root / "automation/review/agent-tasks"
        (queue / "ready/a.md").unlink()
        records.clear()
        if owner_status == "accepted":
            (queue / "done").mkdir()
            (queue / "done/a.md").write_text("---\nstatus: done\nacceptance_evidence: owner verified\n---\n")
    else:
        record["status"] = owner_status
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    # A future reset prevents a retry of an absent task regardless of the fix.
    # Terminal owner evidence must resolve the debt without another execution.
    result = rt.advance(db, run_id)
    if owner_status == "missing":
        assert result["owed_reviews"] == first["owed_reviews"]
        assert result["state"] == "paused"
    else:
        assert result["owed_reviews"] == []
    assert db.query(EstateExecution).count() == 1


def test_uncertain_read_response_is_observed_never_replayed(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    calls = []

    def execute(task):
        calls.append(task)
        raise ConnectionError("response lost")

    monkeypatch.setattr(estate_router, "run_task", execute)
    run_id = activate(db)
    first = rt.advance(db, run_id)
    assert first["checkpoint"]["in_flight_execution_id"]
    rt.resume_run(db, run_id, "operator")
    rt.advance(db, run_id)
    assert len(calls) == 1


def test_child_usage_accounted_once_and_exhausts_budget(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    monkeypatch.setattr(estate_router, "run_task", lambda task: read_result(usage={"paid_calls": 12, "tool_calls": 30}))
    run_id = activate(db)
    result = rt.advance(db, run_id)
    assert result["counters"]["paid_calls"] == 12
    assert result["counters"]["tool_calls"] == 32  # frontier/preflight plus child aggregate; polling is not charged
    assert result["state"] == "budget_exhausted"
    assert rt.advance(db, run_id) == result


def test_no_dispatch_with_unqualified_provider(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    monkeypatch.setattr(estate_router, "_resolve_paid_provider", lambda *a, **k: {"provider": "glm"})
    monkeypatch.setattr(estate_router, "execute_write_via_worker", fail_dispatch)
    assert rt.advance(db, activate(db))["state"] == "paused"
    assert not db.query(ParkLease).count()


def test_last_reserved_paid_call_can_be_admitted(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    worker = write_setup(db, monkeypatch)
    result = rt.advance(db, activate(db, max_paid_calls=1))
    assert result["checkpoint"]["in_flight_execution_id"]
    assert worker.verbs().count("start") == 1


def test_stop_after_admission_before_start_fences_worker(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    worker = write_setup(db, monkeypatch)
    monkeypatch.setattr(rt, "call_worker", worker.call)
    run_id = activate(db)
    original_start = lane._dispatch_start

    def delayed_start(execution_id):
        with cdb.SessionLocal() as other:
            stopped = rt.stop_run(other, run_id, "operator")
            assert stopped["state"] == "stopped"
        original_start(execution_id)

    monkeypatch.setattr(lane, "_dispatch_start", delayed_start)
    result = rt.advance(db, run_id)
    assert result["state"] == "stopped"
    assert not result["checkpoint"]["in_flight_execution_id"]
    assert worker.verbs().count("start") == 0
    assert db.query(ParkLease).one().status == "released"


def test_stop_before_admission_guard_prevents_start(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True)
    worker = write_setup(db, monkeypatch)
    run_id = activate(db)

    def stop_during_verify(host, verb, payload):
        if verb == "worktree.verify":
            with cdb.SessionLocal() as other:
                rt.stop_run(other, run_id, "operator")

    worker.on_call = stop_during_verify
    result = rt.advance(db, run_id)
    assert result["state"] == "stopped"
    assert not db.query(EstateExecution).count()
    assert "start" not in worker.verbs()


def test_competing_advances_do_not_duplicate_dispatch(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    run_id = activate(db)
    entered, release = threading.Event(), threading.Event()
    original = rt.refresh_frontier
    calls, results = [], []

    def hold_frontier(scope):
        entered.set()
        assert release.wait(10)
        return original(scope)

    monkeypatch.setattr(rt, "refresh_frontier", hold_frontier)
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])

    def advance_worker():
        with cdb.SessionLocal() as other:
            results.append(rt.advance(other, run_id))

    thread = threading.Thread(target=advance_worker)
    thread.start()
    try:
        assert entered.wait(5)
        other = rt.advance(db, run_id)
        assert other["checkpoint"]["phase"] == "selecting"
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive() and len(results) == 1
    assert len(calls) == 1


def test_stale_approval_claim_gets_read_only_assessment(db, frontier, monkeypatch):
    add, _ = frontier
    add(write=True, approval_required=True)
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])
    rt.advance(db, activate(db))
    assert len(calls) == 1
    assert calls[0]["task_class"] == "repository-reconnaissance"
    assert "mode" not in calls[0]["routing"]
    assert "re-adjudicate" in calls[0]["objective"]
    assert not db.query(ParkLease).count()


def test_advisory_call_is_metered_by_construction_and_does_not_fence(db, frontier, monkeypatch):
    """run_task is one synchronous call with no children: the runtime records what it
    charged. The unreported-usage fence for durable worker boundaries is covered in
    test_lazy_usage_delivery.py::test_missing_worker_usage_still_fences_continuation."""
    add, _ = frontier
    add("a")
    add("b")
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])
    run_id = activate(db)
    result = rt.advance(db, run_id)
    assert not result["checkpoint"].get("usage_accounting_pending")
    assert result["state"] == "running"
    assert rt.advance(db, run_id)["counters"]["tool_calls"] >= 2
    assert len(calls) == 2


def test_simultaneous_activations_use_database_singleton_guard(db):
    barrier = threading.Barrier(2)
    outcomes = []

    def start():
        with cdb.SessionLocal() as other:
            barrier.wait(timeout=5)
            try:
                outcomes.append(rt.activate_run(other, "operator")["state"])
            except rt.RunError as exc:
                outcomes.append(exc.status_code)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
        assert not thread.is_alive()
    assert sorted(outcomes, key=str) == [409, "requested"]
    assert db.query(LazyUsageRun).count() == 1


def test_read_timeout_is_clamped_before_existing_worker_boundary(monkeypatch):
    from datetime import datetime, timezone
    from src import estate_worker_client
    monkeypatch.setattr(estate_worker_client, "call_worker", fail_dispatch)
    result = estate_router._dispatch_read_only(LAB, "codex", {
        "objective": "bounded", "_activation_deadline":
            (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()})
    assert result["executed"] is False
    assert result["error_code"] == "activation_deadline_exhausted"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux advisory ownership")
@pytest.mark.parametrize("fault,expected", [
    ("before_record", "interrupted"), ("popen_fails", "interrupted"), ("after_record", "interrupted"),
    ("unproved_exit", "running"), ("launch_writes_fail", "interrupted"),
])
def test_advisory_backend_fault_at_activation_boundary(db, frontier, monkeypatch, tmp_path, fault, expected):
    add, _ = frontier
    add()
    monkeypatch.setattr(estate_router, "owns_advisory_on_lab", lambda host: host == LAB)
    execution_ids = []
    marker = tmp_path / "provider-started"
    provider_code = (
        "import pathlib, sys; pathlib.Path(sys.argv[1]).touch(); "
        "import signal; signal.pause()"
    )
    original_record = estate_router._advance_advisory_ownership
    exited = []
    if fault == "before_record":
        def kill_before_record(execution_id, expected_ownership, ownership, **fields):
            if ownership["state"] == "recorded":
                assert not marker.exists()
                time.sleep(0.3)
                with open(f"/proc/{ownership['pid']}/cmdline", "rb") as handle:
                    assert handle.read().split(b"\0")[1:4] == [b"-I", b"-S", b"-c"]
                os.kill(ownership["pid"], signal.SIGKILL)
                raise OSError("backend killed before ownership commit")
            return original_record(execution_id, expected_ownership, ownership, **fields)

        monkeypatch.setattr(estate_router, "_advance_advisory_ownership", kill_before_record)
    elif fault == "launch_writes_fail":
        def fail_launch_writes(execution_id, expected_ownership, ownership, **fields):
            if ownership["state"] in {"recorded", "not_launched"}:
                raise OSError(f"could not persist {ownership['state']}")
            return original_record(execution_id, expected_ownership, ownership, **fields)

        monkeypatch.setattr(estate_router, "_advance_advisory_ownership", fail_launch_writes)
    elif fault == "unproved_exit":
        monkeypatch.setattr(lane, "ADVISORY_SETTLE_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(lane, "_advisory_session_empty", lambda ownership: bool(exited))

    def dispatch(task):
        advisory = task["_advisory_dispatch"]
        execution_ids.append(advisory.execution_id)
        with cdb.SessionLocal() as other:
            row = other.get(EstateExecution, advisory.execution_id)
            assert row.advisory_ownership_json == estate_router.ADVISORY_OWNERSHIP_PENDING
            assert row.worker_handle_json is None
        claim = (advisory.execution_id, advisory.start(LAB))
        if fault == "before_record":
            with pytest.raises(OSError, match="before ownership commit"):
                estate_router._spawn_advisory_backend([sys.executable, "-c", provider_code, str(marker)],
                                                      claim=claim, start_new_session=True)
        elif fault == "launch_writes_fail":
            with pytest.raises(OSError, match="could not persist recorded"):
                estate_router._spawn_advisory_backend([sys.executable, "-c", provider_code, str(marker)],
                                                      claim=claim, start_new_session=True)
        elif fault == "popen_fails":
            def refuse(*args, **kwargs):
                raise OSError("spawn refused")

            with monkeypatch.context() as patch:
                patch.setattr(estate_router.subprocess, "Popen", refuse)
                with pytest.raises(OSError, match="spawn refused"):
                    estate_router._spawn_advisory_backend([sys.executable, "-c", provider_code, str(marker)],
                                                          claim=claim, start_new_session=True)
        else:
            with estate_router._spawn_advisory_backend(
                [sys.executable, "-c", provider_code, str(marker)], claim=claim, start_new_session=True,
            ) as proc:
                try:
                    with cdb.SessionLocal() as other:
                        ownership = json.loads(other.get(EstateExecution, advisory.execution_id).advisory_ownership_json)
                        assert ownership["state"] == "recorded" and ownership["pid"] == proc.pid
                    deadline = time.monotonic() + 5
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    assert marker.exists()
                finally:
                    proc.kill()
                assert proc.wait(timeout=5) == -signal.SIGKILL
        raise OSError("dispatch lost the backend response")

    monkeypatch.setattr(estate_router, "run_task", dispatch)
    run_id = activate(db)
    rt.advance(db, run_id)
    assert len(execution_ids) == 1
    execution_id = execution_ids[0]
    row = db.get(EstateExecution, execution_id)
    assert row.lifecycle_state == expected
    assert row.error and row.result_json is None
    assert row.worker_pid == os.getpid()
    not_launched = fault in {"before_record", "popen_fails"}
    ownership = json.loads(row.advisory_ownership_json)
    if fault == "launch_writes_fail":
        assert ownership["state"] == "launching"
        # Even if the storage failure clears, the exact late recorded
        # write cannot reopen the gate on the terminal row.
        with pytest.raises(RuntimeError, match="execution id already used"):
            original_record(execution_id, row.advisory_ownership_json, {**ownership, "state": "recorded"})
    else:
        assert ownership["state"] == ("not_launched" if not_launched else "recorded")
        assert ownership.get("released") is (None if not_launched else True)
    if not_launched or fault == "launch_writes_fail":
        assert not marker.exists()
    with pytest.raises(RuntimeError, match="execution id already used"):
        estate_router.AdvisoryDispatch(execution_id).start(LAB)
    lane.reconcile_stale_estate_executions(db, EstateExecution)
    assert db.get(EstateExecution, execution_id).lifecycle_state == expected
    if fault == "unproved_exit":
        exited.append(True)
        lane.reconcile_stale_estate_executions(db, EstateExecution)
        db.expire_all()
        assert db.get(EstateExecution, execution_id).lifecycle_state == "interrupted"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux advisory ownership")
def test_exited_advisory_without_terminal_write_settles_after_deadline(db, frontier, monkeypatch):
    add, _ = frontier
    add(approval_required=True)
    monkeypatch.setattr(estate_router, "owns_advisory_on_lab", lambda host: host == LAB)
    now = utcnow_naive()
    deadline = now + timedelta(seconds=30)

    def lose_worker_result(task):
        dispatch = task["_advisory_dispatch"]
        claim = (dispatch.execution_id, dispatch.start(LAB, deadline_at=deadline))
        with estate_router._spawn_advisory_backend([sys.executable, "-c", "pass"],
                                                   claim=claim, start_new_session=True) as proc:
            assert proc.wait(timeout=5) == 0
        raise OSError("worker result lost")

    def lose_terminal_write(*args, **kwargs):
        raise OSError("advisory terminal write unavailable")

    monkeypatch.setattr(estate_router, "run_task", lose_worker_result)
    monkeypatch.setattr(lane, "settle_advisory_dispatch", lose_terminal_write)
    run_id = activate(db)
    before = rt.advance(db, run_id)
    execution_id = before["checkpoint"]["in_flight_execution_id"]
    assert before["counters"]["paid_calls"] == 1
    assert db.get(EstateExecution, execution_id, populate_existing=True).lifecycle_state == "running"
    monkeypatch.setattr(lane, "_now", lambda: now)
    assert lane._reconcile_legacy(db, EstateExecution) == 0
    monkeypatch.setattr(lane, "_now", lambda: deadline)
    probe_deadline = time.monotonic() + 5
    while lane._reconcile_legacy(db, EstateExecution) == 0 and time.monotonic() < probe_deadline:
        time.sleep(0.01)
    row = db.get(EstateExecution, execution_id, populate_existing=True)
    assert row.lifecycle_state == "interrupted" and row.result_json is None
    assert json.loads(row.advisory_ownership_json)["released"] is True

    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    after = rt.advance(db, run_id)
    cp = after["checkpoint"]
    assert cp["last_execution_id"] == execution_id and not cp["in_flight_execution_id"]
    assert not cp.get("usage_accounting_pending")
    assert after["usage"] == before["usage"]


@pytest.mark.parametrize("executor,cleared", [("lazyusage-advisory", True), ("codex-write", False)])
def test_stale_serial_usage_fence_clears_only_for_interrupted_advisory(db, monkeypatch, executor, cleared):
    run_id = activate(db)
    old = EstateExecution(id="lost-result", objective="synthetic", executor=executor, provider="glm",
                          host_id=LAB, repo_id="odysseus", lifecycle_state="interrupted")
    db.add(old)
    run = db.get(LazyUsageRun, run_id)
    run.state = "paused"
    rt._charge(run, paid_calls=1, tool_calls=1)
    rt._save(db, run, phase="idle", pause_reason="operator", usage_accounting_pending=old.id,
             usage_accounting_reason="worker did not report child paid/tool totals; further dispatch fenced")
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)

    after = rt.advance(db, run_id)
    assert after["state"] == "paused" and after["checkpoint"]["pause_reason"] == "operator"
    assert after["checkpoint"]["usage_accounting_pending"] == (None if cleared else old.id)
    assert after["counters"]["paid_calls"] == after["counters"]["tool_calls"] == 1
    assert (after["checkpoint"]["usage_accounting_reason"] is None) == cleared


@pytest.mark.parametrize("ok", [True, False])
@pytest.mark.parametrize("owned", [True, False])
def test_advisory_synchronous_result_shape(db, frontier, monkeypatch, ok, owned):
    add, _ = frontier
    add()
    monkeypatch.setattr(estate_router, "owns_advisory_on_lab", lambda host: owned)
    result = {"ok": ok, "executed": ok, "placement": {"attested": ok},
              "execution": {"output": "answer"} if ok else {"error": "provider refused"}}

    def dispatch(task):
        assert ("_advisory_dispatch" in task) == owned
        return result

    monkeypatch.setattr(estate_router, "run_task", dispatch)
    rt.advance(db, activate(db))
    row = db.query(EstateExecution).one()
    assert row.lifecycle_state == ("succeeded" if ok else "failed")
    assert row.worker_handle_json is None
    assert (row.advisory_ownership_json is not None) == owned
    assert json.loads(row.result_json) == {**result, "usage": {"paid_calls": int(row.provider != "local"), "tool_calls": 1}}


def test_verified_quota_fails_over_only_to_qualified_glm_read(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    def route(task, **kwargs):
        provider = task["routing"].get("paid_provider", "codex")
        return {"route": {"executor": "none", "host": LAB, "model_alias": "code-strong"},
                "hosts_checked": [{"host_id": LAB, "qualified_executors": [provider]}]}
    monkeypatch.setattr(estate_router, "resolve_route", route)
    monkeypatch.setattr(estate_router, "provider_allows_dispatch", lambda provider, **kwargs: {
        "allowed": provider == "glm", "state": "ok" if provider == "glm" else "quota_exhausted"})
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])
    rt.advance(db, activate(db))
    assert len(calls) == 1
    assert calls[0]["routing"]["paid_provider"] == "glm"


def _spent_codex_window(monkeypatch, *, glm_qualified=True):
    """The provider states a spent weekly window; no call has failed, so the outcome gate still allows Codex."""
    from src import provider_usage

    reading = {"source": provider_usage.LIVE_SOURCE, "confidence": "provider-stated",
               "windows": [{"window_minutes": 10080, "used_percent": 99,
                            "resets_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()}]}
    monkeypatch.setattr(provider_usage, "codex_windows_cached", lambda: reading)

    def route(task, **kwargs):
        provider = task["routing"].get("paid_provider", "codex")
        qualified = ["codex", "codex-write"] if provider == "codex" else [provider] if glm_qualified else []
        return {"route": {"executor": "none", "host": LAB, "model_alias": "code-strong"},
                "hosts_checked": [{"host_id": LAB, "qualified_executors": qualified}]}

    monkeypatch.setattr(estate_router, "resolve_route", route)


def test_serial_run_skips_codex_write_while_window_spent(db, frontier, monkeypatch):
    add, _ = frontier
    write = add("a-write", write=True)
    read = add("b-read")
    _spent_codex_window(monkeypatch)
    run = db.get(LazyUsageRun, activate(db))
    skips = {}
    selection = {**rt.refresh_frontier(["odysseus"]), "_selection_skips": skips}
    verdict = rt._assess(selection, run, write)
    assert verdict["ok"] is False and verdict["blocker"] == "provider_usage_window"
    chosen = rt._choose(selection, run)
    assert chosen[0]["ref"] == read["ref"] and chosen[5] == "glm"
    assert skips == {write["ref"]: "provider_usage_window"}


def test_read_only_fails_over_to_glm_when_window_spent(db, frontier, monkeypatch):
    add, _ = frontier
    add()
    _spent_codex_window(monkeypatch)
    assert estate_router.provider_allows_dispatch("codex")["allowed"] is True
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])
    rt.advance(db, activate(db))
    assert len(calls) == 1
    assert calls[0]["routing"]["paid_provider"] == "glm"


def test_advance_admits_glm_read_below_blocked_codex_write(db, frontier, monkeypatch):
    add, _ = frontier
    write = add("a-write", write=True)
    read = add("b-read")
    _spent_codex_window(monkeypatch)
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (calls.append(task), read_result())[1])
    monkeypatch.setattr(park_lease_ops, "park_with_worktree", fail_dispatch)
    view = rt.advance(db, activate(db))
    assert [call["routing"]["paid_provider"] for call in calls] == ["glm"]
    assert view["state"] != "paused" and view["checkpoint"]["task_ref"] == read["ref"]
    assert view["checkpoint"]["skipped"] == {write["ref"]: "provider_usage_window"}


def test_all_cards_window_blocked_parks_without_charging_no_delivery_turns(db, frontier, monkeypatch):
    add, _ = frontier
    add("a-write", write=True)
    add("b-read")
    _spent_codex_window(monkeypatch, glm_qualified=False)
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    monkeypatch.setattr(park_lease_ops, "park_with_worktree", fail_dispatch)
    run_id = activate(db)
    for _ in range(rt.CEILINGS["max_no_delivery_turns"] + 2):
        before = utcnow_naive()
        view = rt.advance(db, run_id)
        assert view["state"] == "paused"
        assert view["checkpoint"]["pause_reason"].startswith("provider usage window")
        wait = datetime.fromisoformat(view["checkpoint"]["recheck_at"]) - before
        assert timedelta(seconds=rt.USAGE_RECHECK_SECONDS - 5) <= wait <= timedelta(seconds=rt.USAGE_RECHECK_SECONDS + 60)
        assert view["counters"].get("no_delivery_turns", 0) == 0
        assert view["counters"]["paid_calls"] == 0
        row = db.get(LazyUsageRun, run_id)
        row.checkpoint = {**row.checkpoint, "recheck_at": (before - timedelta(seconds=1)).isoformat()}
        db.commit()


@pytest.mark.parametrize("review_kind", ["review", "independent-review", "bucket"])
@pytest.mark.parametrize("alternate_model", [None, "glm-4", "sol", "glm-flash"])
def test_quota_failover_revalidates_concrete_reviewer(db, frontier, monkeypatch, review_kind, alternate_model):
    add, _ = frontier
    record = add(**({"task_type": review_kind} if review_kind != "bucket" else {}))
    scope = ["odysseus"]
    if review_kind == "bucket":
        # odysseus has no review bucket in portfolio LAYOUT; use a repo that does.
        base = rt.refresh_frontier(["odysseus"])["roots"]["odysseus"].parent
        phd = base / "obsidian-PhD"
        queue = phd / "automation/review/agent-tasks"
        (queue / "review").mkdir(parents=True)
        (queue / "ready").mkdir(parents=True)
        (base / "odysseus/automation/review/agent-tasks/ready/a.md").rename(
            queue / "review/a.md")
        record.update(bucket="review", ref="obsidian-phd:review/a.md",
                       repo_id="obsidian-phd")
        scope = ["obsidian-phd"]
        monkeypatch.setattr(rt, "refresh_frontier", lambda s: {
            "roots": {"obsidian-phd": phd}, "records": [record],
            "unavailable": {}, "counts": {"obsidian-phd": {"review": 1}},
            "warnings": []})

    def route(task, **kwargs):
        provider = task["routing"].get("paid_provider", "codex")
        return {"route": {"executor": "none", "host": LAB, "model_alias": "code-strong",
                          "concrete_model": alternate_model if provider == "glm" else "terra"},
                "hosts_checked": [{"host_id": LAB, "qualified_executors": [provider]}]}

    monkeypatch.setattr(estate_router, "resolve_route", route)
    monkeypatch.setattr(estate_router, "provider_allows_dispatch", lambda provider, **kwargs: {
        "allowed": provider == "glm", "state": "ok" if provider == "glm" else "quota_exhausted"})
    calls = []
    monkeypatch.setattr(estate_router, "run_task", lambda task: (
        calls.append(task), read_result(usage={"paid_calls": 1, "tool_calls": 1}))[1])
    result = rt.advance(db, activate(db, scope))
    if alternate_model == "glm-flash":
        assert len(calls) == 1
        assert calls[0]["routing"]["paid_provider"] == "glm"
    else:
        assert calls == []
        assert result["state"] == "paused"
        assert result["counters"]["paid_calls"] == 0
        assert db.query(EstateExecution).count() == 0


def test_observer_without_activation_is_inert(db, monkeypatch):
    monkeypatch.setattr(rt, "advance", fail_dispatch)
    monkeypatch.setattr(estate_router, "reconcile_stale_estate_executions", fail_dispatch)
    assert rt.lifecycle_tick() is None


def test_lifecycle_reconciles_before_advancing_and_cancels(db, monkeypatch):
    run_id = activate(db)
    calls = []
    monkeypatch.setattr(estate_router, "reconcile_stale_estate_executions", lambda *a: calls.append("reconcile"))
    monkeypatch.setattr(rt, "advance", lambda db, rid: calls.append(rid))
    rt.lifecycle_tick()
    assert calls == ["reconcile", run_id]

    async def exercise():
        reached = asyncio.Event()

        async def tick(func):
            reached.set()

        monkeypatch.setattr(rt.asyncio, "to_thread", tick)
        task = asyncio.create_task(rt.lazy_usage_lifecycle_loop())
        await reached.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(exercise())


def client(scopes, owner="operator"):
    app = FastAPI()

    @app.middleware("http")
    async def auth(request: Request, call_next):
        request.state.api_token = True
        request.state.api_token_scopes = scopes
        request.state.api_token_owner = owner
        return await call_next(request)

    app.include_router(setup_lazy_usage_routes())
    return TestClient(app)


@pytest.mark.parametrize("action", ["start", "stop", "pause", "resume"])
def test_api_read_scope_cannot_control_runs(db, action):
    response = client(["estate:read"]).post("/api/lazy-usage/" + action,
                                           json={} if action == "start" else {"run_id": "any"})
    assert response.status_code == 403
    assert not db.query(LazyUsageRun).count()


def test_api_start_conflict_status_history_and_controls(db):
    writer = client(["estate:execute"])
    response = writer.post("/api/lazy-usage/start", json={"budget_overrides": {"max_paid_calls": 99}})
    assert response.status_code == 200
    run = response.json()
    assert run["budgets"]["max_paid_calls"] == 12
    assert writer.post("/api/lazy-usage/start", json={}).status_code == 409
    reader = client(["estate:read"])
    assert reader.get("/api/lazy-usage/status").json()["id"] == run["id"]
    assert reader.get("/api/lazy-usage/status", params={"run_id": run["id"]}).json()["id"] == run["id"]
    assert reader.get("/api/lazy-usage/status", params={"run_id": "missing"}).status_code == 404
    assert client(["estate:read"], "other").get(
        "/api/lazy-usage/status", params={"run_id": run["id"]}).status_code == 403
    assert len(reader.get("/api/lazy-usage/history").json()["runs"]) == 1
    for action, state in (("pause", "paused"), ("resume", "running"), ("stop", "stopped")):
        response = writer.post("/api/lazy-usage/" + action, json={"run_id": run["id"]})
        assert response.status_code == 200 and response.json()["state"] == state
        assert set(response.json()) >= {"counters", "budgets", "checkpoint", "owed_reviews"}
    assert client(["estate:read"], "other").get("/api/lazy-usage/history").json() == {"runs": []}
    assert client(["estate:execute"], "other").post("/api/lazy-usage/stop", json={"run_id": run["id"]}).status_code == 403
    assert client(["chat"]).get("/api/lazy-usage/status").status_code == 403


def test_api_rejects_unauthenticated_request_and_boolean_budgets(db, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("AUTH_ENABLED", "true")
    app = FastAPI()
    app.state.auth_manager = SimpleNamespace(is_configured=True)
    app.include_router(setup_lazy_usage_routes())
    with TestClient(app) as unauthenticated:
        assert unauthenticated.get("/api/lazy-usage/status").status_code == 401
    assert client(["estate:execute"]).post("/api/lazy-usage/start", json={
        "budget_overrides": {"max_paid_calls": True}}).status_code == 422


def _edit_wip_card(path, **changes):
    import yaml

    meta, body = rt.portfolio.split_card(path.read_text())
    path.write_text("---\n" + yaml.safe_dump({**meta, **changes}) + "---\n" + body)


def _wip_card_path(task):
    repo, bucket, filename = rt.portfolio.parse_ref(task["ref"])
    return rt.refresh_frontier([repo])["roots"][repo] / rt.portfolio.LAYOUT[repo][0] / bucket / filename


def _finish_wip_card(task, records, **changes):
    path = _wip_card_path(task)
    done = path.parent.parent / "done" / path.name
    done.parent.mkdir(exist_ok=True)
    path.rename(done)
    records.remove(task)
    _edit_wip_card(done, status="done", **changes)
    return done


def _start_parallel(db, **overrides):
    return rt.activate_run(db, "operator", ["odysseus", "obsidian-phd"], overrides,
                           max_active_work_items_per_operator=2, max_concurrent_executions=2)["id"]


@pytest.fixture
def parallel_frontier(frontier, monkeypatch):
    monkeypatch.setattr(estate_router, "owns_advisory_on_lab", lambda host: host == LAB)
    monkeypatch.setattr(rt, "_usage_block", lambda *_: None)
    monkeypatch.setattr(estate_router, "resolve_route", lambda *args, **kwargs: {
        "route": {"host": LAB, "executor": "none", "model_alias": "code-strong"},
        "hosts_checked": [{"host_id": LAB, "qualified_executors": ["codex", "codex-write", "claude", "glm-flash"]}],
    })
    return frontier


def test_parallel_requires_explicit_owner_and_wip_cap(db, frontier):
    start = "/api/lazy-usage/start"
    request = {"max_concurrent_executions": 2}
    assert client(["estate:execute"], "api-token").post(start, json=request).status_code == 403
    owner = client(["estate:execute"])
    assert owner.post(start, json=request).status_code == 409
    assert owner.post(start, json={"max_concurrent_executions": 3}).status_code == 422
    response = owner.post(start, json={**request, "max_active_work_items_per_operator": 2})
    assert response.status_code == 200
    status = client(["estate:read"]).get("/api/lazy-usage/status").json()
    assert status["max_concurrent_executions"] == status["wip"]["cap"] == 2
    assert status["in_flight_execution_ids"] == []


@pytest.mark.skipif(sys.platform != "linux", reason="Linux advisory ownership")
@pytest.mark.parametrize("slots", [1, 2])
def test_parallel_canary_overlaps_owned_advisories_and_settles_both(
        db, parallel_frontier, monkeypatch, slots, record_property):
    add, _ = parallel_frontier
    first = add("first", repo="obsidian-phd", executor="claude_subscription")
    second = add("second")
    third = add("third")
    ready, release = ([threading.Event(), threading.Event()] for _ in range(2))
    intervals, execution_ids = {}, {}

    def dispatch(task):
        index = int(task["repo"] == "odysseus")
        advisory = task["_advisory_dispatch"]
        execution_ids[index] = advisory.execution_id
        if slots == 2:
            assert task["placement"] == {"requested_host": LAB}
            assert task["routing"]["paid_provider"] == ("claude" if index == 0 else "codex")
        claim = (advisory.execution_id, advisory.start(LAB))
        program = "import sys; print('started', flush=True); sys.stdin.readline()"
        with estate_router._spawn_advisory_backend(
            [sys.executable, "-c", program], claim=claim, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, start_new_session=True,
        ) as process:
            assert process.stdout.readline().strip() == "started"
            start = time.monotonic()
            ready[index].set()
            try:
                assert release[index].wait(10)
            finally:
                process.communicate(input="\n", timeout=5)
            intervals[index] = (start, time.monotonic())
        advisory.acknowledged = True
        if index == 0:
            return read_result()
        return {"ok": False, "executed": False, "execution": {"error": "fixture refusal"}}

    monkeypatch.setattr(estate_router, "run_task", dispatch)
    run_id = rt.activate_run(db, "operator", ["obsidian-phd", "odysseus"], {"max_paid_calls": 3},
                             max_active_work_items_per_operator=2, max_concurrent_executions=slots)["id"]

    def advance():
        with cdb.SessionLocal() as other:
            return rt.advance(other, run_id)

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            first_tick = workers.submit(advance)
            try:
                assert ready[0].wait(5)
                if slots == 1:
                    assert advance()["in_flight_execution_ids"] == [execution_ids[0]]
                    release[0].set()
                    first_tick.result(8)
                second_tick = workers.submit(advance)
                assert ready[1].wait(5)
                occupied = advance()
                assert set(occupied["in_flight_execution_ids"]) == (
                    set(execution_ids.values()) if slots == 2 else {execution_ids[1]})
                assert occupied["usage"]["dispatches"] == 2
                assert rt.wip_status(db, "operator")["active_items"] == 2
                if slots == 2:
                    release[1].set()
                    second_tick.result(8)
                    # A failed sibling leaves the successful live sibling
                    # alone, and a free worker cannot open a third card.
                    waiting = advance()
                    assert waiting["in_flight_execution_ids"] == [execution_ids[0]]
                    assert waiting["checkpoint"]["skipped"][third["ref"]] == "max_active_work_items_per_operator"
            finally:
                for event in release:
                    event.set()
    finally:
        for event in release:
            event.set()

    db.expire_all()
    settled = advance()
    assert not settled["in_flight_execution_ids"]
    assert settled["usage"]["dispatches"] == 2
    assert settled["usage"]["tokens_assumed"] == 2 * rt.UNMEASURED_TOKEN_ESTIMATE
    assert settled["checkpoint"]["ledger"][first["ref"]]["outcome"] == "advisory_complete"
    assert settled["checkpoint"]["ledger"][second["ref"]]["outcome"] == "failed"
    assert len(set(execution_ids.values())) == 2
    assert (intervals[1][0] < intervals[0][1]) == (slots == 2)
    record_property("child_intervals_seconds", json.dumps([
        {"execution_id": execution_ids[index], "start": round(start - intervals[0][0], 6),
         "end": round(end - intervals[0][0], 6)}
        for index, (start, end) in sorted(intervals.items())
    ]))
    if slots == 2:
        assert db.query(LazyUsageChild).filter(LazyUsageChild.settled_at.isnot(None)).count() == 2


@pytest.mark.parametrize("reason", ["advisory_ownership_unavailable", "provider_pool_in_flight",
                                  "dependency_in_flight", "host_capacity_in_flight", "max_tokens_reserved",
                                  "provider_usage_window", "claude_advisory_requires_self_contained_input"])
def test_parallel_denies_ineligible_second_slot(db, parallel_frontier, monkeypatch, reason):
    add, _ = parallel_frontier
    add("first", repo="obsidian-phd", executor="claude_subscription")
    use_claude = reason in {"provider_pool_in_flight", "claude_advisory_requires_self_contained_input"}
    second = add("second", executor="claude_subscription" if use_claude else "codex",
                 depends_on=["first"] if reason == "dependency_in_flight" else [],
                 requires_gpu=reason == "host_capacity_in_flight",
                 inputs=["fixture.txt"] if reason == "claude_advisory_requires_self_contained_input" else [])
    execution_ids = []

    def lose_response(db, run, execution_id, task, provider, dispatch):
        execution_ids.append(execution_id)
        raise OSError("simulated crash after durable reservation")

    monkeypatch.setattr(rt, "_dispatch_advisory", lose_response)
    run_id = _start_parallel(db, **({"max_tokens": 2 * rt.UNMEASURED_TOKEN_ESTIMATE - 1}
                                    if reason == "max_tokens_reserved" else {}))
    admitted, = rt.advance(db, run_id)["in_flight_execution_ids"]
    if reason == "advisory_ownership_unavailable":
        monkeypatch.setattr(estate_router, "owns_advisory_on_lab", lambda host: False)
    if reason == "provider_usage_window":
        monkeypatch.setattr(rt, "_usage_block", lambda provider, write: (
            {"why": "fixture provider-stated weekly limit"} if provider == "codex" else None))
    with cdb.SessionLocal() as restarted:
        view = rt.advance(restarted, run_id)
        assert view["checkpoint"]["skipped"][second["ref"]] == reason
        assert view["in_flight_execution_ids"] == execution_ids == [admitted]
        assert view["usage"]["dispatches"] == 1
        assert rt.stop_run(restarted, run_id, "operator")["state"] == "stopped"


@pytest.mark.parametrize("control", ["pause_run", "stop_run", "deadline"])
def test_parallel_restart_fences_both_pending_children_without_paid_replay(db, parallel_frontier, monkeypatch, control):
    add, _ = parallel_frontier
    add("first", repo="obsidian-phd", executor="claude_subscription")
    add("second")
    add("third")
    calls = []

    def lose_response(task):
        calls.append(task["_advisory_dispatch"].execution_id)
        raise OSError("controller lost response before the provider boundary")

    monkeypatch.setattr(estate_router, "run_task", lose_response)
    run_id = _start_parallel(db, max_paid_calls=2, max_seconds=600)
    rt.advance(db, run_id)
    occupied = rt.advance(db, run_id)
    assert occupied["in_flight_execution_ids"] == calls
    assert len(set(calls)) == 2
    with cdb.SessionLocal() as restarted:
        monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
        assert rt.advance(restarted, run_id)["in_flight_execution_ids"] == calls
        if control == "deadline":
            restarted.get(LazyUsageRun, run_id).started_at = utcnow_naive() - timedelta(seconds=601)
            restarted.commit()
            view = rt.advance(restarted, run_id)
            assert view["state"] == "budget_exhausted" and view["terminal_reason"] == "max_seconds"
        else:
            view = getattr(rt, control)(restarted, run_id, "operator")
        if control == "pause_run":
            assert view["state"] == "paused"
            view = rt.advance(restarted, run_id)
        elif control == "stop_run":
            assert view["state"] == "stopped"
        assert view["in_flight_execution_ids"] == []
        assert view["usage"]["dispatches"] == 2
        assert all(row.lifecycle_state == "interrupted"
                   and json.loads(row.advisory_ownership_json)["state"] == "not_launched"
                   for row in restarted.query(EstateExecution).all())
        for execution_id in calls:
            with pytest.raises(RuntimeError, match="execution id already used"):
                estate_router.AdvisoryDispatch(execution_id).start(LAB)


def test_parallel_late_child_usage_fences_continuation_and_is_charged_once(db, parallel_frontier, monkeypatch):
    add, _ = parallel_frontier
    add("first", repo="obsidian-phd", executor="claude_subscription")
    add("second")

    def lose_response(task):
        raise OSError("fixture lost response")

    monkeypatch.setattr(estate_router, "run_task", lose_response)
    run_id = _start_parallel(db, max_paid_calls=6)
    rt.advance(db, run_id)
    execution_ids = rt.advance(db, run_id)["in_flight_execution_ids"]
    assert len(execution_ids) == 2
    for execution_id in execution_ids:
        # Simulate the ownership reconciler proving quiescence without a result.
        row = db.get(EstateExecution, execution_id)
        row.lifecycle_state = "interrupted"
        row.finished_at = utcnow_naive()
    db.commit()

    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    with cdb.SessionLocal() as restarted:
        view = rt.advance(restarted, run_id)
        assert set(view["checkpoint"]["usage_accounting_pending_ids"]) == set(execution_ids)
        assert view["in_flight_execution_ids"] == []
        assert view["usage"]["dispatches"] == 2
        for execution_id, paid_calls in zip(execution_ids, (2, 3), strict=True):
            restarted.get(EstateExecution, execution_id).result_json = json.dumps(
                {"usage": {"paid_calls": paid_calls, "tool_calls": paid_calls}})
        restarted.commit()
        for _ in range(2):
            view = rt.advance(restarted, run_id)
            assert view["checkpoint"]["usage_accounting_pending_ids"] == []
            assert view["usage"]["dispatches"] == 5
            assert view["usage"]["tokens_assumed"] == 2 * rt.UNMEASURED_TOKEN_ESTIMATE


def test_parallel_writer_and_owned_reader_stop_through_their_own_fences(db, parallel_frontier, monkeypatch):
    add, _ = parallel_frontier
    reader_card = add("a-reader", repo="obsidian-phd", executor="claude_subscription")
    same_repo = add("b-conflict", write=True, repo="obsidian-phd")
    add("writer", write=True)
    worker = write_setup(db, monkeypatch)

    def lose_response(task):
        raise OSError("read dispatch response lost")

    monkeypatch.setattr(estate_router, "run_task", lose_response)
    run_id = _start_parallel(db, max_paid_calls=2)
    reader, = rt.advance(db, run_id)["in_flight_execution_ids"]
    occupied = rt.advance(db, run_id)
    assert occupied["checkpoint"]["skipped"][same_repo["ref"]] == "repo_execution_conflict"
    assert occupied["checkpoint"]["skipped"][reader_card["ref"]] == "task_in_flight"
    assert occupied["in_flight_execution_ids"][0] == reader
    writer = occupied["in_flight_execution_ids"][1]
    assert worker.verbs().count("start") == 1

    def cancel(host, verb, payload, *, deadline_s):
        assert payload["execution_id"] == writer
        if verb == "status":
            assert payload["fence"] is True
            return {"result": worker._view(writer)}
        assert verb == "cancel"
        worker.set_state(writer, "failed", result={"ok": False, "error": "execution cancelled"})
        lane._apply_view(writer, worker._view(writer))
        return {"result": {"killed": True}}

    monkeypatch.setattr(rt, "call_worker", cancel)
    stopped = rt.stop_run(db, run_id, "operator")
    assert stopped["state"] == "stopped"
    assert stopped["in_flight_execution_ids"] == []
    assert db.get(EstateExecution, reader).lifecycle_state == "interrupted"
    assert db.get(EstateExecution, writer).lifecycle_state == "failed"
    assert db.query(ParkLease).one().status == "active"
    assert stopped["checkpoint"]["lease_release_debt"]


@pytest.mark.asyncio
async def test_parallel_lifecycle_advances_second_slot_during_first_router_call(db, parallel_frontier, monkeypatch):
    add, _ = parallel_frontier
    add("first", repo="obsidian-phd", executor="claude_subscription")
    add("second")
    for function in ("_schedule_pr_sweep", "_observe_merge_evaluation", "_refresh_usage",
                     "_offer_owner_decisions", "_offer_owner_alerts", "_offer_owner_inbox"):
        monkeypatch.setattr(rt, function, lambda *args: None)
    loop = asyncio.get_running_loop()
    second_entered = asyncio.Event()
    release_first = threading.Event()

    def dispatch(task):
        if task["repo"] == "obsidian-phd":
            assert release_first.wait(10)
        else:
            loop.call_soon_threadsafe(second_entered.set)
        return read_result()

    monkeypatch.setattr(estate_router, "run_task", dispatch)
    run_id = _start_parallel(db, max_paid_calls=2)
    lifecycle = asyncio.create_task(rt.lazy_usage_lifecycle_loop())
    try:
        await asyncio.wait_for(second_entered.wait(), 8)
        db.expire_all()
        assert db.get(LazyUsageRun, run_id).counters["paid_calls"] == 2
    finally:
        release_first.set()
        lifecycle.cancel()
        with pytest.raises(asyncio.CancelledError):
            await lifecycle
    deadline = loop.time() + 5
    while loop.time() < deadline:
        db.expire_all()
        if not rt._pending(db.get(LazyUsageRun, run_id)):
            break
        await asyncio.sleep(0.02)
    assert db.query(LazyUsageChild).filter(LazyUsageChild.settled_at.isnot(None)).count() == 2


@pytest.mark.parametrize("write", [False, True])
def test_inherited_wip_without_revision_releases_only_with_exact_acceptance(db, frontier, write):
    add, records = frontier
    task = add("inherited", write=write, requires_deployment=write)
    old = db.get(LazyUsageRun, activate(db))
    execution_id = "inherited-delivery"
    rt._checkpoint(old, owed_reviews=[{"task_ref": task["ref"], "task_id": "inherited",
                                     "gate": "owner_acceptance", "execution_id": execution_id}])
    head, merge = "a" * 40, "b" * 40
    db.add(EstateExecution(id=execution_id, objective=task["ref"], executor="codex-write" if write else "lazyusage-advisory",
                           provider="codex", host_id=LAB, repo_id="odysseus", lifecycle_state="succeeded",
                           worktree_resolution="finalized" if write else "legacy_closed",
                           result_json=json.dumps(read_result()),
                           finalization_json=json.dumps({"committed": True, "commit_sha": head}) if write else None))
    db.commit()
    rt.stop_run(db, old.id, "operator")
    run = db.get(LazyUsageRun, rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"])
    item = db.query(cdb.LazyUsageWorkItem).one()
    assert item.revision == "" and item.execution_id == execution_id
    evidence = {"ref": "Owner acceptance", "execution_id": execution_id}
    done = _finish_wip_card(task, records, acceptance_evidence=[{**evidence, "execution_id": "another"}])

    def active():
        rt._reconcile_wip(db, run, rt.refresh_frontier(["odysseus"]))
        return rt.wip_status(db, "operator")["active_items"]

    assert active() == 1
    if write:
        _edit_wip_card(done, acceptance_evidence=[evidence])
        assert active() == 1
        evidence.update(commit_sha=head, merge_sha=merge)
        _edit_wip_card(done, acceptance_evidence=[evidence])
        assert active() == 1
        evidence.update(deployed_sha=merge, deployment_ref="Lab deploy")
        _edit_wip_card(done, acceptance_evidence=[{**evidence, "commit_sha": merge}])
        assert active() == 1
    _edit_wip_card(done, acceptance_evidence=[evidence])
    assert active() == 0


@pytest.mark.parametrize("cap", [None, 2])
def test_wip_owner_cap_and_status_across_activations(db, frontier, monkeypatch, cap):
    from src import provider_usage

    add, _ = frontier
    for name in ("a", "b", "c"):
        add(name, write=bool(cap and name == "c"))
    now = datetime.now(timezone.utc)
    reading = {"source": provider_usage.LIVE_SOURCE, "confidence": "provider-stated",
               "windows": [{"window_minutes": 300, "used_percent": 80,
                            "resets_at": (now + timedelta(seconds=30)).isoformat()}]}
    monkeypatch.setattr(provider_usage, "codex_windows_cached", lambda: reading)
    assert provider_usage.dispatch_block("codex", write=True, now=now.timestamp()) is None
    monkeypatch.setattr(estate_router, "run_task", lambda task: read_result())
    monkeypatch.setattr(park_lease_ops, "park_with_worktree", fail_dispatch)
    assert client(["estate:execute"], None).post(
        "/api/lazy-usage/start", json={"max_active_work_items_per_operator": 2}).status_code == 403
    writer = client(["estate:execute"])
    reader = client(["estate:read"])
    response = writer.post("/api/lazy-usage/start", json={"max_active_work_items_per_operator": cap})
    assert response.status_code == 200
    run_id = response.json()["id"]
    for _ in range(3):
        rt.advance(db, run_id)
    status = reader.get("/api/lazy-usage/status").json()
    assert status["usage"]["dispatches"] == (cap or 3)
    assert status["wip"]["active_items"] == (cap or 3)
    assert status["wip"]["cap"] == cap
    denials = status["wip"]["denial_reasons"]
    if cap:
        assert set(denials) == {"odysseus:ready/c.md"}
        denial = denials["odysseus:ready/c.md"]
        assert denial["reason"] == "max_active_work_items_per_operator"
        assert denial["run_id"] == run_id
        assert now <= datetime.fromisoformat(denial["at"]).replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc)
        assert status["checkpoint"]["in_flight_execution_id"] is None
        assert {item["stage"] for item in status["wip"]["items"]} == {"owner_acceptance"}
        rt.stop_run(db, run_id, "operator")
        with cdb.SessionLocal() as restarted:
            new_id = activate(restarted)
            assert rt.advance(restarted, new_id)["usage"]["dispatches"] == 0
            rt.stop_run(restarted, new_id, "operator")
        other = client(["estate:execute"], "another")
        other_id = other.post("/api/lazy-usage/start", json={}).json()["id"]
        rt.advance(db, other_id)
        assert other.get("/api/lazy-usage/status").json()["wip"]["active_items"] == 1
        assert other.get("/api/lazy-usage/status").json()["wip"]["cap"] is None
        assert reader.get("/api/lazy-usage/status").json()["wip"]["active_items"] == 2
        assert reader.get("/api/lazy-usage/status", params={"run_id": run_id}).json()["wip"]["denial_reasons"] == {}
    else:
        assert denials == {}


def test_wip_reservation_serializes_clients_and_preserves_card_identity(db, frontier):
    run_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    barrier = threading.Barrier(2)
    outcomes = []
    snapshot = rt.refresh_frontier(["odysseus"])

    def reserve(task_id):
        with cdb.get_db_session() as session:
            run = session.get(LazyUsageRun, run_id)
            barrier.wait(timeout=5)
            outcomes.append(rt._reserve_wip(session, run, {"ref": f"odysseus:ready/{task_id}.md"},
                                           {"task_id": task_id}, "first-revision", snapshot))

    threads = [threading.Thread(target=reserve, args=(task_id,)) for task_id in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
        assert not thread.is_alive()
    admitted, = [key for key, denial in outcomes if not denial]
    assert [denial for _, denial in outcomes if denial] == ["max_active_work_items_per_operator"]
    task_id = admitted[1]
    run = db.get(LazyUsageRun, run_id)
    moved = {"ref": "odysseus:blocked/moved.md"}
    assert rt._reserve_wip(db, run, moved, {"task_id": task_id.upper()},
                           "another-revision", snapshot) == (admitted, None)
    db.commit()
    assert rt._reserve_wip(db, run, {"ref": "misumi:review/moved.md"}, {"task_id": task_id},
                           "another-repo", snapshot) == (None, "max_active_work_items_per_operator")
    db.commit()
    assert db.query(cdb.LazyUsageWorkItem).one().task_ref == moved["ref"]


def test_wip_opt_in_grandfathers_open_legacy_attempts(db, frontier):
    add, _ = frontier
    old_id = activate(db)
    old = db.get(LazyUsageRun, old_id)
    ledger = {add("a")["ref"]: {"revision": "a", "execution_id": "a", "outcome": "unverified"}}
    attempted = {add("b")["ref"]: "b"}
    rt._checkpoint(old, ledger=ledger, attempted=attempted)
    db.commit()
    rt.stop_run(db, old_id, "operator")
    new_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    status = rt.wip_status(db, "operator")
    assert (status["active_items"], status["cap"]) == (2, 1)
    assert {item["task_id"]: item["execution_id"] for item in status["items"]} == {"a": "a", "b": None}
    run = db.get(LazyUsageRun, new_id)
    assert rt._reserve_wip(db, run, add("c"), {"task_id": "c"}, "new",
                           rt.refresh_frontier(["odysseus"])) == (None, "max_active_work_items_per_operator")


def test_wip_opt_in_inherits_aged_out_review_debt_at_cap(db, frontier, monkeypatch):
    add, _ = frontier
    old = db.get(LazyUsageRun, activate(db))
    aged, handoff, new = (add(name) for name in ("a-debt", "b-handoff", "c-new"))
    monkeypatch.setattr(rt, "LEDGER_MAX", 1)
    rt._ledger_put(old, aged["ref"], "old-revision", "implementation", "unverified", "old-execution")
    rt._checkpoint(old, owed_reviews=[{"task_ref": aged["ref"], "task_id": "a-debt",
                                     "gate": "verification", "evidence_gap": True}])
    rt._ledger_put(old, handoff["ref"], "handoff-revision", "protected_handoff", "protected_handoff")
    _edit_wip_card(_wip_card_path(handoff), executor="human")
    assert aged["ref"] not in old.checkpoint["ledger"]
    db.commit()
    rt.stop_run(db, old.id, "operator")

    run_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    monkeypatch.setattr(estate_router, "run_task", fail_dispatch)
    advanced = rt.advance(db, run_id)
    assert advanced["usage"]["dispatches"] == 0
    status = rt.wip_status(db, "operator", db.get(LazyUsageRun, run_id))
    assert status["active_items"] == status["cap"] == 1
    assert [(item["task_ref"], item["execution_id"]) for item in status["items"]] == [(aged["ref"], None)]
    assert status["denial_reasons"][new["ref"]]["reason"] == "max_active_work_items_per_operator"
    _edit_wip_card(_wip_card_path(aged), protected_gate="people-consent")
    response = client(["estate:execute"]).post(
        "/api/lazy-usage/wip/park", json={"task_ref": aged["ref"], "evidence": "consent request filed",
                                         "next_step": "Resume after consent"})
    assert response.status_code == 409 and "unsettled" in response.json()["detail"]


@pytest.mark.parametrize("history", ["ledger", "debt", "id_only_debt", "id_only_open_match"])
def test_wip_opt_in_fails_closed_on_unresolved_history(db, frontier, history):
    old = db.get(LazyUsageRun, activate(db))
    ref = "odysseus:ready/missing.md"
    if history == "id_only_open_match":
        frontier[0]("missing")
    if history == "ledger":
        rt._checkpoint(old, ledger={ref: {"revision": "old"}})
    else:
        debt = {"task_ref": ref} if history == "debt" else {"task_id": "missing"}
        rt._checkpoint(old, owed_reviews=[debt])
    db.commit()
    rt.stop_run(db, old.id, "operator")
    response = client(["estate:execute"]).post(
        "/api/lazy-usage/start", json={"max_active_work_items_per_operator": 1})
    assert response.status_code == 409
    assert "could not resolve" in response.json()["detail"]
    status = rt.wip_status(db, "operator")
    assert status["active_items"] == 0 and status["cap"] is None
    assert db.query(LazyUsageRun).count() == 1


def test_wip_terminal_card_with_legacy_acceptance_keeps_slot(db, frontier):
    add, records = frontier
    task = add("a")
    run_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    run = db.get(LazyUsageRun, run_id)
    snapshot = rt.refresh_frontier(["odysseus"])
    meta, body = rt._contract(snapshot, task)
    rt._reserve_wip(db, run, task, meta, rt.card_revision(meta, body), snapshot)
    db.commit()
    _finish_wip_card(task, records, acceptance_evidence=["Legacy owner acceptance"])

    rt._reconcile_wip(db, run, rt.refresh_frontier(["odysseus"]))
    status = client(["estate:read"]).get("/api/lazy-usage/status").json()["wip"]
    assert status["active_items"] == 1
    assert status["items"][0]["stage"] == "legacy_acceptance"


@pytest.mark.parametrize("requires_deployment", [True, False])
def test_wip_releases_only_on_exact_verified_and_shipped_delivery(db, frontier, monkeypatch, requires_deployment):
    add, records = frontier
    task = add("a", write=True, verification_route="V3_INDEPENDENT_MODEL_ADJUDICATION",
               requires_deployment=requires_deployment)
    new_task = add("b")
    run_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    run = db.get(LazyUsageRun, run_id)
    snapshot = rt.refresh_frontier(["odysseus"])
    meta, body = rt._contract(snapshot, task)
    revision = rt.card_revision(meta, body)
    key, _ = rt._reserve_wip(db, run, task, meta, revision, snapshot)
    rt._checkpoint(run, wip_item=key, dispatch_write=True)
    db.commit()
    rt._bind_wip_execution(db, run, meta, revision, "delivery")
    head, merge_sha = "a" * 40, "b" * 40
    db.add(EstateExecution(id="delivery", objective=task["ref"], executor="codex-write",
                           provider="codex", host_id=LAB, repo_id="odysseus", lifecycle_state="succeeded",
                           worktree_resolution="finalized", result_json=json.dumps({"ok": True}),
                           finalization_json=json.dumps({"committed": True, "commit_sha": head})))
    db.commit()
    evidence = {"ref": "owner shipment record", "execution_id": "delivery", "task_revision": revision,
                "commit_sha": head}
    done = _finish_wip_card(task, records, acceptance_evidence=[evidence])

    def stage(**changes):
        _edit_wip_card(done, **changes)
        rt._reconcile_wip(db, run, rt.refresh_frontier(["odysseus"]))
        return rt.wip_status(db, "operator")["items"][0]["stage"]

    assert stage() == "verification"
    review = {"verdict": "approve", "reviewer_provider": "claude-opus-5-5", "commit_sha": head}
    check = {"result": "pass", "commit_sha": head, "ref": "CI", "verified_by": "fixture"}
    assert stage(verification_evidence=[check], review_evidence=[{**review, "commit_sha": merge_sha}]) == "independent_review"
    assert stage(review_evidence=[{**review, "verdict": "reject"}]) == "independent_review"
    assert stage(review_evidence=[review], acceptance_evidence=[{**evidence, "task_revision": "stale"}]) == "owner_acceptance"
    assert stage(acceptance_evidence=[{**evidence, "commit_sha": merge_sha}]) == "owner_acceptance"
    assert stage(acceptance_evidence=[evidence]) == "merge"
    assert stage(acceptance_evidence=[{**evidence, "merge_sha": merge_sha, "deployment": "not_required"}]) == "deployment"
    partial = {**evidence, "merge_sha": merge_sha, "deployment": "not_required"}
    assert stage(acceptance_evidence=[partial, evidence]) == "deployment"
    if requires_deployment:
        assert stage(acceptance_evidence=[{**evidence, "merge_sha": merge_sha, "deployment": "not_required",
                                           "deployment_ref": "owner disposition"}]) == "deployment"
        shipment = {"deployed_sha": merge_sha, "deployment_ref": "smoke"}
    else:
        shipment = {"deployment": "not_required", "deployment_ref": "owner disposition"}
    _edit_wip_card(done, acceptance_evidence=[partial, {**evidence, "merge_sha": merge_sha, **shipment}])
    monkeypatch.setattr(estate_router, "run_task", lambda task: read_result())
    monkeypatch.setattr(rt, "_usage_block", lambda *args: None)
    assert rt.advance(db, run_id)["checkpoint"]["task_ref"] == new_task["ref"]
    assert db.get(cdb.LazyUsageWorkItem, ("operator", "odysseus", "a")).state == "complete"


def test_wip_parked_card_survives_restart_and_readmits_first_within_cap(db, frontier, monkeypatch):
    add, records = frontier
    first = add("z-park")
    monkeypatch.setattr(estate_router, "run_task", lambda task: read_result())
    monkeypatch.setattr(rt, "_usage_block", lambda *args: None)
    writer = client(["estate:execute"])
    run_id = writer.post("/api/lazy-usage/start", json={"max_active_work_items_per_operator": 1}).json()["id"]
    rt.advance(db, run_id)
    request = {"task_ref": first["ref"], "evidence": "owner consent request filed", "next_step": "Resume after consent"}
    path = "/api/lazy-usage/wip/park"
    assert client(["estate:read"]).post(path, json=request).status_code == 403
    _edit_wip_card(_wip_card_path(first), protected_gate="quota-reset")
    assert writer.post(path, json=request).status_code == 409
    _edit_wip_card(_wip_card_path(first), protected_gate="people-consent")
    assert client(["estate:execute"], "another").post(path, json=request).status_code == 409
    assert writer.post(path, json=request).status_code == 200
    second = add("a-current")
    restart_engine = create_engine(db.get_bind().url)
    restart_factory = sessionmaker(bind=restart_engine, autoflush=False)
    try:
        with restart_factory() as restarted:
            assert rt.advance(restarted, run_id)["checkpoint"]["task_ref"] == second["ref"]
    finally:
        restart_engine.dispose()
    status = writer.get("/api/lazy-usage/status").json()["wip"]
    assert status["active_items"] == status["parked_unfinished"] == 1
    parked = next(item["parking"] for item in status["items"] if item["state"] == "parked")
    assert (parked["blocker"], parked["owner"], parked["evidence"], parked["next_step"]) == (
        "people-consent", "operator", request["evidence"], request["next_step"])
    assert parked["recheck_trigger"]
    _edit_wip_card(_wip_card_path(first), protected_gate=None, title="Consent recorded")
    add("b-new")
    paused = rt.advance(db, run_id)
    assert paused["checkpoint"]["wip_denials"][first["ref"]]["reason"] == "max_active_work_items_per_operator"
    item = db.get(cdb.LazyUsageWorkItem, ("operator", "odysseus", "a-current"))
    _finish_wip_card(second, records, acceptance_evidence=[
        {"ref": "accepted advisory result", "task_revision": item.revision, "execution_id": item.execution_id}])
    rt._reconcile_wip(db, db.get(LazyUsageRun, run_id), rt.refresh_frontier(["odysseus"]))
    below_cap = writer.get("/api/lazy-usage/status").json()
    assert below_cap["wip"]["active_items"] == 0
    assert below_cap["wip"]["denial_reasons"] == below_cap["checkpoint"]["wip_denials"] == {}
    rt.resume_run(db, run_id, "operator")
    assert rt.advance(db, run_id)["checkpoint"]["task_ref"] == first["ref"]
    status = writer.get("/api/lazy-usage/status").json()["wip"]
    assert status["active_items"] == 1 and status["parked_unfinished"] == 0 and status["denial_reasons"] == {}


def test_wip_parking_fences_preparation_and_records_third_park_exception(db, frontier):
    add, _ = frontier
    tasks = [add(name, protected_gate="credential") for name in ("a", "b", "c")]
    run_id = rt.activate_run(db, "operator", max_active_work_items_per_operator=1)["id"]
    run = db.get(LazyUsageRun, run_id)
    snapshot = rt.refresh_frontier(["odysseus"])
    for index, task in enumerate(tasks):
        meta, body = rt._contract(snapshot, task)
        key, _ = rt._reserve_wip(db, run, task, meta, rt.card_revision(meta, body), snapshot)
        db.commit()
        if index == 0:
            rt._checkpoint(run, wip_item=key, phase="preparing")
            db.commit()
            with pytest.raises(rt.RunError, match="unsettled"):
                rt.park_work_item(db, "operator", task["ref"], "evidence", "next step")
            db.rollback()
            rt._checkpoint(run, phase="idle")
            db.commit()
        if index == 2:
            with pytest.raises(rt.RunError, match="operator exception"):
                rt.park_work_item(db, "operator", task["ref"], "evidence", "next step")
            db.rollback()
            status = rt.park_work_item(db, "operator", task["ref"], "evidence", "next step", exception="owner exception")
            assert status["parked_unfinished"] == 3
            row = db.get(cdb.LazyUsageWorkItem, ("operator", "odysseus", "c"))
            assert row.parking_exceptions[0]["rationale"] == "owner exception"
        else:
            rt.park_work_item(db, "operator", task["ref"], "evidence", "next step")


def test_tranche_end_and_sweep_append_c1_result_once_after_restart(db, frontier, monkeypatch):
    from src import merge_evaluation_stage as stage

    add, _ = frontier
    record = add(linked_pr=42)
    run_id = activate(db, max_paid_calls=0)
    ended = rt.advance(db, run_id)
    assert ended["checkpoint"]["merge_evaluation_pending"] == ["tranche:0"]
    calls = []

    def evaluate(scope, cards, policy, *, family, **kwargs):
        calls.append((scope, cards))
        return {"mode": "dry-run", "at": "2026-12-02T12:00:00+00:00",
                "events": [{"repo_id": "odysseus", **rt.merge_evaluator.decision("PARK", "test_missing_evidence")}]}

    monkeypatch.setattr(stage, "evaluate_batch", evaluate)
    monkeypatch.setattr(stage, "_get", lambda *args, **kwargs: [])
    with cdb.SessionLocal() as restarted:
        rt._observe_merge_evaluation(restarted)
        rt._observe_merge_evaluation(restarted)
        assert rt.request_merge_sweep(restarted, run_id, "operator", "test-tick")
        rt._observe_merge_evaluation(restarted)
        rt.request_merge_sweep(restarted, run_id, "operator", "test-tick")
        rt._observe_merge_evaluation(restarted)
        checkpoint = restarted.get(LazyUsageRun, run_id).checkpoint
    assert len(calls) == 2
    assert record["ref"] in calls[0][1]["odysseus"]
    assert set(checkpoint["merge_ledger"]) == {"tranche:0", "sweep:test-tick"}
    assert checkpoint["merge_evaluation_pending"] == []
    assert checkpoint["merge_ledger"]["tranche:0"]["events"][0]["debt"] == {"reason": "test_missing_evidence"}


def test_periodic_sweep_starts_once_respects_pause_and_persists_freshness(db, frontier, monkeypatch):
    from tests.test_pr_visibility import GitHubReads

    github = GitHubReads()
    github.open("odysseus", github.pull("odysseus", 17))
    stage = rt.merge_evaluation_stage
    monkeypatch.setattr(stage, "_get", github)
    # Only the periodic sweep is under test: keep C2's activation evaluation out of the pending queue.
    monkeypatch.setattr(rt.fix_rounds, "REPOS", frozenset())
    monkeypatch.setattr(rt, "_refresh_usage", lambda: None)
    monkeypatch.setattr(rt, "advance", lambda db, run_id: rt.run_dict(db.get(LazyUsageRun, run_id)))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(rt, "utcnow_naive", lambda: now)
    assert rt.lifecycle_tick() is None
    assert github.calls == []

    run_id = activate(db)
    with cdb.SessionLocal() as before_restart:
        rt._schedule_pr_sweep(before_restart)
        pending, = before_restart.get(LazyUsageRun, run_id).checkpoint["merge_evaluation_pending"]
    first = rt.lifecycle_tick()["checkpoint"]
    sweep = first["pr_sweep"]
    assert sweep["stage_id"] == pending
    assert sweep["last_attempt_at"] == sweep["last_success_at"]
    assert sweep["next_due_at"] == (now + timedelta(hours=6)).replace(tzinfo=timezone.utc).isoformat()
    assert first["merge_ledger"][sweep["stage_id"]]["events"][0]["pull_request"] == 17
    assert first["pull_request_ledger"]["odysseus"]["pulls"]["17"]["outcome"] == "delivered-unmerged"
    assert len(github.calls) == 1

    now += timedelta(hours=6) - timedelta(seconds=1)
    assert rt.lifecycle_tick()["checkpoint"]["pr_sweep"] == sweep
    rt.pause_run(db, run_id, "operator")
    now += timedelta(seconds=1)
    assert rt.lifecycle_tick()["checkpoint"]["pr_sweep"] == sweep
    assert len(github.calls) == 1

    rt.resume_run(db, run_id, "operator")
    github.responses.clear()
    second = rt.lifecycle_tick()["checkpoint"]
    assert len(github.calls) == 2
    assert second["pr_sweep"]["stage_id"] != sweep["stage_id"]
    assert second["pr_sweep"]["last_success_at"] == sweep["last_success_at"]
    assert second["pull_request_ledger"]["odysseus"]["error"] == "github_read_unavailable"
    assert set(second["merge_ledger"]) == {sweep["stage_id"], second["pr_sweep"]["stage_id"]}

    now += timedelta(hours=6)
    rt._schedule_pr_sweep(db)
    rt.stop_run(db, run_id, "operator")
    assert rt.lifecycle_tick() is None and len(github.calls) == 2
    db.expire_all()
    assert db.get(LazyUsageRun, run_id).checkpoint["merge_evaluation_pending"] == []


def test_owner_queue_lists_pr_cards_once_without_adding_dispatchable_work(db, tmp_path, monkeypatch):
    from tests.test_merge_evaluator import HEAD
    from tests.test_pr_visibility import GitHubReads, PHD, QUEUE, file

    github = GitHubReads()
    files = []
    for task_id in ("embedded", "canonical", "archived"):
        blob = github.blob(PHD, f"---\ntask_id: {task_id}\nstatus: ready\n---\nBody.")
        files.append(file(f"{QUEUE}/ready/{task_id}.md", sha=blob, status="added"))
    github.open(PHD, github.pull(PHD, 21, files=files))
    github.tree(PHD, HEAD, files)
    monkeypatch.setattr(rt.merge_evaluation_stage, "_get", github)
    root = tmp_path / "phd"
    for bucket, task_id in (("ready", "canonical"), ("done", "archived")):
        folder = root / QUEUE / bucket
        folder.mkdir(parents=True)
        (folder / (task_id + ".md")).write_text(f"---\ntask_id: {task_id}\nstatus: {bucket}\n---\nBody.")
    monkeypatch.setattr(rt.portfolio, "resolve_roots", lambda *a: ({PHD: root}, {}))
    monkeypatch.setattr(rt, "_refresh_usage", lambda: None)
    monkeypatch.setattr(rt, "advance", lambda db, run_id: rt.run_dict(db.get(LazyUsageRun, run_id)))
    run_id = activate(db, (PHD,))
    rt.lifecycle_tick()
    response = client(["estate:read"]).get("/api/lazy-usage/queue")
    assert response.status_code == 200
    queue = response.json()
    assert queue["run_id"] == run_id and queue["counts"][PHD]["ready"] == 2
    assert [row["task_id"] for row in queue["records"]] == ["canonical", "embedded"]
    assert queue["records"][1]["eligible"] == "owner-tap" and queue["records"][1]["pull_request"] == 21
    assert queue["pull_requests"][0]["outcome"] == "delivered-unmerged"
    assert queue["pr_inventory"][PHD]["card_scans_pending"] == 0
    assert [row["task_id"] for row in rt.refresh_frontier([PHD])["records"]] == ["canonical"]
    assert client(["estate:read"], "other").get("/api/lazy-usage/queue").json()["records"] == []
    assert client(["chat"]).get("/api/lazy-usage/queue").status_code == 403

    rt.stop_run(db, run_id, "operator")
    second_run = activate(db, (PHD,))
    startup = client(["estate:read"]).get("/api/lazy-usage/queue").json()
    assert startup["run_id"] == second_run
    assert startup["pr_inventory"][PHD]["error"] == "startup_reconciliation_pending"
    assert startup["records"][1]["inventory_stale"]
    github.open(PHD)
    rt.lifecycle_tick()
    startup = client(["estate:read"]).get("/api/lazy-usage/queue").json()
    assert [row["task_id"] for row in startup["records"]] == ["canonical"]
    assert startup["pull_requests"] == [] and not startup["pr_inventory"][PHD]["stale"]


def _residual_review(frontier, monkeypatch, *, verdict="fix_required", docs=False):
    add, records = frontier
    stage = rt.merge_evaluation_stage
    now = datetime.now(timezone.utc).isoformat()
    source_head = {"sha": "a" * 40}
    residuals = ["Preserve  spaces.\nKeep the exact newline.", "Retain ‘quotes’ verbatim."]
    review_calls = []
    target = "tyecam1/odysseus"
    filename = "automation/review/agent-tasks/item.md" if docs else "src/app.py"
    file = {"filename": filename, "status": "modified", "additions": 1, "deletions": 0,
            "patch": "@@ -1 +1,2 @@\n existing\n+added"}

    def card(review_id, head):
        records.clear()
        source_head["sha"] = head
        return add(write=True, owner_launch=False, author_provider="codex", linked_pr=42,
                   protected_gate_scan={"ref": "checks", "verified_by": "lab", "commit_sha": head,
                                        "checks": dict.fromkeys(rt.merge_evaluator.GATE_CHECKS, False)},
                   verification_evidence=[{"ref": "suite", "verified_by": "lab", "commit_sha": head,
                                           "completed_at": now, "suite_run_id": "suite-1", "result": "pass"}],
                   review_evidence=[{"ref": "review", "commit_sha": head, "completed_at": now,
                                     "reviewer_provider": "gpt-6.2-sol", "review_verdict_id": review_id,
                                     "verdict": "CHANGES_REQUIRED", "residuals": residuals}])

    def pull_source(path, deadline, *, pages=False):
        pull = {"number": 42, "state": "open", "draft": False, "head": dict(source_head),
                "base": {"ref": "dev", "sha": "b" * 40, "repo": {"full_name": target}}, "labels": [],
                "changed_files": 1}
        return [pull] if "state=open" in path else [file] if "/files" in path else pull

    def judge(prompt, *, role, timeout):
        assert role == "opus" and 0 < timeout <= rt.fix_rounds.JUDGE_TIMEOUT
        evidence = json.loads(prompt.split("\n", 1)[1])
        assert evidence["residuals"] == residuals
        review_calls.append(evidence)
        answer = {"head_sha": evidence["head_sha"], "review_verdict_id": evidence["review_verdict_id"],
                  "verdict": verdict}
        return {"output": json.dumps(answer), "ok": True, "executed": True,
                "concrete_model": "claude-opus-5-5", "model_unverified": False,
                "model_attestation": "provider-usage-response", "provider_usage": {"inputTokens": 200}}

    evaluate = stage.evaluate_batch
    monkeypatch.setattr(stage, "evaluate_batch", lambda *a, **kw: evaluate(*a, source=pull_source, **kw))
    monkeypatch.setattr(stage, "_get", pull_source)
    monkeypatch.setattr(rt.estate_router, "execute_claude", judge)
    monkeypatch.setattr(rt.estate_router, "eligible_hosts", lambda repo: [
        {"host_id": LAB, "eligible": True, "qualified_executors": ["claude"]},
    ])
    return card, review_calls, residuals


@pytest.mark.parametrize("owner_hold_during_preflight", [False, True])
def test_fix_round_hook_deduplicates_and_dispatches_from_reviewed_head(db, frontier, monkeypatch,
                                                                    owner_hold_during_preflight):
    from src.routing_evaluator import get_decision_by_id

    card, calls, residuals = _residual_review(frontier, monkeypatch)
    head = "a" * 40
    card("sol-1", head)
    run_id = activate(db)
    rt._observe_merge_evaluation(db)
    rt.request_merge_sweep(db, run_id, "operator", "same-review")
    rt._observe_merge_evaluation(db)
    checkpoint = db.get(LazyUsageRun, run_id).checkpoint
    event = checkpoint["merge_ledger"]["activation"]["events"][0]
    assert event == checkpoint["merge_ledger"]["sweep:same-review"]["events"][0]
    assert event["fix_round"] == 1 and len(calls) == 1
    assert event["review_verdict_id"] == "sol-1" and event["judge_id"]
    assert event["action"] == "FIX" and "publisher_plan" not in event
    row = db.get(cdb.RoutingDecision, event["judge_id"])
    assert row.status == "fix_ready" and rt.fix_rounds.record_data(row)["residuals"] == residuals
    assert get_decision_by_id(row.id)["escalation_reason"] == "residual_fix_required"

    def lease(repo_id, host_id, branch, *, session_id, base_ref):
        assert (repo_id, host_id, session_id, base_ref) == ("odysseus", LAB, run_id, head)
        return {"lease_id": "lease-test", "repo_id": repo_id, "host_id": host_id, "head_sha": head}

    dispatched = []

    def dispatch(objective, *, execution_id, **kwargs):
        assert json.loads(objective.split("list as review evidence", 1)[1].splitlines()[1]) == residuals
        assert event["judge_id"] in objective
        dispatched.append(execution_id)
        return {"execution_id": execution_id}

    monkeypatch.setattr(rt.park_lease_ops, "park_with_worktree", lease)
    monkeypatch.setattr(rt.estate_router, "execute_write_via_worker", dispatch)
    if owner_hold_during_preflight:
        get = rt.merge_evaluation_stage._get

        def preflight(units):
            def owner_hold(path, deadline, *, pages=False):
                result = get(path, deadline, pages=pages)
                return result if pages else {**result, "labels": [{"name": "owner-launch"}]}

            monkeypatch.setattr(rt.merge_evaluation_stage, "_get", owner_hold)
            return {"ok": True}

        monkeypatch.setattr(rt, "delegation_preflight", preflight)

    view = rt.advance(db, run_id)
    if owner_hold_during_preflight:
        assert not dispatched
        assert view["checkpoint"]["skipped"][event["fix_card_ref"]] == "fix_round_evidence_changed_during_preparation"
        assert view["checkpoint"]["lease"] is None
        return
    assert len(dispatched) == 1
    db.refresh(row)
    assert row.status == "fix_dispatched" and rt.fix_rounds.record_data(row)["execution_id"] == dispatched[0]


def test_fix_round_limit_counts_distinct_dispatched_rounds_and_surfaces_on_phone(db, frontier, monkeypatch):
    from src import owner_inbox_runtime

    card, calls, _ = _residual_review(frontier, monkeypatch)
    run_id = activate(db)
    for number, letter in enumerate("acd", 1):
        card(f"sol-{number}", letter * 40)
        rt.request_merge_sweep(db, run_id, "operator", f"round-{number}")
        rt._observe_merge_evaluation(db)
        rt._observe_merge_evaluation(db)
        event = db.get(LazyUsageRun, run_id).checkpoint["merge_ledger"][f"sweep:round-{number}"]["events"][0]
        row = db.get(cdb.RoutingDecision, event["judge_id"])
        if number <= 2:
            assert event["fix_round"] == number
            row.status = "fix_dispatched"
            db.commit()
    assert len(calls) == 3
    assert event["action"] == "OWNER_TAP" and event["reason"] == "fix_round_limit"
    assert event["review_verdict_id"] == "sol-3" and event["judge_id"] == row.id
    assert "fix_card_ref" not in event
    notice, = owner_inbox_runtime._fix_round_notices(db, "operator")
    assert notice["kind"] == "fix_round_limit" and "#42" in notice["title"]
    assert not list(owner_inbox_runtime._fix_round_notices(db, "other-owner"))


@pytest.mark.parametrize("answer,docs,action,reason", [
    ("redundant", False, "MERGE", "residuals_judged_redundant"),
    ("redundant", True, "PARK", "docs_scope_or_size_exceeded"),
    ("ambiguous", False, "PARK", "residual_judge_ambiguous"),
    (["redundant", "fix_required"], False, "PARK", "residual_judge_unavailable_or_unreadable"),
])
def test_residual_verdict_retains_c1_gates_and_audits_citations(db, frontier, monkeypatch, answer, docs, action, reason):
    card, _, _ = _residual_review(frontier, monkeypatch, verdict=answer, docs=docs)
    # C4 fences MERGE on the standing grant; this test is about C1 gates and citations.
    monkeypatch.setattr(rt.merge_control, "granted_repos", lambda *args: {"odysseus"})
    card("sol-1", "a" * 40)
    run_id = activate(db)
    rt._observe_merge_evaluation(db)
    event = db.get(LazyUsageRun, run_id).checkpoint["merge_ledger"]["activation"]["events"][0]
    assert (event["action"], event["reason"], event["review_verdict_id"]) == (action, reason, "sol-1")
    if isinstance(answer, str):
        assert event["judge_id"] and event["judge_verdict"] == answer
    if action == "MERGE":
        assert "Review verdict id: sol-1" in event["publisher_plan"]["comment"]
        assert f"Judge id: {event['judge_id']}" in event["publisher_plan"]["comment"]
    else:
        assert event["debt"] == {"reason": reason}
        assert "publisher_plan" not in event and "fix_card_ref" not in event
