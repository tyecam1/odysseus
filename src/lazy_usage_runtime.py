"""Bounded continuation inside the existing lab service.

There is no automatic activation or task authority here. A run advances
owner tasks through the portfolio, router and EstateExecution seams. Its
read-only PR sweep uses the same lifecycle. Sessions passed to public functions
must have no pending caller writes; checkpoints are committed before crossing
a worker boundary.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

from sqlalchemy.exc import IntegrityError

from core.database import (
    EstateExecution, LazyUsageChild, LazyUsageRun, LazyUsageWipPolicy, LazyUsageWorkItem, ParkLease, RoutingDecision,
    utcnow_naive,
)
from scripts import agentic_portfolio as portfolio
from src import estate_router, estate_write_lane, lazy_usage_development as development, park_lease_ops, zotero_snapshot
from src import fix_rounds, merge_audit, merge_control, merge_evaluation_stage, merge_evaluator, pr_visibility
from src.delegation_preflight import delegation_preflight
from src import lazy_usage_coordinator as coordinator
from src.estate_worker_client import WorkerTransportError, call_worker
from src.runtime_paths import get_app_root
from src.task_verification import verification_recorded as _verification_recorded

log = logging.getLogger(__name__)
INITIALIZER = "estate-queue-priority-execution@v2"
# Wall-clock is not a constraint the owner cares about (2026-11-26): the real governors are the provider-stated usage
# windows (`dispatch_block`), the paid-call tranche plus the advisor checkpoint, and the failure backoff. The ceiling
# stays finite only so a stuck run cannot live forever. `max_paid_calls_total` is a backstop: the EFFECTIVE cap is
# `max_paid_calls * (1 + advisor_checkpoints)` (see lazy_usage_advisor.total_cap), 36 at today's ceilings.
CEILINGS = {"max_seconds": 604800, "max_paid_calls": 12, "max_tool_calls": 150,
            "max_no_delivery_turns": 8, "max_repeat_failures": 3, "max_tokens": 2_000_000,
            # The advisor checkpoint (src/lazy_usage_advisor.py): `max_paid_calls` is then a tranche. Both are OFF
            # (0) unless the owner's activation asks for them; the total is tranche x (1 + checkpoints) at most.
            "advisor_checkpoints": 2, "max_advisor_calls": 3, "max_paid_calls_total": 120}
# `paid_calls` counts worker/provider DISPATCHES, not model or token consumption. Where a
# provider reports no usage (codex-write, plain advisory CLI output) the run is charged a
# deliberately conservative estimate instead of zero, so the token ceiling still binds.
UNMEASURED_TOKEN_ESTIMATE = 150_000
UNMEASURED_WRITE_TOKEN_ESTIMATE = 400_000
TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens",
              "input_tokens", "output_tokens")
TERMINAL = frozenset({"completed", "stopped", "failed", "budget_exhausted"})
EXECUTION_TERMINAL = frozenset({"succeeded", "failed", "timed_out", "interrupted"})
TASK_TERMINAL = frozenset({"done", "completed", "rejected", "superseded", "closed", "cancelled", "canceled"})
RECHECK_SECONDS = 300
USAGE_RECHECK_SECONDS = 900
LOOP_SECONDS = 25
# Execution classes. Only an implementation can deliver; every other class
# produces advisory evidence or a human handoff that never counts as delivery.
KINDS = ("implementation", "reconnaissance", "evidence", "review", "protected_handoff")
# Implementation always delivers. An evidence card delivers when it names a deliverable surface
# inside the review-side staging area (`_within_review_area`). A `review` card has no delivering
# lane yet: its writer would have to be an attested economical reviewer (`_reviewer_allowed`), and
# the only qualified write lane is codex. Reconnaissance and protected handoffs never deliver.
DELIVERING_KINDS = frozenset({"implementation", "evidence"})
REVIEW_SIDE_KINDS = frozenset({"evidence"})
REVIEW_SIDE_PREFIX = "automation/review/"
CONTROLLER_ROLES = frozenset({"laptop", "interface", "experiment-edge"})
VERIFICATION_PASS_BASES = ("deterministic_gate",)
HANDOFF_TASK_TYPES = frozenset({"human-approval", "human-handoff", "handoff"})
EVIDENCE_TASK_TYPES = frozenset({"evidence-synthesis", "evidence-gathering", "evidence"})
READ_ONLY_MODES = frozenset({"read-only", "read_only", "advisory"})
# Cross-activation memory. An unchanged revision is not re-dispatched while a
# prior result is fresh; both windows expire, so a retry is never blocked forever.
ADVISORY_REUSE_SECONDS = 86400
FAILURE_RETRY_SECONDS = 3600
LEDGER_MAX = 200
SETTLED_MAX = 400
STAGES_MAX = 100
HISTORY_RUNS = 10
HISTORY_SCAN_ROWS = 500
MAX_ASSESSED = 120        # how far down the priority order the coordinator's evidence may look ...
MAX_FEASIBLE_SHOWN = 24   # ... stopping once this many feasible candidates are found (so a long gated head costs nothing more)
WIP_PROTECTED_GATES = frozenset({"credential", "financial", "destructive", "people-consent",
                                 "security-permission", "external-publication", "physical-safety",
                                 "research-ethics", "research-judgment", "external-dependency"})
CHILD_CONTEXT = ("current_task_id", "task_ref", "repo_id", "task_revision", "task_kind", "wip_item",
                 "dispatch_provider", "dispatch_write", "write_scope", "dispatch_fix_round",
                 "dispatch_zotero_snapshot", "task_title", "dispatch_approval_scope",
                 "dispatch_review_required", "dispatch_approval_required", "acceptance_criteria", "lease")
PREPARING_PHASES = {"selecting", "preparing", "dispatching", "settling"}


def _refresh_usage():
    try:
        from src import provider_usage
        provider_usage.refresh_usage()
    except Exception:
        log.warning("live usage refresh failed")


def _budget_end(db, run, reason):
    """The end of a run on a ceiling. A spent paid-call TRANCHE becomes an advisor checkpoint when the owner's
    activation asked for one and every deterministic rule allows it; everything else ends exactly as before."""
    if reason == "max_paid_calls" and not _pending(run) and not run.checkpoint.get("usage_accounting_pending_ids"):
        try:
            from src import lazy_usage_advisor as advisor
            review = advisor.can_review(run)
        except Exception:
            review = False
        if review:
            return _park(db, run, "advisor checkpoint", automatic=False, next_action="advisor_review")
    return _finish(db, run, "budget_exhausted", reason)


def _usage_block(provider, write):
    """The provider-stated reason a dispatch should wait, or None. Reading usage can never break a dispatch."""
    try:
        from src import provider_usage
        return provider_usage.dispatch_block(provider, write=write)
    except Exception:
        return None


def _checkpoint(run, **fields):
    run.checkpoint = {**(run.checkpoint or {}), **fields}


def _concurrency(run):
    return (run.checkpoint or {}).get("max_concurrent_executions", 1)


def _pending(run):
    cp = run.checkpoint or {}
    return cp.get("in_flight_execution_ids") or ([cp["in_flight_execution_id"]]
                                                  if cp.get("in_flight_execution_id") else [])


def _children(db, run):
    return db.query(LazyUsageChild).filter_by(run_id=run.id, settled_at=None).order_by(
        LazyUsageChild.created_at, LazyUsageChild.execution_id).populate_existing().all()


def _claim_deadline():
    return (utcnow_naive() + timedelta(seconds=RECHECK_SECONDS)).isoformat()


def _save(db, run, **fields):
    _checkpoint(run, **fields)
    db.commit()
    return run_dict(run)


def _load(db, run_id, owner=None):
    # A write first on SQLite serializes transitions even when the row was
    # already read by this Session. PostgreSQL locks this exact run row.
    if db.get_bind().dialect.name == "sqlite":
        db.query(LazyUsageRun).filter_by(id=run_id).update(
            {LazyUsageRun.updated_at: LazyUsageRun.updated_at}, synchronize_session=False)
    run = db.query(LazyUsageRun).filter_by(id=run_id).populate_existing().with_for_update().one_or_none()
    if run is None:
        db.rollback()
        raise RunError(404, "run not found")
    if owner is not None and run.created_by != owner:
        db.rollback()
        raise RunError(403, "run belongs to another owner")
    return run


class RunError(ValueError):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def _usage_view(counters):
    """Dispatch counts and token consumption are different quantities: keep them apart."""
    measured, assumed = counters.get("tokens_measured", 0), counters.get("tokens_assumed", 0)
    dispatches = counters.get("paid_calls", 0)
    if measured and assumed:
        basis = "measured plus assumed (conservative estimate for unmeasured dispatches)"
    elif measured:
        basis = "measured"
    elif assumed:
        basis = "assumed (conservative estimate: provider usage not measurable)"
    else:
        basis = "no usage yet" if not dispatches else "unmeasured"
    return {"dispatches": dispatches, "tool_calls": counters.get("tool_calls", 0),
            "tokens_measured": measured, "tokens_assumed": assumed,
            "tokens_total": measured + assumed, "basis": basis}


def run_dict(run):
    cp = dict(run.checkpoint or {})
    elapsed = max(0, ((run.finished_at or utcnow_naive()) - run.started_at).total_seconds()) if run.started_at else 0
    return {"id": run.id, "state": run.state, "created_by": run.created_by,
            "initializer": run.initializer, "repo_scope": run.repo_scope,
            "budgets": run.budgets, "counters": {**run.counters, "elapsed_seconds": elapsed},
            "usage": _usage_view(run.counters or {}),
            "checkpoint": cp, "owed_reviews": cp.get("owed_reviews", []),
            "max_concurrent_executions": _concurrency(run), "in_flight_execution_ids": _pending(run),
            "terminal_reason": run.terminal_reason,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None}


def _advisor_start(db, budgets, ledger, owner):
    """Checkpoint state for an activation that asked for the advisor, plus the learnings in force (advisory data)."""
    if not budgets.get("advisor_checkpoints"):
        return {}
    from src import lazy_usage_advisor as advisor
    try:
        learned = advisor.learnings_in_force(db, owner)
    except Exception:
        learned = []
    return {"advisor": advisor.initial_state({"ledger": ledger}), **({"learnings": learned} if learned else {})}


def activate_run(db, owner, repo_scope=None, budget_overrides=None, coordinator=None,
                 max_active_work_items_per_operator=None, max_concurrent_executions=1):
    if not isinstance(owner, str) or not owner.strip():
        raise RunError(422, "owner is required")
    scope = list(portfolio.LAYOUT) if repo_scope is None else repo_scope
    if (not isinstance(scope, list) or not scope or
            any(not isinstance(r, str) or r not in portfolio.LAYOUT for r in scope)):
        raise RunError(422, "repo_scope must contain registered frontier repositories")
    overrides = budget_overrides or {}
    if not isinstance(overrides, dict) or set(overrides) - CEILINGS.keys():
        raise RunError(422, "unknown budget")
    budgets = {**CEILINGS, "advisor_checkpoints": 0, "max_advisor_calls": 0}      # advisor off unless asked for
    for key, value in overrides.items():
        if type(value) is not int or value < 0:
            raise RunError(422, "budgets must be nonnegative integers")
        budgets[key] = min(value, CEILINGS[key])
    if budgets["advisor_checkpoints"] and "max_advisor_calls" not in overrides:
        budgets["max_advisor_calls"] = min(budgets["advisor_checkpoints"], CEILINGS["max_advisor_calls"])
    if coordinator is not None and (
            not isinstance(coordinator, dict) or set(coordinator) - {"enabled"}
            or type(coordinator.get("enabled")) is not bool):
        raise RunError(422, "coordinator must be {'enabled': bool}")
    cap = max_active_work_items_per_operator
    if cap is not None and (type(cap) is not int or cap not in (0, 1, 2)):
        raise RunError(422, "max_active_work_items_per_operator must be 0, 1 or 2")
    if cap and owner == "api-token":
        raise RunError(403, "WIP opt-in requires an authenticated owner")
    if type(max_concurrent_executions) is not int or max_concurrent_executions not in (1, 2):
        raise RunError(422, "max_concurrent_executions must be 1 or 2")
    if max_concurrent_executions == 2 and owner == "api-token":
        raise RunError(403, "parallel opt-in requires an authenticated owner")
    if db.query(LazyUsageRun).filter(LazyUsageRun.state.notin_(TERMINAL)).first():
        db.rollback()
        raise RunError(409, "a non-terminal activation already exists")
    scope = list(dict.fromkeys(scope))
    ledger, owed = _inherited_history(db, scope, owner)
    settled = _inherited_settlements(db, scope, owner)
    pulls = _inherited_pr_visibility(db, scope, owner)
    run = LazyUsageRun(id=str(uuid.uuid4()), state="requested", created_by=owner,
                       initializer=INITIALIZER, repo_scope=scope,
                       budgets=budgets, started_at=utcnow_naive(),
                       counters={"paid_calls": 0, "tool_calls": 0, "no_delivery_turns": 0,
                                 "repeated_failures": 0, "last_failure_signature": None},
                       checkpoint={"phase": "idle", "in_flight_execution_id": None,
                                   "owed_reviews": owed, "ledger": ledger, "settled_reviews": settled,
                                   **({"pull_request_ledger": pulls} if pulls else {}),
                                   "next_action": "refresh_frontier",
                                   **({"max_concurrent_executions": 2} if max_concurrent_executions == 2 else {}),
                                   **_advisor_start(db, budgets, ledger, owner),
                                   **({"coordinator": coordinator} if coordinator and coordinator.get("enabled") else {})})
    if set(scope) & fix_rounds.REPOS and budgets["max_paid_calls"]:
        _request_merge_evaluation(run, "activation")
    if (cap is not None or max_concurrent_executions == 2) and owner != "api-token":
        policy = _lock_wip_policy(db, owner)
        cap = policy.cap if cap is None else cap
        if max_concurrent_executions == 2 and not cap:
            db.rollback()
            raise RunError(409, "parallel opt-in requires an operator WIP cap")
        if cap and not policy.history_reconciled:
            try:
                _inherit_wip(db, owner)
            except RunError:
                db.rollback()
                raise
            policy.history_reconciled = True
        policy.cap = cap
    db.add(run)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise RunError(409, "a non-terminal activation already exists") from exc
    return run_dict(run)


def pause_run(db, run_id, owner):
    run = _load(db, run_id, owner)
    if run.state not in {"requested", "running", "paused"}:
        db.rollback()
        raise RunError(409, "run cannot be paused from this state")
    run.state = "paused"
    if _concurrency(run) > 1:
        _fence_pending_advisories(db, run)
    return _save(db, run, pause_reason="operator", recheck_at=None, next_action="operator_resume")


def resume_run(db, run_id, owner):
    run = _load(db, run_id, owner)
    if run.state != "paused":
        db.rollback()
        raise RunError(409, "only a paused run can resume; terminal budgets require a fresh activation")
    exhausted = _budget_reason(run, reserved=_concurrency(run) > 1 and bool(_pending(run)))
    if exhausted:
        if _pending(run):
            run.state = "stop_requested"
            _save(db, run, pending_terminal="budget_exhausted", budget_reason=exhausted)
            return _stop(db, run)
        return _finish(db, run, "budget_exhausted", exhausted)
    # Uncertain dispatches remain observation-only, including after an
    # explicit resume. Resuming never clears an in-flight reference.
    run.state = "running"
    return _save(db, run, pause_reason=None, recheck_at=None, next_action="observe" if
                 _pending(run) else "refresh_frontier")


def stop_run(db, run_id, owner):
    run = _load(db, run_id, owner)
    if run.state in TERMINAL:
        db.commit()
        return run_dict(run)
    run.state = "stop_requested"
    _save(db, run, next_action="cancel_and_observe")
    # Commit the stop BEFORE requesting bounded cancellation. Failure or
    # loss of transport preserves both the request and the lease.
    return _stop(db, run)


def _effective_budgets(run):
    stored = run.budgets or {}
    return {k: min(stored.get(k, 0 if k in ("advisor_checkpoints", "max_advisor_calls") else v), v)
            for k, v in CEILINGS.items()}


def _budget_reason(run, *, reserved=False, skip_paid=False):
    """The first ceiling reached, or None. With the advisor on, `max_paid_calls` counts the CURRENT tranche only and
    the total across tranches is capped separately; `skip_paid` asks about every OTHER ceiling."""
    from src import lazy_usage_advisor as advisor
    budgets = _effective_budgets(run)
    if run.started_at and (utcnow_naive() - run.started_at).total_seconds() >= budgets["max_seconds"]:
        return "max_seconds"
    base = advisor.tranche_base(run)
    cap = advisor.total_cap(budgets)
    if not skip_paid and cap is not None and ((run.counters or {}).get("paid_calls", 0) > cap if reserved
                                              else (run.counters or {}).get("paid_calls", 0) >= cap):
        return "max_paid_calls"
    for ceiling, counter in (("max_paid_calls", "paid_calls"), ("max_tool_calls", "tool_calls"),
                             ("max_no_delivery_turns", "no_delivery_turns"),
                             ("max_repeat_failures", "repeated_failures")):
        if skip_paid and counter == "paid_calls":
            continue
        value = (run.counters or {}).get(counter, 0) - (base if counter == "paid_calls" else 0)
        limit = budgets[ceiling]
        if (value > limit if reserved and counter in {"paid_calls", "tool_calls"} else value >= limit):
            return ceiling
    counters = run.counters or {}
    if counters.get("tokens_measured", 0) + counters.get("tokens_assumed", 0) >= budgets["max_tokens"]:
        return "max_tokens"
    return None


def _token_headroom_exhausted(run, provider, write, *, reserved=0):
    """Refuse a paid dispatch whose conservative token estimate would cross the ceiling."""
    if provider is None:
        return False
    counters = run.counters or {}
    limit = min((run.budgets or {}).get("max_tokens", CEILINGS["max_tokens"]), CEILINGS["max_tokens"])
    estimate = UNMEASURED_WRITE_TOKEN_ESTIMATE if write else UNMEASURED_TOKEN_ESTIMATE
    return counters.get("tokens_measured", 0) + counters.get("tokens_assumed", 0) + reserved + estimate > limit


def _charge(run, **counts):
    counters = dict(run.counters or {})
    for key, count in counts.items():
        counters[key] = counters.get(key, 0) + count
    run.counters = counters


def _finish(db, run, state, reason):
    if (state in {"completed", "budget_exhausted"} and
            run.state not in {"stop_requested", "stopping"}):
        _request_merge_evaluation(run, "tranche:" + str(run.counters.get("paid_calls", 0)))
    run.state, run.terminal_reason, run.finished_at = state, reason, utcnow_naive()
    return _save(db, run, next_action="fresh_activation" if state == "budget_exhausted" else "none")


def _park(db, run, reason, *, automatic=True, recheck_seconds=None, next_action=None):
    # The planning worker can race an operator stop. Only write fields it
    # owns before refreshing the authoritative lifecycle state.
    current_state = db.query(LazyUsageRun.state).filter_by(id=run.id).with_for_update().scalar()
    if current_state in TERMINAL:
        db.rollback()
        db.refresh(run)
        return run_dict(run)
    if current_state == "paused":
        stored = db.query(LazyUsageRun.checkpoint).filter_by(id=run.id).scalar() or {}
        if stored.get("pause_reason") == "operator":
            # The operator paused it between this turn's last commit and now: that pause is theirs. Discard this
            # turn's stale in-memory checkpoint (it must never be flushed over theirs) and never turn their pause
            # into a timed recheck. An automatic pause, by contrast, simply renews its own deadline below.
            db.rollback()
            db.refresh(run)
            return run_dict(run)
    db.flush()
    db.refresh(run, attribute_names=["state"])
    if run.state not in {"stop_requested", "stopping"}:
        run.state = "paused"
        if next_action == "advisor_review":
            _request_merge_evaluation(run, "tranche:" + str(run.counters.get("paid_calls", 0)))
    wait = recheck_seconds or RECHECK_SECONDS
    return _save(db, run, pause_reason=reason, next_action=next_action or ("event_recheck" if automatic else "operator_resume"),
                 recheck_at=(utcnow_naive() + timedelta(seconds=wait)).isoformat() if automatic else None)


def refresh_frontier(repo_scope):
    """The service IS the lab: call local portfolio functions, never its SSH CLI."""
    roots, missing = portfolio.resolve_roots(Path(get_app_root()), {})
    roots = {rid: root for rid, root in roots.items() if rid in repo_scope}
    missing = {rid: reason for rid, reason in missing.items() if rid in repo_scope}
    records, counts, warnings = [], {}, []
    for rid, root in roots.items():
        rows, buckets, issues = portfolio.collect(rid, root)
        records.extend(rows)
        counts[rid] = buckets
        warnings.extend(issues)
    return {"roots": roots, "records": records, "unavailable": missing,
            "counts": counts, "warnings": warnings}


def queue_listing(run):
    """Owner queue view. PR-derived cards are visible only through this projection."""
    if run is None:
        return {"run_id": None, "records": [], "counts": {}, "unavailable": {}, "warnings": [],
                "pr_sweep": {}, "pr_inventory": {}, "pull_requests": []}
    frontier = refresh_frontier(run.repo_scope)
    checkpoint = run.checkpoint or {}
    ledger = checkpoint.get("pull_request_ledger") or {}
    phd = pr_visibility.PHD_REPO
    known = set()
    records = []
    for record in frontier["records"]:
        if record["repo_id"] == phd:
            task_id = record.get("task_id")
            key = task_id.casefold() if isinstance(task_id, str) and task_id else development._task_key(record["ref"])
            if key in known:
                continue
            known.add(key)
        records.append(record)
    root = frontier["roots"].get(phd)
    if root is not None and (ledger.get(phd) or {}).get("pulls"):
        archive, _ = development.snapshot({phd: root})
        for card in archive:
            if card.terminal:
                task_id = card.meta.get("task_id")
                known.add(task_id.casefold() if isinstance(task_id, str) and task_id else card.key)
    now = utcnow_naive().replace(tzinfo=timezone.utc)
    records.extend(pr_visibility.embedded_queue(ledger, known, now))
    counts = {repo: dict.fromkeys(buckets, 0) for repo, buckets in frontier["counts"].items()}
    for record in records:
        buckets = counts.setdefault(record["repo_id"], {})
        bucket = record["bucket"]
        buckets[bucket] = buckets.get(bucket, 0) + 1
    inventory, pull_requests = {}, []
    for repo in run.repo_scope:
        observed = ledger.get(repo, {})
        pulls = observed.get("pulls", {})
        stale = pr_visibility.inventory_stale(observed, now)
        inventory[repo] = {"observed_at": observed.get("observed_at"), "error": observed.get("error"),
                           "stale": stale, "open_prs": len(pulls)}
        pull_requests.extend({"repo_id": repo, "inventory_stale": stale, **pr}
                             for pr in sorted(pulls.values(), key=lambda pr: pr["pull_request"]))
        if repo == phd:
            inventory[repo]["card_scans_pending"] = sum("embedded_card_ids" not in pr for pr in pulls.values())
    return {"run_id": run.id, "records": records, "counts": counts, "unavailable": frontier["unavailable"],
            "warnings": frontier["warnings"], "pr_sweep": checkpoint.get("pr_sweep") or {},
            "pr_inventory": inventory, "pull_requests": pull_requests}


def _digest(frontier):
    # No prose, task bodies or host secrets are persisted.
    value = {k: frontier[k] for k in ("records", "unavailable", "counts", "warnings")}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _contract(frontier, record):
    if record["ref"] in frontier.get("fix_round_contracts", {}):
        return frontier["fix_round_contracts"][record["ref"]]
    rid, bucket, name = portfolio.parse_ref(record["ref"])
    queue = portfolio.queue_path(frontier["roots"][rid], Path(portfolio.LAYOUT[rid][0]))
    metadata, body = portfolio.split_card(portfolio.read_card(queue, bucket, name))
    return metadata, body


def card_revision(meta, body):
    """Fingerprint the same card revision for dispatch and owner replies."""
    return hashlib.sha256(json.dumps(meta, sort_keys=True, default=str).encode() + body.encode()).hexdigest()


def _classify(record, meta):
    """Deterministic execution class from the owner card; never from model output."""
    task_type = str(meta.get("task_type") or "").lower()
    mode = str(meta.get("execution_mode") or "").lower()
    if (str(meta.get("executor") or "").lower() == "human" or mode == "handoff"
            or task_type in HANDOFF_TASK_TYPES):
        return "protected_handoff"
    if record["bucket"] == "review" or task_type in {"review", "independent-review"}:
        return "review"
    if meta.get("approval_required") is True and not _approval_valid(meta, record.get("repo_id")):
        # Without an owner approval bound to this exact scope the gate is only
        # re-adjudicated; see `approval_scope` for the governed way past it.
        return "reconnaissance"
    if mode in READ_ONLY_MODES or task_type in EVIDENCE_TASK_TYPES:
        return "evidence"
    return "implementation"


def approval_scope(meta):
    """Digest of exactly what an owner approval covers (never prose, never the title)."""
    scope = {key: meta.get(key) for key in ("task_id", "task_type", "execution_mode", "allowed_paths",
                                            "denied_paths", "outputs", "result_path")}
    return hashlib.sha256(json.dumps(scope, sort_keys=True, default=str).encode()).hexdigest()


# {(repo, task_id, scope_sha256)} the owner (or an advisor under a recorded delegation) approved in the decision ledger
# (src/owner_ledger.py). Refreshed from the database at the top of every `advance`; empty (fail closed) when unreadable.
_LEDGER_APPROVALS: frozenset = frozenset()


def refresh_owner_ledger(db, owner):
    global _LEDGER_APPROVALS
    try:
        from src import owner_ledger
        _LEDGER_APPROVALS = owner_ledger.approved_scopes(db, owner)
    except Exception:
        log.warning("owner decision ledger unreadable; no ledger approval is honoured")
        _LEDGER_APPROVALS = frozenset()


def _approval_valid(meta, repo_id=None):
    """An approval bound to the card's CURRENT scope: either an `approval` block the owner wrote in the card, or an
    approval row in the owner decision ledger for this repository, task id and exact scope digest (a caller that does
    not know the repository gets card-written approvals only).

    A model cannot approve itself: the card directory is denied to every writer, and the ledger is written only by
    the owner's authenticated reply or by a recorded advisor delegation with its own guardrails. Any change to the
    covered scope invalidates both forms."""
    if repo_id and (str(repo_id), str(meta.get("task_id") or ""), approval_scope(meta)) in _LEDGER_APPROVALS:
        return True
    approval = meta.get("approval")
    return (isinstance(approval, dict) and str(approval.get("status", "")).lower() == "approved"
            and isinstance(approval.get("approved_by"), str) and bool(approval["approved_by"].strip())
            and isinstance(approval.get("approved_at"), str) and bool(approval["approved_at"].strip())
            and approval.get("scope_sha256") == approval_scope(meta))


def _writes(kind, meta):
    """Only these classes get a repository write lease and a worker-owned finalisation."""
    return kind == "implementation" or (kind in REVIEW_SIDE_KINDS and _deliverable_surface(meta))


_LITERAL_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*\Z")


def _allowed_paths(meta):
    """What a writer may commit: the card's allowed_paths, else its result_path, else nothing (and a write
    with nothing is refused). Never empty-means-everything (Sol review of #301-#304: an outputs-only approval
    left the worker's allow-list empty, so any path outside the denied list passed finalisation). `outputs` is
    prose-capable and is not a path allow-list: widening the scope with it could pass the review-area guard,
    which sees only allowed_paths and result_path."""
    slash = lambda p: p.replace(chr(92), "/")
    allowed = [slash(p) for p in (meta.get("allowed_paths") or []) if isinstance(p, str)]
    if allowed:
        return allowed
    result = meta.get("result_path")
    if isinstance(result, str) and result:
        return [slash(result)]
    # outputs-only card: only literal repository paths count; descriptive prose ("minimal documentation
    # updates") names no file and must never become a scope
    outputs = meta.get("outputs") or []
    outputs = [outputs] if isinstance(outputs, str) else outputs
    return [p for p in outputs if isinstance(p, str) and _LITERAL_PATH.match(p)
            and all(seg not in {"", ".", ".."} for seg in p.split("/"))]


def _write_scope(repo_id, meta):
    """Paths a writer may commit, and paths it may never touch (always incl. the owner cards)."""
    allowed = _allowed_paths(meta)
    denied = [p.replace(chr(92), "/") for p in (meta.get("denied_paths") or []) if isinstance(p, str)]
    card_dir = str(Path(portfolio.LAYOUT[repo_id][0])).replace("\\", "/") + "/**"
    return {"allowed": allowed, "denied": list(dict.fromkeys([*denied, card_dir]))}


def _acceptance_increment(run, task_ref, meta):
    """Return the owner card's reviewed follow-up for the current delivery, if runnable."""
    decision = meta.get("acceptance_decision")
    if not isinstance(decision, dict) or decision.get("outcome") != "not_yet":
        return None
    delivery = (run.checkpoint.get("ledger") or {}).get(task_ref) or {}
    execution_id, sha = decision.get("execution_id"), decision.get("commit_sha")
    delivered = delivery.get("delivery_sha")
    if not delivered:
        # Ledger entries written before delivery_sha was recorded (finding S): the delivery's commit is the one
        # its own acceptance debt carries, and only one unambiguous commit for this execution counts.
        commits = {d.get("commit_sha") for d in run.checkpoint.get("owed_reviews", [])
                   if _task_key(d.get("task_ref") or "?:?") == _task_key(task_ref)
                   and _debt_gate(d) == "owner_acceptance" and d.get("acceptance_after_verification") is True
                   and d.get("execution_id") == execution_id}
        delivered = commits.pop() if len(commits) == 1 else None
    if (not merge_evaluator._text(execution_id) or execution_id != delivery.get("execution_id")
            or not merge_evaluator._sha(sha) or sha != delivered):
        return None
    allowed, paths = meta.get("allowed_paths"), decision.get("next_step_paths")
    if (not merge_evaluator._text(decision.get("next_step")) or not isinstance(paths, list) or not paths
            or not isinstance(allowed, list) or not allowed or not all(merge_evaluator._text(p) for p in allowed)):
        return None
    repo, bucket, _ = portfolio.parse_ref(task_ref)
    kind = _classify({"repo_id": repo, "bucket": bucket}, meta)
    if bucket != "ready" or not _writes(kind, meta) or _static_blocker(kind, meta, True):
        return None

    # Both citations are records in the existing controller-owned review_evidence list.
    # An Opus NOT YET verdict carries its execution id as well as the reviewed commit.
    reviews = meta.get("review_evidence")
    review_ref, judge_ref = decision.get("review_ref"), decision.get("judge_ref")
    if not isinstance(reviews, list) or not all(merge_evaluator._text(ref) for ref in (review_ref, judge_ref)):
        return None
    review = [row for row in reviews if isinstance(row, dict) and row.get("ref") == review_ref]
    judge = [row for row in reviews if isinstance(row, dict) and row.get("ref") == judge_ref]
    if (len(review) != 1 or review[0].get("commit_sha") != sha
            or not merge_evaluator.sol_model(review[0].get("reviewer_provider"))
            or review[0].get("execution_id", execution_id) != execution_id):
        return None
    if (len(judge) != 1 or judge[0].get("commit_sha") != sha or judge[0].get("execution_id") != execution_id
            or not re.fullmatch(r"claude-opus-[0-9][a-z0-9.-]*", str(judge[0].get("reviewer_provider", "")))
            or str(judge[0].get("verdict", "")).lower() != "not_yet"):
        return None

    # Evaluate literal paths with the worker's own glob rules before narrowing its scope.
    from src.estate_worker import _scope_violation

    scope = _write_scope(repo, meta)
    if any(not merge_evaluator._path(path) or "*" in path or "?" in path or "\0" in path
           or _scope_violation(path, scope["allowed"], scope["denied"]) for path in paths):
        return None
    return decision


def _task(record, meta, body, kind=None, *, increment=None):
    kind = kind or _classify(record, meta)
    assessment = kind == "reconnaissance"
    write = _writes(kind, meta)
    # Advisory classes read the repository, which the plain local model cannot
    # do (it fabricates plausible output), so they default to a paid lane.
    capabilities = meta.get("capabilities") or ["code-strong"]
    if not isinstance(capabilities, list) or not all(isinstance(v, str) for v in capabilities):
        raise ValueError("invalid task capabilities")
    # The contract is loaded only for a selected task and stays in memory.
    rid, bucket, name = portfolio.parse_ref(record["ref"])
    contract_path = str(Path(portfolio.LAYOUT[rid][0]) / bucket / name)
    contract = "the ledger fix-round card below" if record.get("fix_round_id") else contract_path
    if increment is not None:
        body = ("Implement only this next step from the recorded NOT YET decision.\n"
                + increment["next_step"] + "\nWrite only to these paths: "
                + json.dumps(increment["next_step_paths"]))
    objective = (f"Execute the owning task {record['ref']} ({contract}) under {INITIALIZER}. "
                 "Read AGENTS.md and the task contract; preserve protected gates and owner authority. "
                 "Use deterministic checks and independent verification as required. "
                 "Reconcile the owning task only with its acceptance evidence; do not claim shipment "
                 "without required merge/deployment. Do not start unrelated child work.\n" + body)
    if assessment:
        objective = (f"Read-only repository reconnaissance of {contract_path}: re-adjudicate its approval_required "
                     "claim against current HEAD, repository authority and acceptance evidence. Identify stale, "
                     "agent-resolvable or genuinely protected gates and report evidence. Do not execute the "
                     "underlying task, change permissions, or publish anything.\n" + body)
    if write:
        # Live runs f4b6f653 / 473209ae: writers kept editing their own owner task card and recording
        # prompt-application/evolution traces under evals/. The scope gate reverts those and reports a
        # scope_violation, which costs a whole write. Say it up front; the controller does both.
        objective += ("\nMake no edit outside the allowed paths. In particular do not edit the owner task card and do "
                      "not record prompt-application or prompt-evolution traces: the controller records those "
                      "after verification and review.")
    if write and kind in REVIEW_SIDE_KINDS:
        allowed = increment["next_step_paths"] if increment is not None else _allowed_paths(meta)
        objective += ("\nDeliver a review-side artifact only. Write only under: " + ", ".join(allowed) +
                      ". Never edit the owner task cards, canonical files or anything outside those paths, and "
                      "never mark the task done or record an approval: owner acceptance is a separate step.")
    return {"task_class": "implementation" if write else "repository-reconnaissance",
            "repo": record["repo_id"], "objective": objective,
            "requirements": {"capabilities": capabilities},
            "routing": {"allow_paid_escalation": True, **({"mode": "implementation"} if write else {})}}, write


def _reviewer_allowed(record, meta, selected):
    if record["bucket"] != "review" and meta.get("task_type") not in {"review", "independent-review"}:
        return True
    # Every concrete route, including failover, needs the same attestation.
    model = str(selected.get("concrete_model") or "").lower()
    return any(name in model for name in ("haiku", "terra", "glm-flash"))


def _task_key(ref):
    """Task identity independent of the bucket a card currently sits in (ready -> done)."""
    repo, _, rest = str(ref).partition(":")
    return f"{repo}:{rest.rsplit('/', 1)[-1]}"


def _debt_gate(debt):
    # Checkpoints predating explicit gates used an error to identify quota debt.
    return debt.get("gate") or ("verification" if debt.get("error") else "owner_acceptance")


def _set_review_debts(run, debts):
    newest = {}
    for debt in debts:
        ref = debt.get("task_ref") or debt.get("task_id")
        newest[(_task_key(ref) if debt.get("task_ref") else ref, _debt_gate(debt))] = debt
    _checkpoint(run, owed_reviews=list(newest.values()))


def _settle(run, task_ref, status):
    """Tombstone: a settled card's debt must not be resurrected by an older run's copy."""
    settled = dict(run.checkpoint.get("settled_reviews") or {})
    settled[_task_key(task_ref)] = {"at": utcnow_naive().isoformat(), "status": status, "basis": "owner_card"}
    if len(settled) > SETTLED_MAX:
        for key in sorted(settled, key=lambda k: settled[k].get("at") or "")[:len(settled) - SETTLED_MAX]:
            del settled[key]
    _checkpoint(run, settled_reviews=settled)


def _reconcile_review_debts(run, task_ref, *, verified=False, acceptance=None):
    acceptance = acceptance or {}
    status = str(acceptance.get("status", "")).lower()
    settled = acceptance.get("delivered") or status in TASK_TERMINAL
    key = _task_key(task_ref)
    if settled:
        _settle(run, task_ref, status or "done")
    # Settling a card clears what the OWNER was asked for. A gap in the other evidence
    # (an unverified or unreviewed acceptance, a failed finalisation) stays visible until
    # that evidence exists or the debt is superseded with owner-authorised evidence.
    _set_review_debts(run, [debt for debt in run.checkpoint.get("owed_reviews", [])
                           if _task_key(debt.get("task_ref") or "?:?") != key or
                           not ((settled and not _evidence_gap(debt)) or
                                verified and _debt_gate(debt) == "verification" and not _evidence_gap(debt))])


def _evidence_gap(debt):
    return bool(debt.get("evidence_gap")) or _debt_gate(debt) in {"independent_review", "finalization", "recovery"}


def _execution_resolved(run, execution_id):
    """The execution's worktree is no longer `unresolved`: the governed recover/finalize path has run (live
    2026-11-21: `am recover` cleared a killed write's lease but its `recovery` debt stayed forever)."""
    from sqlalchemy.orm import object_session
    session = object_session(run)
    if not execution_id or session is None:
        return False
    row = session.get(EstateExecution, execution_id)
    if row is None:
        return False
    session.refresh(row)
    return row.worktree_resolution in {"recovered", "finalized"}


def _resolve_met_debts(run, task_ref, frontier):
    """Drop debts whose own condition is now met by the owner card (approval, review evidence)."""
    key = _task_key(task_ref)
    meta = _card_meta({"task_ref": task_ref, "repo_id": task_ref.split(":", 1)[0]}, frontier)
    kept = []
    owed = run.checkpoint.get("owed_reviews", [])
    increment = _acceptance_increment(run, task_ref, meta)
    ledger = run.checkpoint.get("ledger") or {}
    if increment is not None and not (ledger.get(task_ref) or {}).get("delivery_sha"):
        # A legacy entry was bound through its acceptance debt (finding S). Record that commit on the entry now,
        # because retiring the debt below removes the only other copy and dispatch must still see the binding.
        _checkpoint(run, ledger={**ledger, task_ref: {**ledger[task_ref], "delivery_sha": increment["commit_sha"]}})

    def decided(debt):
        return (increment is not None and debt.get("execution_id") == increment["execution_id"]
                and debt.get("commit_sha") == increment["commit_sha"])

    verified_now = any(_task_key(d.get("task_ref") or "?:?") == key and _debt_gate(d) == "verification"
                       and not decided(d) and _verification_recorded(meta, d.get("commit_sha"))
                       and not _settled_after(run, key, d)
                       for d in owed)
    for debt in owed:
        if _task_key(debt.get("task_ref") or "?:?") == key:
            gate = _debt_gate(debt)
            if gate == "owner_acceptance" and (verified_now or
                                              (decided(debt) and debt.get("acceptance_after_verification") is True)):
                continue                  # replaced by newer verification or retired by this delivery's decision
            if gate == "owner_approval" and _approval_valid(meta, task_ref.split(":", 1)[0]):
                continue
            if gate == "verification" and _verification_recorded(meta, debt.get("commit_sha")):
                # The deterministic check is now on the card, so the finalised write is ready for the owner:
                # queue its acceptance (held back by any open review debt) instead of leaving the task with no
                # open item, which made it eligible for a repeat dispatch (Sol review of #301-#304).
                if not decided(debt) and not _settled_after(run, key, debt):
                    kept.append({**{k: v for k, v in debt.items() if k not in {"evidence_gap", "error"}},
                                 "gate": "owner_acceptance", "acceptance_after_verification": True,
                                 "next_action": "owner_acceptance_and_required_independent_verification"})
                continue
            if gate in {"recovery", "finalization"} and _execution_resolved(run, debt.get("execution_id")):
                continue
            if gate == "independent_review" and evidence_stages(
                    {"lifecycle_state": "succeeded"}, {"ok": True}, {"delivered": False}, meta,
                    author_provider=debt.get("author_provider"))["review"]["status"] == "recorded":
                continue
        kept.append(debt)
    _set_review_debts(run, kept)


def _settled_after(run, key, debt):
    """The task was settled at or after this debt opened (a settlement of an EARLIER attempt does not count)."""
    entry = (run.checkpoint.get("settled_reviews") or {}).get(key)
    if not isinstance(entry, dict):
        return False
    settled_at, opened_at = _stamp(entry.get("at")), _stamp(debt.get("opened_at"))
    return settled_at is None or opened_at is None or settled_at >= opened_at


def _deliverable_surface(meta):
    """A write task must name where its output lands (paths, outputs or a result file)."""
    return any(meta.get(key) for key in ("allowed_paths", "outputs", "result_path"))


def _static_blocker(kind, meta, write):
    """Feasibility facts that need no routing: authority, tools and deliverables."""
    if kind == "protected_handoff":
        return "protected_handoff"
    if str(meta.get("execution_mode") or "").lower() == "container":
        return "non_executable_container"
    if meta.get("blocked_by") or meta.get("protected_gate"):
        return "protected_gate"
    if meta.get("requires_zotero") is True or meta.get("requires_zotero_write") is True:
        # The legacy field retains its original write gate irrespective of host capability.
        return "requires_zotero_unavailable"
    if write and not _deliverable_surface(meta):
        return "no_deliverable_surface"
    if write and not _allowed_paths(meta):
        return "write_scope_missing"
    if kind in REVIEW_SIDE_KINDS and write and not _within_review_area(meta):
        return "deliverable_outside_review_area"
    return None


def _within_review_area(meta):
    """An evidence/review artifact lands in the non-canonical review area, never canon."""
    paths = _allowed_paths(meta)
    return bool(paths) and all(p.replace("\\", "/").startswith(REVIEW_SIDE_PREFIX) and ".." not in p.split("/")
                              for p in paths)


def _resolve_host(label):
    """Map a card's `execution_host` label to a registered host by id, role or hostname."""
    wanted = str(label).strip().lower()
    for host in estate_router._load_yaml("estate").get("hosts") or []:
        names = {str(host.get(k, "")).lower() for k in ("id", "role", "hostname")}
        if wanted in names:
            return host
    return None


def _host_capabilities(host_id):
    """Tools a worker host declares (estate.yaml `worker.capabilities`); nothing is assumed."""
    for host in estate_router._load_yaml("estate").get("hosts") or []:
        if host.get("id") == host_id:
            return {str(c).lower() for c in (host.get("worker") or {}).get("capabilities") or []}
    return set()


def _capability_blocker(meta, host_id, qualified):
    """Validate what the card requires against the host actually selected, before dispatch."""
    label = meta.get("execution_host")
    if label:
        target = _resolve_host(label)
        if target is None:
            return "execution_host_unresolved"
        if target.get("role") in CONTROLLER_ROLES or not (target.get("worker") or {}).get("enabled"):
            return "execution_host_not_a_worker"
        if target.get("id") != host_id:
            return "execution_host_not_selected"
    declared = _host_capabilities(host_id)
    for need, capability in (("requires_web", "web"), ("requires_mcp", "mcp")):
        if meta.get(need) is True and capability not in declared:
            return f"{need}_unavailable"
    if meta.get("requires_local_model") is True and "local" not in qualified:
        return "requires_local_model_unavailable"
    return None


def _repo_lease_held(run, repo_id):
    """An active or preparing write lease on this repo (typically this run's own earlier,
    still-unfinalized write) makes park_with_worktree raise ParkConflict. That is a known
    precondition, not a failure of the task: skip it and let independent work proceed."""
    from sqlalchemy.orm import object_session
    session = object_session(run)
    if session is None:
        from core.database import SessionLocal
        with SessionLocal() as own:
            return _repo_lease_held_in(own, repo_id)
    return _repo_lease_held_in(session, repo_id)


def _repo_lease_held_in(db, repo_id):
    """Mirror park_repo's own conflict rule (lease_authority_state), so this only blocks
    where park_with_worktree would raise ParkConflict: a stale unprotected lease is
    reclaimable and an old `preparing` reservation is resolved by its probe, so neither
    counts as held."""
    existing = db.query(ParkLease).filter(ParkLease.repo_id == repo_id,
                                          ParkLease.status.in_(("active", "preparing"))).first()
    if existing is None:
        return False
    authority = park_lease_ops.lease_authority_state(db, existing)
    return not (authority["reclaimable"] or authority.get("prepare_probe_due"))


def _age_seconds(stamp):
    try:
        return (utcnow_naive() - datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")


def _recent_blocker(run, ref, revision, kind=None):
    """Why an unchanged revision should not be dispatched again right now."""
    cp = run.checkpoint
    debts = [d for d in cp.get("owed_reviews", []) if _task_key(d.get("task_ref") or "?:?") == _task_key(ref)]
    retry_due = False
    if any(d.get("acceptance_after_verification") and _debt_gate(d) == "owner_acceptance" for d in debts):
        return "awaiting_owner_acceptance"           # recording the check edits the card, so the revision moved on
    if any(_debt_gate(d) == "verification" and _evidence_gap(d) for d in debts):
        # A finalised write owes verification, not a repeat implementation, even after its card text moved on
        # (recording evidence or a progress note edits the card; finding R).
        return "awaiting_verification"
    for debt in debts:
        if not debt.get("error") or not debt.get("retry_after"):
            continue
        reset = datetime.fromisoformat(debt["retry_after"].replace("Z", "+00:00"))
        retry_due |= reset.tzinfo is not None and datetime.now(timezone.utc) >= reset
    if cp.get("attempted", {}).get(ref) == revision and not retry_due:
        prior = (cp.get("ledger") or {}).get(ref) or {}
        # A reconnaissance attempt does not use up an implementation: once the owner's approval turns the card from
        # reconnaissance into an implementation, it is a different dispatch even though the card text is unchanged.
        approved_since = (kind is not None and kind != "reconnaissance" and prior.get("kind") == "reconnaissance"
                          and prior.get("revision") == revision and prior.get("outcome") == "awaiting_approval")
        if not approved_since:
            return "attempted_this_activation"
    entry = (cp.get("ledger") or {}).get(ref)
    if not entry or entry.get("revision") != revision:
        return None
    outcome, age = entry.get("outcome"), _age_seconds(entry.get("at"))
    if outcome in {"advisory_complete", "protected_handoff", "attempted_legacy",
                   "delivered"} and age < ADVISORY_REUSE_SECONDS:
        return "result_reusable"
    if outcome in {"failed", "scope_violation", "finalize_failed"} and age < FAILURE_RETRY_SECONDS:
        return "failure_backoff"
    if outcome == "quota_parked" and not retry_due and (
            any(d.get("error") and d.get("retry_after") for d in debts) or age < FAILURE_RETRY_SECONDS):
        # Blocked until the provider's *stated* reset; with no stated reset (the
        # debt was reconciled away) it is only a bounded backoff, never permanent.
        return "quota_retry_pending"
    if outcome == "delivered_pending_acceptance" and any(_debt_gate(d) == "owner_acceptance" for d in debts):
        return "awaiting_owner_acceptance"
    if outcome == "unverified" and any(_debt_gate(d) == "verification" and _evidence_gap(d) for d in debts):
        return "awaiting_verification"
    if outcome == "awaiting_approval" and any(_debt_gate(d) == "owner_approval" for d in debts):
        return "awaiting_owner_approval"
    return None


def _dependency_ids(meta):
    ids = set()
    for key in ("depends_on", "dependencies"):
        values = meta.get(key) or []
        if isinstance(values, str):
            values = [values]
        for value in values if isinstance(values, list) else []:
            if isinstance(value, str):
                name = value.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
                ids.add(name.removesuffix(".md").removesuffix(".agent-task").casefold())
    return ids


def _provider_pool(provider):
    return "glm" if provider in {"glm", "glm-flash"} else provider


def _exclusive_host(meta):
    return any(meta.get(key) is True for key in ("requires_local_model", "requires_gpu"))


def _parallel_blocker(run, children, record, meta, write, host, provider):
    if _concurrency(run) == 1:
        return None
    if not write and not estate_router.owns_advisory_on_lab(host):
        return "advisory_ownership_unavailable"
    repo, task_id = _wip_key(record, meta)
    dependencies = _dependency_ids(meta)
    for child in children:
        context = child.context
        if (repo, task_id) == (child.repo_id, child.task_id):
            return "task_in_flight"
        if child.task_id in dependencies or task_id in context["dependencies"]:
            return "dependency_in_flight"
        if child.repo_id == repo and (write or context["dispatch_write"]):
            return "repo_execution_conflict"
        if provider and _provider_pool(provider) == _provider_pool(context["dispatch_provider"]):
            return "provider_pool_in_flight"
        if host == context["host_id"] and (_exclusive_host(meta) or context["exclusive_host"]):
            return "host_capacity_in_flight"
    return None


def _assess(frontier, run, record):
    """Side-effect-free feasibility verdict for one candidate.

    Validates, before any dispatch, that the card's class, authority, required
    tools, deliverable, model lane and provider can actually deliver. `ok` is
    the single dispatch gate; `blocker` is a stable reason code. Selection and
    the coordinator's evidence both come from here, so they cannot disagree.
    """
    meta, body = _contract(frontier, record)
    revision = card_revision(meta, body)
    kind = _classify(record, meta)
    write = _writes(kind, meta)
    verdict = {"ref": record["ref"], "kind": kind, "delivers": write, "ok": False,
               "blocker": None, "revision": revision, "meta": meta, "body": body, "title": meta.get("title"),
               "scope": _write_scope(record["repo_id"], meta) if write else None}
    verdict["blocker"] = _static_blocker(kind, meta, write) or _recent_blocker(run, record["ref"], revision, kind)
    if not verdict["blocker"] and write and _repo_lease_held(run, record["repo_id"]):
        verdict["blocker"] = "repo_lease_held"
    if verdict["blocker"]:
        return verdict
    increment = _acceptance_increment(run, record["ref"], meta)
    if increment is not None:
        verdict["scope"]["allowed"] = increment["next_step_paths"]
    task, write = _task(record, meta, body, kind, increment=increment)
    explicit_provider = None
    if (_concurrency(run) > 1 and kind == "evidence" and not write
            and meta.get("executor") == "claude_subscription"):
        # The qualified Claude lane has no repository or tool access.
        if (str(meta.get("execution_mode", "")).lower() not in READ_ONLY_MODES or meta.get("inputs")
                or any(meta.get(key) is True for key in (
                    "requires_web", "requires_mcp", "requires_zotero", "requires_zotero_read",
                    "requires_zotero_write", "requires_gpu", "requires_local_model", "requires_repo_write"))):
            return {**verdict, "blocker": "claude_advisory_requires_self_contained_input"}
        explicit_provider = "claude"
        task["routing"]["paid_provider"] = explicit_provider
        task["objective"] = (
            f"Produce the read-only evidence requested by {record['ref']} using only the owner card below. "
            "Report any missing inputs. Preserve the card's owner and verification gates.\n" + body)
    route = estate_router.resolve_route(task, record_decision=False)
    selected = route.get("route") or {}
    if not _reviewer_allowed(record, meta, selected):
        return {**verdict, "blocker": "reviewer_model_not_attested"}
    host = selected.get("host")
    checked = next((h for h in route.get("hosts_checked", []) if h.get("host_id") == host), {})
    executor = selected.get("executor")
    paid = executor == "none"
    provider = None
    if paid:
        explicit = {"explicit_provider": explicit_provider} if explicit_provider else {}
        provider = estate_router._resolve_paid_provider(selected.get("model_alias"), **explicit).get("provider")
    needed = "codex-write" if write else provider if paid else executor
    if not host or needed not in checked.get("qualified_executors", []):
        return {**verdict, "blocker": "no_qualified_lane"}
    # Reconnaissance only re-reads the repository; the card's execution host/tools govern the
    # task's own execution, which a reconnaissance never performs.
    capability = (None if kind == "reconnaissance"
                  else _capability_blocker(meta, host, checked.get("qualified_executors", [])))
    if capability:
        return {**verdict, "blocker": capability}
    if write and (provider != "codex" or not paid):
        return {**verdict, "blocker": "no_qualified_write_lane"}
    if not write and executor == "local":
        # A plain local model has no repository access; its "reconnaissance"
        # is fabricated text, so it can never evidence or deliver anything.
        return {**verdict, "blocker": "ungrounded_local_executor"}
    if executor == "deterministic":
        # The router's deterministic route answers placement, not execution.
        return {**verdict, "blocker": "deterministic_route_is_not_execution"}
    if paid:
        health = estate_router.provider_allows_dispatch(provider)
        # The provider-stated window is the same condition seen before any call
        # fails: a read-only card may fail over to GLM on it, a write waits.
        window = None if write else _usage_block(provider, write)
        if not health.get("allowed") or window:
            # Verified Codex usage-limit failover goes through the existing
            # explicit-provider router, retaining scope. No launcher or
            # credential observation qualifies a GLM route.
            if not write and provider == "codex" and (health.get("state") == "quota_exhausted" or window):
                alternate_task = {**task, "routing": {**task["routing"], "paid_provider": "glm"}}
                alternate = estate_router.resolve_route(alternate_task, record_decision=False)
                alternate_selected = alternate.get("route") or {}
                alternate_host = alternate_selected.get("host")
                alternate_entry = next((h for h in alternate.get("hosts_checked", [])
                                        if h.get("host_id") == alternate_host), {})
                if (alternate_host and "glm" in alternate_entry.get("qualified_executors", [])
                        and estate_router.provider_allows_dispatch("glm").get("allowed")
                        and _reviewer_allowed(record, meta, alternate_selected)):
                    task, host, provider = alternate_task, alternate_host, "glm"
                else:
                    # Only the window held it back: advance parks on that, not on a broken provider.
                    return {**verdict, "blocker": "provider_unavailable" if not health.get("allowed")
                            else "provider_usage_window"}
            else:
                return {**verdict, "blocker": "provider_unavailable"}
    children = frontier.get("_children", ())
    blocker = _parallel_blocker(run, children, record, meta, write, host, provider)
    if blocker:
        return {**verdict, "blocker": blocker}
    if _concurrency(run) > 1:
        if _token_headroom_exhausted(run, provider, write, reserved=sum(c.token_reservation for c in children)):
            return {**verdict, "blocker": "max_tokens_reserved" if children else "max_tokens"}
    if _concurrency(run) > 1 and not write:
        # Refresh qualification in run_task with the admitted placement.
        task = {**task, "placement": {"requested_host": host},
                "routing": {**task["routing"], "paid_provider": provider}}
    if provider and _usage_block(provider, write):
        return {**verdict, "blocker": "provider_usage_window"}
    if kind != "reconnaissance" and meta.get("requires_zotero_read") is True:
        # A local manifest is evidence only for the host that can read it.
        if host != estate_router.current_host_id():
            return {**verdict, "blocker": "zotero_snapshot_missing"}
        try:
            snapshot = zotero_snapshot.current_snapshot()
        except zotero_snapshot.SnapshotUnavailable as exc:
            return {**verdict, "blocker": exc.reason}
        provenance = snapshot.provenance()
        task = {**task, "zotero_snapshot": provenance, "objective": task["objective"] + (
            "\nRead Zotero only from this pinned snapshot directory: " + json.dumps(str(snapshot.directory))
            + ". Use library.json or library.bib, or open zotero.sqlite through a SQLite mode=ro URI."
            + " Record this Zotero snapshot provenance in every consuming output: " + json.dumps(provenance) + ".")}
    return {**verdict, "ok": True, "task": task, "write": write, "host": host, "provider": provider}


def _ordered(frontier, plan=None):
    order = plan.get("order") if plan else None
    rank = {ref: i for i, ref in enumerate(order)} if isinstance(order, list) else {}
    # Advisory order breaks ties within the owner queue and its priority.
    rows = sorted(frontier["records"], key=lambda r: (
        portfolio.RANK[r["bucket"]], portfolio.PRIORITY.get(str(r.get("priority", "")).lower(), 9),
        not r.get("fix_round_id"), rank.get(r["ref"], len(rank)), r["ref"]))
    return [r for r in rows if r["bucket"] not in {"inbox", "blocked", "blocked-human"}
            and str(r.get("status", "")).lower() not in TASK_TERMINAL]


def _lock_wip_policy(db, owner):
    # The insert is a write-first lock on SQLite. On PostgreSQL the owner row
    # also locks the empty set, so two first admissions cannot both see zero.
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    db.execute(insert(LazyUsageWipPolicy).values(owner=owner).on_conflict_do_nothing(index_elements=["owner"]))
    return db.query(LazyUsageWipPolicy).filter_by(owner=owner).populate_existing().with_for_update().one()


def _wip_key(record, meta):
    task_id = record.get("wip_parent_id") or meta.get("task_id")
    ref = record.get("wip_parent_ref") or record["ref"]
    repo, _, filename = portfolio.parse_ref(ref)
    # Older cards may have no task_id. The canonical filename still survives a bucket move.
    task_id = task_id if isinstance(task_id, str) and task_id.strip() else filename.removesuffix(".md").removesuffix(".agent-task")
    return repo, task_id.strip().casefold()


def _wip_items(db, owner):
    return db.query(LazyUsageWorkItem).filter_by(owner=owner).filter(LazyUsageWorkItem.state != "complete")


def wip_status(db, owner, run=None):
    policy = db.get(LazyUsageWipPolicy, owner)
    rows = _wip_items(db, owner).order_by(LazyUsageWorkItem.created_at, LazyUsageWorkItem.task_id).all()
    active_items = sum(row.state == "active" for row in rows)
    cap = (policy.cap or None) if policy else None
    denials = {}
    if run and run.created_by == owner and run.state not in TERMINAL and cap and active_items >= cap:
        denials = {ref: entry for ref, entry in (run.checkpoint or {}).get("wip_denials", {}).items()
                   if isinstance(entry, dict) and entry.get("run_id") == run.id and entry.get("at")}
    return {"active_items": active_items,
            "cap": cap,
            "parked_unfinished": sum(row.state == "parked" for row in rows),
            "items": [{"repo_id": row.repo_id, "task_id": row.task_id, "task_ref": row.task_ref,
                       "revision": row.revision, "execution_id": row.execution_id, "state": row.state,
                       "stage": row.stage, **({"parking": row.parking} if row.state == "parked" else {})}
                      for row in rows],
            "denial_reasons": denials}


def _requires_deployment(meta):
    return meta.get("requires_deployment") is True or meta.get("deployment_required") is True


def _wip_records(meta, key):
    rows = meta.get(key)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _legacy_wip_acceptance(meta):
    evidence = meta.get("acceptance_evidence")
    entries = evidence if isinstance(evidence, list) else [evidence]
    return (str(meta.get("status", "")).lower() in TASK_TERMINAL
            and bool(entries) and all(merge_evaluator._text(entry) for entry in entries))


def _archived_wip_card(ref, frontier):
    repo, _, filename = portfolio.parse_ref(ref)
    queue = portfolio.queue_path(frontier["roots"][repo], Path(portfolio.LAYOUT[repo][0]))
    matches = []
    for bucket in ("done", "rejected"):
        try:
            matches.append(portfolio.split_card(portfolio.read_card(queue, bucket, filename)))
        except FileNotFoundError:
            continue
    if len(matches) == 1 and str(matches[0][0].get("status", "")).lower() in TASK_TERMINAL:
        return matches[0]
    return {}, ""


def _wip_card(item, frontier):
    """Find the owner card across buckets, refusing ambiguous or unavailable evidence."""
    matches = [record for record in frontier["records"] if record["repo_id"] == item.repo_id
               and not record.get("fix_round_id") and _wip_key(record, record) == (item.repo_id, item.task_id)]
    if len(matches) > 1:
        return {}, ""
    try:
        if matches:
            meta, body = _contract(frontier, matches[0])
        else:
            meta, body = _archived_wip_card(item.task_ref, frontier)
        if meta and _wip_key({"ref": item.task_ref}, meta) == (item.repo_id, item.task_id):
            return meta, card_revision(meta, body)
    except (OSError, ValueError, KeyError):
        pass
    return {}, ""


def _inherit_wip(db, owner):
    # The replay ledger is bounded; WIP must also account for debts and older
    # attempts still recorded in the owner's run history.
    scope = list(portfolio.LAYOUT)
    frontier = refresh_frontier(scope)
    ledger, debts = _inherited_history(db, scope, owner, for_wip=True)
    existing = {(row.repo_id, row.task_id) for row in db.query(LazyUsageWorkItem).filter_by(owner=owner)}
    by_ref, by_id = {}, {}
    for record in frontier["records"]:
        if not record.get("fix_round_id"):
            by_ref.setdefault(_task_key(record["ref"]), []).append(record)
            by_id.setdefault(_wip_key(record, record)[1], []).append(record)
    attempts, pending = {}, {}

    @cache
    def resolve(ref, task_id=None):
        try:
            repo = portfolio.parse_ref(ref)[0] if ref else None
            matches = by_ref.get(_task_key(ref), [])
            if not matches and repo and isinstance(task_id, str) and task_id.strip():
                matches = [record for record in by_id.get(task_id.strip().casefold(), [])
                           if record["repo_id"] == repo]
            if len(matches) == 1:
                record = matches[0]
                meta, _ = _contract(frontier, record)
                key = _wip_key(record, meta)
                if sum(candidate["repo_id"] == key[0] for candidate in by_id.get(key[1], [])) <= 1:
                    return key, record["ref"], meta
            if not matches and ref:
                meta, _ = _archived_wip_card(ref, frontier)
                if meta:
                    return _wip_key({"ref": ref}, meta), ref, meta
        except (OSError, ValueError, KeyError):
            pass
        raise RunError(409, "WIP opt-in could not resolve a historical owner card")

    for ref, entry in sorted(ledger.items(), key=lambda pair: pair[1].get("at") or ""):
        if entry.get("outcome") == "protected_handoff":
            continue
        fix = entry.get("fix_round") or {}
        key, current_ref, meta = resolve(fix.get("parent_ref") or ref)
        attempts[key] = (current_ref, meta, entry)
    for debt in sorted(debts, key=lambda entry: entry.get("opened_at") or ""):
        ref = debt.get("task_ref")
        fix = (ledger.get(ref) or {}).get("fix_round") or {}
        key, current_ref, meta = resolve(fix.get("parent_ref") or ref, debt.get("task_id"))
        pending[key] = (current_ref, meta, debt)

    for key in sorted(attempts.keys() | pending.keys()):
        ref, meta, evidence = pending[key] if key in pending else attempts[key]
        if key in existing or (key not in pending and str(meta.get("status", "")).lower() in TASK_TERMINAL):
            continue
        attempt = attempts[key][2] if key in attempts else {}
        # Keep a later recorded attempt bound to the slot even when an
        # older execution still has outstanding debt on the same card.
        if evidence.get("opened_at") and (attempt.get("at") or "") > evidence["opened_at"]:
            evidence = attempt
        execution_id = evidence.get("execution_id")
        revision = evidence.get("revision") or evidence.get("task_revision")
        if not revision and execution_id and execution_id == attempt.get("execution_id"):
            revision = attempt.get("revision")
        db.add(LazyUsageWorkItem(owner=owner, repo_id=key[0], task_id=key[1], task_ref=ref,
                                 revision=revision or "", execution_id=execution_id,
                                 requires_review=_review_required(meta), requires_deployment=_requires_deployment(meta),
                                 stage="legacy_acceptance" if _legacy_wip_acceptance(meta) else "execution"))


def _wip_wait_gate(meta, repo_id, approved_scopes):
    gate = meta.get("protected_gate")
    if isinstance(gate, str) and gate in WIP_PROTECTED_GATES:
        return gate
    gate = meta.get("owner_gate_class")
    if (isinstance(gate, str) and gate in WIP_PROTECTED_GATES and meta.get("approval_required") is True
            and (repo_id, str(meta.get("task_id") or ""), approval_scope(meta)) not in approved_scopes
            and not _approval_valid(meta)):
        return gate
    return None


def park_work_item(db, owner, task_ref, evidence, next_step, exception=None):
    if not owner or owner == "api-token":
        raise RunError(403, "parking requires an authenticated owner")
    fields = (evidence, next_step) if exception is None else (evidence, next_step, exception)
    if not all(isinstance(value, str) and 0 < len(value.strip()) <= 1000 for value in fields):
        raise RunError(422, "parking requires bounded evidence, next step and any exception rationale")
    try:
        repo_id, _, _ = portfolio.parse_ref(task_ref)
    except ValueError as exc:
        raise RunError(422, "invalid owner card reference") from exc
    frontier = refresh_frontier([repo_id])
    record = next((candidate for candidate in frontier["records"] if candidate["ref"] == task_ref), None)
    if not record:
        raise RunError(409, "current owner card unavailable")
    policy = _lock_wip_policy(db, owner)
    if not policy.cap:
        raise RunError(409, "operator WIP cap is disabled")
    try:
        meta, body = _contract(frontier, record)
    except (OSError, ValueError, KeyError) as exc:
        raise RunError(409, "current owner card unavailable") from exc
    key = _wip_key(record, meta)
    item = db.get(LazyUsageWorkItem, (owner, *key))
    if item is None or item.state != "active":
        raise RunError(409, "only active unfinished cards can be parked")
    if str(meta.get("status", "")).lower() in TASK_TERMINAL:
        raise RunError(409, "current owner card is terminal")
    from src import owner_ledger
    gate = _wip_wait_gate(meta, repo_id, owner_ledger.approved_scopes(db, owner))
    if not gate:
        raise RunError(409, "current owner card has no evidenced protected wait")
    run = db.get(LazyUsageRun, item.run_id) if item.run_id else None
    execution = db.get(EstateExecution, item.execution_id) if item.execution_id else None
    if ((not item.run_id and not item.execution_id)
        or (run and run.checkpoint.get("wip_item") == list(key)
         and (run.checkpoint.get("in_flight_execution_id") or run.checkpoint.get("phase") == "preparing"))
        or (run and _concurrency(run) > 1 and any(
            child.context["wip_item"] == list(key) for child in _children(db, run)))
        or (item.execution_id and (execution is None or execution.lifecycle_state not in EXECUTION_TERMINAL
                                   or execution.worktree_resolution == "unresolved"))
        or (item.run_id and db.query(ParkLease.id).filter(
            ParkLease.session_id == item.run_id, ParkLease.repo_id == repo_id,
            ParkLease.status.in_(("active", "preparing"))).first())):
        raise RunError(409, "work item still has unsettled execution or lease ownership")
    parked = _wip_items(db, owner).filter_by(state="parked").count()
    if parked >= 2 and exception is None:
        raise RunError(409, "parked limit reached; an operator exception rationale is required")
    item.state = "parked"
    item.parking = {"blocker": gate, "evidence": evidence.strip(), "owner": owner,
                    "task_ref": task_ref, "revision": card_revision(meta, body),
                    "recheck_trigger": "owner card or approval records show the protected wait has cleared",
                    "next_step": next_step.strip(), "parked_at": utcnow_naive().isoformat()}
    if parked >= 2:
        item.parking_exceptions = [*item.parking_exceptions, {**item.parking, "rationale": exception.strip()}]
    db.commit()
    return wip_status(db, owner)


def _wip_shipment(item, execution, meta):
    """Require the exact delivery and any revision recovered for its admission."""
    if str(meta.get("status", "")).lower() not in {"done", "completed"}:
        return False, "owner_acceptance"
    if meta.get("protected_gate") or meta.get("blocked_by"):
        return False, "protected_wait"
    finalization = _json_record(execution.finalization_json)
    write = execution.executor == "codex-write" or execution.lease_id is not None
    head = finalization.get("commit_sha")
    if write and (execution.worktree_resolution != "finalized" or not merge_evaluator._sha(head)):
        return False, "finalization"
    decision = meta.get("acceptance_decision")
    if isinstance(decision, dict) and decision.get("execution_id") == execution.id and decision.get("outcome") == "not_yet":
        return False, "owner_acceptance"
    stage = "owner_acceptance"
    for evidence in _wip_records(meta, "acceptance_evidence"):
        if (not merge_evaluator._text(evidence.get("ref")) or evidence.get("execution_id") != execution.id
                or (item.revision and evidence.get("task_revision") != item.revision)
                or (write and evidence.get("commit_sha") != head)):
            continue
        merge = evidence.get("merge_sha")
        if write and not merge_evaluator._sha(merge):
            stage = "deployment" if stage == "deployment" else "merge"
            continue
        # A write requires a positive deployment disposition, since older
        # owner contracts can require deployment in their prose alone.
        if write or item.requires_deployment or _requires_deployment(meta):
            if (merge_evaluator._sha(merge) and evidence.get("deployed_sha") == merge
                    and merge_evaluator._text(evidence.get("deployment_ref"))):
                return True, "complete"
            if (not item.requires_deployment and not _requires_deployment(meta)
                    and evidence.get("deployment") == "not_required"
                    and merge_evaluator._text(evidence.get("deployment_ref"))):
                return True, "complete"
            stage = "deployment"
            continue
        return True, "complete"
    return False, stage


def _update_wip_stage(item, execution, meta):
    if _legacy_wip_acceptance(meta):
        item.stage = "legacy_acceptance"
        return
    if execution is None or execution.repo_id != item.repo_id or execution.lifecycle_state not in EXECUTION_TERMINAL:
        if meta and item.stage == "legacy_acceptance":
            item.stage = "execution"
        return
    finalization = _json_record(execution.finalization_json)
    head = finalization.get("commit_sha")
    result = _json_record(execution.result_json)
    if _verification_recorded({"verification_evidence": _wip_records(meta, "verification_evidence")}, head):
        result["deterministic_gate"] = "pass"
    reviews = [entry for entry in _wip_records(meta, "review_evidence")
               if (entry.get("commit_sha") == head if head else entry.get("execution_id") == execution.id)]
    review_meta = {**meta, "review_evidence": reviews}
    if item.requires_review:
        review_meta["verification_route"] = "INDEPENDENT"
    accepted, shipping_stage = _wip_shipment(item, execution, meta)
    wrote = execution.executor == "codex-write" or execution.lease_id is not None
    stages = evidence_stages({"lifecycle_state": execution.lifecycle_state}, result, {"delivered": accepted},
                             review_meta, author_provider=execution.provider,
                             finalization=({**finalization, "finalized": execution.worktree_resolution == "finalized"}
                                           if wrote else None))
    if stages["complete"]:
        item.state = item.stage = "complete"
    elif stages["execution"]["status"] != "succeeded":
        item.stage = "execution_failed"
    elif wrote and execution.worktree_resolution != "finalized":
        item.stage = "finalization"
    elif stages["verification"]["status"] != "pass":
        item.stage = "verification"
    elif stages["review"]["status"] not in {"recorded", "not_required"}:
        item.stage = "independent_review"
    else:
        item.stage = shipping_stage


def _reconcile_wip(db, run, frontier):
    policy = db.get(LazyUsageWipPolicy, run.created_by)
    if policy is None:
        return None
    policy = _lock_wip_policy(db, run.created_by)
    rows = _wip_items(db, run.created_by).all()
    other_repos = sorted({row.repo_id for row in rows if row.repo_id not in run.repo_scope})
    if other_repos:
        other = refresh_frontier(other_repos)
        frontier = {**frontier, "records": frontier["records"] + other["records"],
                    "roots": {**frontier["roots"], **other["roots"]}}
    for row in rows:
        meta, _ = _wip_card(row, frontier)
        execution = db.get(EstateExecution, row.execution_id) if row.execution_id else None
        _update_wip_stage(row, execution, meta)
    states = {(row.repo_id, row.task_id): row.state for row in rows if row.state != "complete"}
    cap = policy.cap
    db.commit()
    return (cap, states) if cap else None


def _reserve_wip(db, run, record, meta, revision, frontier):
    if run.created_by == "api-token":
        return None, None
    policy = _lock_wip_policy(db, run.created_by)
    key = _wip_key(record, meta)
    item = db.get(LazyUsageWorkItem, (run.created_by, *key), populate_existing=True)
    if item and item.state == "parked":
        current, current_revision = _wip_card(item, frontier)
        if not current or _wip_wait_gate(current, item.repo_id, _LEDGER_APPROVALS) or (
                not record.get("fix_round_id") and current_revision != revision):
            return None, "protected_wait"
    if policy.cap and (item is None or item.state != "active"):
        if _wip_items(db, run.created_by).filter_by(state="active").count() >= policy.cap:
            return None, "max_active_work_items_per_operator"
    ref = record.get("wip_parent_ref") or record["ref"]
    if item is None:
        item = LazyUsageWorkItem(owner=run.created_by, repo_id=key[0], task_id=key[1],
                                 revision=revision, task_ref=ref, state="active", stage="reserved")
        db.add(item)
    elif item.state == "complete":
        item.revision, item.stage, item.execution_id = revision, "reserved", None
        item.requires_review = item.requires_deployment = False
    item.task_ref, item.state, item.run_id = ref, "active", run.id
    return list(key), None


def _bind_wip_execution(db, run, meta, revision, execution_id):
    key = run.checkpoint.get("wip_item")
    if key:
        item = db.get(LazyUsageWorkItem, (run.created_by, *key))
        prior = db.get(EstateExecution, item.execution_id) if item.execution_id else None
        if not run.checkpoint.get("dispatch_write") and prior and prior.lease_id:
            # An advisory substep of this card cannot replace its delivery.
            return
        item.revision, item.execution_id, item.stage = revision, execution_id, "execution"
        item.requires_review = item.requires_review or _review_required(meta)
        item.requires_deployment = item.requires_deployment or _requires_deployment(meta)


def candidate_evidence(frontier, run):
    """Compact per-candidate feasibility for the coordinator (bounded, no prose)."""
    out, feasible = [], 0
    for record in _ordered(frontier)[:MAX_ASSESSED]:
        if feasible >= MAX_FEASIBLE_SHOWN:
            break
        try:
            verdict = _assess(frontier, run, record)
        except Exception as exc:
            verdict = {"ref": record["ref"], "kind": None, "delivers": False, "ok": False,
                       "blocker": "assessment_" + type(exc).__name__, "meta": {}}
        entry = (run.checkpoint.get("ledger") or {}).get(record["ref"]) or {}
        out.append({"ref": record["ref"], "kind": verdict["kind"], "feasible": verdict["ok"],
                    "delivers": verdict["delivers"], "blocker": verdict["blocker"],
                    "title": str(verdict.get("title") or "")[:80],
                    "verification_route": verdict["meta"].get("verification_route"),
                    "approval_required": verdict["meta"].get("approval_required"),
                    "last_outcome": entry.get("outcome")})
        feasible += 1 if verdict["ok"] else 0
    return out


def _development_inputs(frontier):
    @cache
    def inventory():
        return development.snapshot(frontier["roots"])

    @cache
    def pull_requests(repo):
        return development.pr_inventory(estate_router._load_yaml("repositories"), repo)

    return inventory, pull_requests


def _wip_denial(run, reason):
    return {"reason": reason, "run_id": run.id, "at": utcnow_naive().isoformat()}


def _choose(frontier, run, plan=None):
    # Re-read owner outcomes even for tasks that no longer need dispatch.
    # Absence alone never resolves debt; the done card must be read explicitly.
    for task_ref in dict.fromkeys(d.get("task_ref") for d in run.checkpoint.get("owed_reviews", [])):
        if task_ref:
            rid, _, _ = portfolio.parse_ref(task_ref)
            acceptance = _owner_task_status({"repo_id": rid, "task_ref": task_ref}, frontier)
            _reconcile_review_debts(run, task_ref, acceptance=acceptance)
            _resolve_met_debts(run, task_ref, frontier)
    skipped = frontier.get("_selection_skips", {})
    denials = {}
    generated = []
    holds = {}

    def generated_hold(record):
        repo = record["repo_id"]
        if repo not in holds:
            read_inventory, pull_requests = frontier.get("_development_inputs") or _development_inputs(frontier)
            inventory, warnings = read_inventory()
            holds[repo] = development.admission(repo, inventory, warnings, pull_requests)
        return holds[repo]

    chosen = None
    ordered = _ordered(frontier, plan)
    cap, states = frontier.get("_wip") or (0, {})
    if cap:
        ordered.sort(key=lambda record: {"active": 0, "parked": 1}.get(
            states.get(_wip_key(record, record)), 2))
    at_cap = cap and sum(state == "active" for state in states.values()) >= cap
    for record in ordered:
        try:
            verdict = _assess(frontier, run, record)
        except Exception as exc:
            skipped[record["ref"]] = "assessment_" + type(exc).__name__
            continue
        key = _wip_key(record, verdict["meta"])
        state = states.get(key)
        if state == "parked" and _wip_wait_gate(verdict["meta"], key[0], _LEDGER_APPROVALS):
            skipped[record["ref"]] = denials[record["ref"]] = "protected_wait"
            continue
        if verdict["ok"]:
            if at_cap and state != "active":
                skipped[record["ref"]] = denials[record["ref"]] = "max_active_work_items_per_operator"
                continue
            if development.generated(verdict["meta"]):
                if state is None:
                    generated.append((record, verdict))
                    continue
                hold = generated_hold(record)
                if hold:
                    skipped[record["ref"]] = hold
                    continue
            chosen = record, verdict
            break
        skipped[record["ref"]] = verdict["blocker"]
        if verdict["blocker"] == "protected_handoff":
            entry = (run.checkpoint.get("ledger") or {}).get(record["ref"]) or {}
            if entry.get("revision") != verdict["revision"] or entry.get("outcome") != "protected_handoff":
                # Recorded once as a human action; never dispatched to a model.
                _ledger_put(run, record["ref"], verdict["revision"], "protected_handoff", "protected_handoff")
    if chosen is None and generated:
        for record, verdict in generated:
            hold = generated_hold(record)
            if hold:
                skipped[record["ref"]] = hold
                continue
            chosen = record, verdict
            break
    _checkpoint(run, skipped=dict(list(skipped.items())[:40]))
    if cap or "wip_denials" in (run.checkpoint or {}):
        _checkpoint(run, wip_denials={ref: _wip_denial(run, reason)
                                      for ref, reason in list(denials.items())[:40]} if at_cap else {})
    if chosen is None:
        return None
    record, verdict = chosen
    return (record, verdict["meta"], verdict["task"], verdict["write"], verdict["host"],
            verdict["provider"], verdict["revision"], verdict["kind"], verdict["scope"])


def _stage_development(frontier, run, skips, inputs):
    read_inventory, pull_requests = inputs
    inventory, warnings = read_inventory()
    candidates, refused = development.plan(inventory, warnings, skips, run.checkpoint, pull_requests)
    reports = []
    output = frontier["roots"].get("odysseus")
    if output is not None:
        for repo in frontier["roots"]:
            report = development.triage(repo, inventory, warnings.get(repo, ()))
            if report["proposals"] or report["warnings"] or (output / development.OUTPUT / repo / "inbox.json").exists():
                reports.append(report)
    return candidates, refused, reports


def preempt_development_at_checkpoint(run):
    """An advisor checkpoint can withdraw suggestions. It cannot run the new owner task."""
    if not run.checkpoint.get("development_proposals") or _pending(run):
        return
    try:
        frontier = refresh_frontier(run.repo_scope)
    except (OSError, ValueError):
        return
    for record in _ordered(frontier):
        try:
            verdict = _assess(frontier, run, record)
        except Exception:
            continue
        if verdict["ok"] and not development.generated(verdict["meta"]):
            _checkpoint(run, development_proposals=[], development_refusals={})
            break


def _failure(run, cause, scope=None):
    """Record one failed attempt.

    The repeat signature is task + revision + cause. Different tasks (or one
    task whose card changed) sharing a status or an error class are separate
    failures; only the same task, revision and cause in a row is a repeat.
    """
    parts = [str(scope[0]), str(scope[1])] if scope else []
    digest = hashlib.sha256("|".join([*parts, cause]).encode()).hexdigest()
    counters = dict(run.counters)
    counters["no_delivery_turns"] += 1
    counters["repeated_failures"] = counters["repeated_failures"] + 1 if counters.get("last_failure_signature") == digest else 1
    counters["last_failure_signature"] = digest
    run.counters = counters


def _no_delivery(run):
    """A successful execution that did not deliver: a no-delivery turn, never a
    failure. It also ends any repeated-failure streak."""
    counters = dict(run.counters)
    counters["no_delivery_turns"] += 1
    counters["repeated_failures"] = 0
    counters["last_failure_signature"] = None
    run.counters = counters


def _task_scope(run):
    """The task an in-flight attempt belongs to, or None while still selecting."""
    cp = run.checkpoint or {}
    if cp.get("phase") in {"preparing", "dispatching", "observing"} and cp.get("task_ref"):
        return cp["task_ref"], cp.get("task_revision")
    return None


def _ledger_put(run, task_ref, revision, kind, outcome, execution_id=None, *, delivery_sha=None, author=None,
                context=None):
    ledger = dict(run.checkpoint.get("ledger") or {})
    ledger[task_ref] = {"revision": revision, "kind": kind, "outcome": outcome,
                        "execution_id": execution_id, "at": utcnow_naive().isoformat()}
    cp = run.checkpoint if context is None else context
    provenance = cp.get("dispatch_zotero_snapshot")
    if execution_id and provenance:
        ledger[task_ref]["zotero_snapshot"] = provenance
    if delivery_sha:
        ledger[task_ref].update(delivery_sha=delivery_sha, author_provider=author, run_id=run.id)
        if cp.get("dispatch_fix_round"):
            ledger[task_ref]["fix_round"] = cp["dispatch_fix_round"]
    if len(ledger) > LEDGER_MAX:
        for ref in sorted(ledger, key=lambda r: ledger[r].get("at") or "")[:len(ledger) - LEDGER_MAX]:
            del ledger[ref]
    _checkpoint(run, ledger=ledger)


def _prior_runs(db, scope, owner=None, *, for_wip=False):
    query = db.query(LazyUsageRun).filter(LazyUsageRun.state.in_(TERMINAL))
    if owner is not None:
        query = query.filter(LazyUsageRun.created_by == owner)
    query = query.order_by(LazyUsageRun.started_at.desc())
    candidates = query.all() if for_wip else query.limit(HISTORY_SCAN_ROWS).all()
    matching = [old for old in candidates if set(old.repo_scope or []) & set(scope)]
    return matching if for_wip else matching[:HISTORY_RUNS]   # newest first


def _inherited_pr_visibility(db, scope, owner):
    visibility = {}
    for old in _prior_runs(db, scope, owner):
        ledger = (old.checkpoint or {}).get("pull_request_ledger") or {}
        for repo in scope:
            if repo in ledger and repo not in visibility:
                visibility[repo] = {**ledger[repo], "error": "startup_reconciliation_pending"}
    return visibility


def _stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _inherited_settlements(db, scope, owner=None, *, prior=None):
    """Tombstones (settled or superseded cards) from the recent runs, newest decision wins."""
    settled = {}
    for old in reversed(_prior_runs(db, scope, owner) if prior is None else prior):
        cp = old.checkpoint or {}
        for key, entry in (cp.get("settled_reviews") or {}).items():
            if isinstance(entry, dict):
                settled[key] = dict(entry)
        for record in cp.get("review_supersessions") or []:
            if isinstance(record, dict) and record.get("task_ref"):
                settled[_task_key(record["task_ref"])] = {"at": record.get("at"), "status": "superseded",
                                                          "basis": "owner_supersession"}
    if prior is not None:
        return settled
    newest = sorted(settled, key=lambda k: settled[k].get("at") or "")[-SETTLED_MAX:]
    return {key: settled[key] for key in newest}


def _inherited_history(db, scope, owner=None, *, for_wip=False):
    """Carry results and acceptance debt across activations (newest wins).

    Ledger entries only suppress re-dispatch of an unchanged revision inside the reuse
    windows above; they never block a changed card or a due retry.

    Debt is different: each run's final `owed_reviews` is the authoritative state of the
    repositories it covered, so a repository's debt is taken from the NEWEST run that
    covered it, never merged with older runs (merging resurrected debt a newer run had
    already reconciled). A tombstone newer than a debt's `opened_at` also removes it, so
    a card moved ready -> done cannot reappear from any copy.
    """
    prior = _prior_runs(db, scope, owner, for_wip=for_wip)
    ledger = {}
    in_scope = lambda ref: isinstance(ref, str) and ref.split(":", 1)[0] in scope
    for old in reversed(prior):
        cp = old.checkpoint or {}
        at = (old.finished_at or old.started_at or utcnow_naive()).isoformat()
        for ref, revision in (cp.get("attempted") or {}).items():
            if in_scope(ref):
                ledger[ref] = {"revision": revision, "kind": None, "outcome": "attempted_legacy",
                               "execution_id": None, "at": at}
        for ref, entry in (cp.get("ledger") or {}).items():
            if in_scope(ref) and isinstance(entry, dict):
                ledger[ref] = dict(entry)
    authority = {}
    for old in prior:                                   # newest first
        for repo in old.repo_scope or []:
            if repo in scope:
                authority.setdefault(repo, old)
    settled = _inherited_settlements(db, scope, owner, prior=prior if for_wip else None)
    owed = {}
    for repo, old in authority.items():
        for debt in (old.checkpoint or {}).get("owed_reviews") or []:
            ref = debt.get("task_ref")
            if not (isinstance(ref, str) and ref.split(":", 1)[0] == repo):
                continue
            tomb = settled.get(_task_key(ref))
            opened, closed = _stamp(debt.get("opened_at")), _stamp((tomb or {}).get("at"))
            # A tombstone clears what the owner was asked for; evidence gaps (verification,
            # independent review, finalisation) outlive acceptance until met or superseded.
            if (tomb is not None and not _evidence_gap(debt)
                    and (opened is None or closed is None or closed >= opened)):
                continue
            owed[(_task_key(ref), _debt_gate(debt))] = dict(debt)
        for debt in (old.checkpoint or {}).get("owed_reviews") or []:
            if not debt.get("task_ref") and debt.get("task_id"):
                # Pre-upgrade debts carry only a task_id: keep them rather than lose them silently.
                owed.setdefault((debt["task_id"], _debt_gate(debt)), dict(debt))
    if for_wip:
        return ledger, list(owed.values())
    newest = sorted(ledger, key=lambda r: ledger[r].get("at") or "")[-LEDGER_MAX:]
    return {ref: ledger[ref] for ref in newest}, list(owed.values())


# Independent reviewers must come from another model family than the author.
FAMILIES = (("codex", "openai"), ("openai", "openai"), ("gpt", "openai"), ("sol", "openai"), ("terra", "openai"),
            ("luna", "openai"), ("astra", "openai"), ("claude", "anthropic"), ("anthropic", "anthropic"),
            ("opus", "anthropic"), ("sonnet", "anthropic"), ("haiku", "anthropic"), ("fable", "anthropic"),
            ("glm", "zhipu"), ("zai", "zhipu"), ("local", "local"), ("qwen", "local"))
APPROVING = frozenset({"approve", "approved", "pass", "accepted"})


def _family(name):
    """Model family of an alias, or None when it is not recognised (which can never count as
    independent: an unknown reviewer fails closed rather than passing as another family)."""
    text = str(name or "").strip().lower()
    return next((family for key, family in FAMILIES if key in text), None)


def _review_required(meta):
    return "INDEPENDENT" in str(meta.get("verification_route") or "").upper()


def evidence_stages(view, result, acceptance, meta, *, author_provider=None, finalization=None):
    """Four separate pieces of evidence; none stands in for another.

    1. execution:     the worker/provider run finished successfully (it says nothing about quality);
    2. verification:  a deterministic check passed (the router gate). A finalised commit,
                      exit code and non-empty prose are NOT checks;
    3. review:        where the card's route demands it, an approving review by ANOTHER model family;
    4. acceptance:    the owner card is done with acceptance evidence.
    `complete` needs every required stage."""
    result = result or {}
    ok = (view or {}).get("lifecycle_state") == "succeeded" and result.get("ok") is True
    execution = {"status": "succeeded" if ok else "failed", "state": (view or {}).get("lifecycle_state")}
    gate = result.get("deterministic_gate") or result.get("verification_outcome")
    if not ok:
        verification = {"status": "fail", "basis": "execution_failed"}
    elif finalization is not None and finalization.get("scope_violations"):
        verification = {"status": "fail", "basis": "scope_violation",
                        "scope_violations": list(finalization["scope_violations"])}
    elif finalization is not None and not finalization.get("finalized"):
        verification = {"status": "fail", "basis": "finalization_failed"}
    elif finalization is not None and not finalization.get("committed"):
        verification = {"status": "unverified", "basis": "nothing_committed"}
    elif gate == "pass":
        verification = {"status": "pass", "basis": "deterministic_gate"}
    elif gate:
        verification = {"status": "fail", "basis": "deterministic_gate"}
    else:
        verification = {"status": "unverified", "basis": "no_deterministic_check"}
    if not _review_required(meta or {}):
        review = {"status": "not_required"}
    else:
        author = _family(author_provider) if author_provider else None
        review = {"status": "required"}
        for entry in (meta or {}).get("review_evidence") or []:
            if (not isinstance(entry, dict) or str(entry.get("verdict", "")).lower() not in APPROVING
                    or not entry.get("reviewer_provider")):
                continue
            reviewer = _family(entry["reviewer_provider"])
            if author is None or reviewer is None:
                continue
            if reviewer == author:
                review = {"status": "not_independent", "reviewer": entry["reviewer_provider"]}
                continue
            review = {"status": "recorded", "reviewer": entry["reviewer_provider"], "ref": entry.get("ref")}
            break
    accepted = bool(acceptance.get("delivered"))
    stages = {"execution": execution, "verification": verification, "review": review,
              "acceptance": {"status": "accepted" if accepted else "pending",
                             "owner_status": acceptance.get("status")}}
    stages["complete"] = (ok and verification["status"] == "pass" and
                          review["status"] in {"not_required", "recorded"} and accepted)
    return stages


def _reported_usage(result):
    """Worker boundary totals, including children/restarts; never parse model prose."""
    usage = result.get("usage") or (result.get("execution") or {}).get("usage")
    if (not isinstance(usage, dict) or
            any(type(usage.get(k)) is not int or usage[k] < 0 for k in ("paid_calls", "tool_calls"))):
        return None
    return usage


def _reported_usage_dict(*results):
    """The best provider usage report among the candidate results.

    A report that covers both sides of a call wins (largest first); otherwise the largest fragment, so a
    tokenless or smaller fragment in one result can never shadow a better report in another."""
    best, best_rank = None, (-1, -1)
    for result in results:
        usage = (result or {}).get("provider_usage")
        if not isinstance(usage, dict) or not usage:
            continue
        measured, assumed = coordinator.usage_tokens(usage, 0)
        rank = (1 if measured else 0, measured or assumed)
        if rank > best_rank:
            best, best_rank = usage, rank
    return best


def _charge_tokens(run, result, provider_result, context=None):
    """Meter tokens once per execution: measured where FULLY reported, else a conservative estimate.

    A fully reported call is always charged as measured, whatever route produced it (the router may escalate
    a read-only task to a paid model). A dispatch that used a paid provider but reported nothing is never
    charged zero, and a partial report (one side of the call only) is charged at least the estimate (Sol
    review of #297, GLM-5.3 review of this fix)."""
    cp = run.checkpoint if context is None else context
    estimate = UNMEASURED_WRITE_TOKEN_ESTIMATE if cp.get("dispatch_write") else UNMEASURED_TOKEN_ESTIMATE
    measured, assumed = coordinator.usage_tokens(_reported_usage_dict(provider_result, result), estimate)
    if measured:
        _charge(run, tokens_measured=measured)
    elif cp.get("dispatch_provider") and assumed:
        _charge(run, tokens_assumed=assumed)


def _finalize_owned(db, run, execution_id, context=None):
    """The backend finalises its own successful write: commit the in-scope worktree changes on
    the leased task branch, with the card's scope and an execution trailer. No controller step.
    Idempotent: a finalised execution answers `already_finalized`."""
    cp = run.checkpoint if context is None else context
    lease = cp.get("lease")
    if not lease:
        return {"finalized": False, "reason": "no lease recorded for this write"}
    scope = cp.get("write_scope") or {}
    if not scope.get("allowed"):
        return {"finalized": False, "reason": "write_scope_missing"}
    _charge(run, tool_calls=1)
    db.commit()
    try:
        outcome = estate_write_lane.finalize_execution(
            execution_id=execution_id, repo_id=lease["repo_id"], host_id=lease["host_id"],
            commit_message=f"task({cp.get('current_task_id')}): {cp.get('task_title') or 'lazyusage delivery'}",
            allowed_paths=scope.get("allowed"), denied_paths=scope.get("denied"))
    except Exception as exc:       # never store exception text: it can carry a task prompt
        outcome = {"finalized": False, "reason": "finalize_raised_" + type(exc).__name__}
    db.expire_all()
    if not outcome.get("finalized"):
        recorded = _execution_finalization(run, execution_id)
        if recorded is not None:
            # Another observer (/stop and the lifecycle tick can both see the same success) finalised it first:
            # report that finalisation, with its persisted commit, not a failure.
            keep = {k: recorded.get(k) for k in ("committed", "adopted", "commit_sha", "parent_sha", "push",
                                                  "scope_violations") if k in recorded}
            return {**keep, "finalized": True, "already_finalized": True}
    return outcome


def _json_record(value):
    """A persisted JSON column value (text or already a dict) as a dict; anything else is empty."""
    if isinstance(value, dict):
        return dict(value)
    try:
        data = json.loads(value) if isinstance(value, (str, bytes)) and value else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _execution_finalization(run, execution_id):
    """The persisted finalisation record of an execution that is already `finalized`, else None."""
    from sqlalchemy.orm import object_session
    session = object_session(run)
    if not execution_id or session is None:
        return None
    row = session.get(EstateExecution, execution_id)
    if row is None:
        return None
    session.refresh(row)
    if row.worktree_resolution != "finalized":
        return None
    return _json_record(row.finalization_json)


def _recover_failed_write(db, run, execution_id):
    """A write whose execution ended without a finalised result (provider refusal, timeout, crash)
    leaves its execution `unresolved`, which makes the lease unreleasable. The backend clears that
    itself through the governed recovery path, which proves writer quiescence and a CLEAN worktree
    first; anything dirty (possible partial work) is refused and stays visible as a debt."""
    row = db.get(EstateExecution, execution_id)
    if row is None:
        return {"recovered": False, "code": "no_execution_row"}
    db.refresh(row)
    if row.worktree_resolution != "unresolved":
        return {"recovered": True, "already": True, "resolution": row.worktree_resolution}
    _charge(run, tool_calls=1)
    db.commit()
    try:
        outcome = estate_write_lane.recover_execution_lease(
            execution_id, lease_id=row.lease_id, host_id=row.host_id, repo_id=row.repo_id,
            branch=row.branch, worktree_path=row.worktree_path)
    except Exception as exc:
        outcome = {"recovered": False, "code": "recover_raised_" + type(exc).__name__}
    db.expire_all()
    return outcome


def _recover_orphan_leases(db, run):
    """Restart recovery: leases a finished activation left behind (an unresolved failed execution, or
    a plain unreleased lease) are cleared before this activation selects work. Only leases created by
    a lazyusage activation that is now terminal are considered; a live activation's lease is never touched."""
    scope = list(run.repo_scope or [])
    candidates = db.query(ParkLease).filter(ParkLease.status == "active", ParkLease.repo_id.in_(scope),
                                            ParkLease.session_id.isnot(None)).all()
    sessions = {lease.session_id for lease in candidates}
    terminal = ({rid for (rid,) in db.query(LazyUsageRun.id).filter(LazyUsageRun.id.in_(sessions),
                                                                    LazyUsageRun.state.in_(TERMINAL))}
                if sessions else set())
    recovered = list(run.checkpoint.get("recovered_leases") or [])
    tried = {entry.get("lease_id") for entry in recovered}
    # Only leases of finished lazyusage activations (never an operator's or a live run's), and each
    # lease at most once per activation: a lease that cannot be recovered (dirty worktree) must not
    # drain this run's budget by being retried on every selection pass.
    leases = [lease for lease in candidates if lease.session_id in terminal and lease.id not in tried]
    for lease in leases[:3]:
        rows = db.query(EstateExecution).filter(EstateExecution.lease_id == lease.id).all()
        if any(r.lifecycle_state in ("accepted", "running", "lost") for r in rows):
            continue
        lease_id, repo_id, host_id = lease.id, lease.repo_id, lease.host_id
        entry = {"lease_id": lease_id, "execution_id": None, "at": utcnow_naive().isoformat()}
        pending = [r for r in rows if r.worktree_resolution == "unresolved"]
        try:
            _charge(run, tool_calls=1)
            db.commit()
            if pending:
                entry["execution_id"] = pending[0].id
                outcome = estate_write_lane.recover_execution_lease(
                    pending[0].id, lease_id=lease_id, host_id=host_id, repo_id=repo_id,
                    branch=pending[0].branch, worktree_path=pending[0].worktree_path)
                entry["recovered"] = bool(outcome.get("recovered"))
                entry["code"] = outcome.get("code")
            else:
                park_lease_ops.release_repo(repo_id, host_id, expected_lease_id=lease_id)
                entry["recovered"] = True
        except Exception as exc:
            entry["recovered"] = False
            entry["code"] = type(exc).__name__
        db.expire_all()
        recovered.append(entry)
    if recovered != list(run.checkpoint.get("recovered_leases") or []):
        _checkpoint(run, recovered_leases=recovered[-20:])


def _quota_debt(run, result, *, context=None, execution_id=None):
    if result.get("ok") is True and not result.get("error"):
        return False
    health = result.get("provider_health") or estate_router._provider_outcome(result)
    if health.get("state") not in {"quota_exhausted", "rate_limited"}:
        return False
    cp = run.checkpoint if context is None else context
    # Keep the original provider diagnostic and *stated* retry time. An
    # assumed router cooldown is explicitly distinguished from a reset.
    error = result.get("error") or result.get("execution_error") or result.get("stderr") or health.get("reason")
    debt = {"task_id": cp.get("current_task_id"), "task_ref": cp.get("task_ref"),
            "gate": "verification", "opened_at": utcnow_naive().isoformat(),
            "execution_id": execution_id or cp.get("in_flight_execution_id"), "provider": result.get("provider"),
            "error": error, "retry_after": health.get("retry_after"),
            "retry_after_assumed": health.get("retry_after_assumed", False),
            "next_action": "retry_dependent_verification_after_provider_recovery"}
    _set_review_debts(run, [*run.checkpoint.get("owed_reviews", []), debt])
    return True


def verify_attempt(view, checkpoint):
    """Deterministic execution gate; task acceptance remains owner-controlled.

    A model's output alone cannot prove shipment. The worker must have
    passed the router's deterministic gate; owner status is re-read below.
    """
    result = view.get("result") or {}
    gate = result.get("deterministic_gate") or result.get("verification_outcome")
    return (view.get("lifecycle_state") == "succeeded" and result.get("ok") is True
            and gate == "pass")


def reconcile_task_status(checkpoint, view):
    """Re-read the canonical owner card; never move a card based on model prose.

    Writes/finalization/merge stay in the existing owner/lease path. Pending
    acceptance is recorded as debt, so another eligible task may proceed.
    The card's own metadata (verification route, recorded reviews) rides along as `_card`.
    """
    frontier = refresh_frontier([checkpoint["repo_id"]])
    status = _owner_task_status(checkpoint, frontier)
    return {**status, "_card": _card_meta(checkpoint, frontier)}


def _card_meta(checkpoint, frontier):
    """The task card's metadata wherever it now lives (its bucket changes when accepted)."""
    record = next((r for r in frontier["records"] if r["ref"] == checkpoint["task_ref"]), None)
    try:
        if record:
            return _contract(frontier, record)[0]
        root = frontier["roots"].get(checkpoint["repo_id"])
        if root:
            _, _, name = portfolio.parse_ref(checkpoint["task_ref"])
            queue = portfolio.queue_path(root, Path(portfolio.LAYOUT[checkpoint["repo_id"]][0]))
            return portfolio.split_card(portfolio.read_card(queue, "done", name))[0]
    except (OSError, ValueError, KeyError):
        pass
    return {}


def _request_merge_evaluation(run, stage_id):
    checkpoint = run.checkpoint or {}
    if stage_id not in (checkpoint.get("merge_ledger") or {}):
        pending = list(checkpoint.get("merge_evaluation_pending") or [])
        if stage_id not in pending:
            _checkpoint(run, merge_evaluation_pending=[*pending, stage_id])


def request_merge_sweep(db, run_id, owner, sweep_id):
    """Entry point for C3's sweep tick, using the same owner and run ledger."""
    if not isinstance(sweep_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sweep_id):
        raise RunError(422, "invalid sweep identifier")
    run = _load(db, run_id, owner)
    _request_merge_evaluation(run, pr_visibility.SWEEP_PREFIX + sweep_id)
    return _save(db, run)


def _pr_sweep_due(run, now):
    checkpoint = run.checkpoint or {}
    if (run.state not in {"requested", "running", "paused"} or checkpoint.get("pause_reason") == "operator"
            or checkpoint.get("phase") not in (None, "idle") or _pending(run)
            or _budget_reason(run, skip_paid=True)):
        return False
    if any(key.startswith(pr_visibility.SWEEP_PREFIX) for key in checkpoint.get("merge_evaluation_pending") or []):
        return False
    due = _stamp((checkpoint.get("pr_sweep") or {}).get("next_due_at"))
    return due is None or now >= due


def _schedule_pr_sweep(db):
    # The lifecycle already owns periodic wakes. Claim the first and subsequent
    # slots on the run row so a restart observes the same pending stage.
    run = db.query(LazyUsageRun).filter(LazyUsageRun.state.in_(("requested", "running", "paused"))).first()
    now = utcnow_naive()
    if run is None or not _pr_sweep_due(run, now):
        db.commit()
        return
    run = _load(db, run.id)
    if _pr_sweep_due(run, now):
        stage_id = pr_visibility.PERIODIC_SWEEP_PREFIX + now.strftime("%Y%m%dT%H%M%S%f")
        _request_merge_evaluation(run, stage_id)
        _charge(run, tool_calls=1)
    db.commit()


def _merge_cards(repo_scope, ledger, run_id):
    frontier = refresh_frontier(repo_scope)
    delivered = sorted(((ref, entry) for ref, entry in ledger.items() if entry.get("delivery_sha")),
                       key=lambda item: item[1].get("at", ""))
    deliveries = {_task_key((entry.get("fix_round") or {}).get("parent_ref", ref)): entry for ref, entry in delivered}
    refs = {record["ref"] for record in frontier["records"]}
    active_keys = {_task_key(ref) for ref in refs}
    for ref, entry in delivered:
        parent = (entry.get("fix_round") or {}).get("parent_ref", ref)
        if _task_key(parent) not in active_keys:
            refs.add(parent)
    cards = {}
    for ref in sorted(refs):
        repo_id = ref.split(":", 1)[0]
        if repo_id not in repo_scope:
            continue
        card = _card_meta({"task_ref": ref, "repo_id": repo_id}, frontier)
        card = {**card, "_fix_parent_revision": card_revision(card, "")}
        delivery = deliveries.get(_task_key(ref))
        if delivery:
            card = {**card, "delivery_sha": delivery["delivery_sha"],
                    "current_delivery": delivery.get("run_id") == run_id,
                    "author_provider": delivery.get("author_provider")}
            if delivery.get("fix_round"):
                card.setdefault("linked_pr", delivery["fix_round"]["pull_request"])
        if card.get("linked_pr") or card.get("pull_request_url") or delivery:
            cards.setdefault(repo_id, {})[ref] = card
    return cards


def _merge_history(db, owner):
    rows = (db.query(LazyUsageRun.id, LazyUsageRun.checkpoint).filter_by(created_by=owner)
            .order_by(LazyUsageRun.id))
    return {run_id: cp["merge_ledger"] for run_id, cp in rows if isinstance(cp, dict) and "merge_ledger" in cp}


class _ResidualDecisionPending(Exception):
    pass


def _convert_fix(db, run_id, stage_id, repo_id, pr, ref, card, review, outcome, merge_eligibility):
    evidence = fix_rounds.packet(repo_id, pr, review, outcome)
    if evidence is None:
        return fix_rounds.park(outcome, "sol_residuals_or_diff_unusable")
    prefix, judge_id = fix_rounds.identifiers(evidence)
    packet_digest = fix_rounds._hash(evidence["residuals"], evidence["files"])
    host, qualified = estate_router.current_host_id(), False
    if host and db.get(RoutingDecision, judge_id) is None:
        qualified = estate_router.provider_allows_dispatch("claude").get("allowed") and any(
            worker["host_id"] == host and worker["eligible"] and "claude" in worker["qualified_executors"]
            for worker in estate_router.eligible_hosts(repo_id)
        )
    run = _load(db, run_id)
    row = db.get(RoutingDecision, judge_id)
    if row is not None:
        stored = fix_rounds.record_data(row)
        opened = _stamp(stored["opened_at"])
        running = row.status == "running" and opened and (utcnow_naive() - opened).total_seconds() < fix_rounds.JUDGE_TIMEOUT + 30
        db.commit()
        if running:
            raise _ResidualDecisionPending
        if stored["owner"] != run.created_by or row.status == "fix_superseded":
            return fix_rounds.park(outcome, "residual_judge_scope_unavailable", judge_attempt_id=judge_id)
        if stored["packet_digest"] != packet_digest:
            return fix_rounds.park(outcome, "residual_evidence_changed", judge_attempt_id=judge_id)
        cached = stored.get("outcome")
        if cached and cached["action"] == "MERGE" and merge_eligibility["action"] != "MERGE":
            return fix_rounds.park(outcome, merge_eligibility["reason"], judge_id=judge_id)
        if cached:
            return {**cached, "suite_run_id": outcome["suite_run_id"]}
        return fix_rounds.park(outcome, "residual_judge_result_unavailable", judge_attempt_id=judge_id)

    budgets, counters = _effective_budgets(run), run.counters or {}
    timeout = min(fix_rounds.JUDGE_TIMEOUT, budgets["max_seconds"] - (utcnow_naive() - run.started_at).total_seconds())
    if (not qualified or
            any(os.environ.get(key) for key in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL"))):
        db.commit()
        return fix_rounds.park(outcome, "residual_judge_route_unavailable")
    if (run.state not in {"running", "requested"} or (run.checkpoint or {}).get("phase") != "idle" or
            stage_id not in (run.checkpoint or {}).get("merge_evaluation_pending", []) or
            _budget_reason(run) or timeout < 1 or _pending(run) or any((run.checkpoint or {}).get(key) for key in (
                "usage_accounting_pending", "usage_accounting_pending_ids", "lease_release_debt", "lease")) or
            counters.get("tokens_measured", 0) + counters.get("tokens_assumed", 0) +
            coordinator.COORDINATOR_TOKEN_ESTIMATE > budgets["max_tokens"]):
        db.commit()
        return fix_rounds.park(outcome, "residual_judge_activation_or_budget_unavailable")

    data = {key: value for key, value in evidence.items() if key not in {"files", "residuals"}}
    data.update(reason="residual_judge_running", owner=run.created_by, task_ref=ref,
                parent_revision=card.get("_fix_parent_revision"),
                opened_at=fix_rounds.created_at(), packet_digest=packet_digest)
    row = RoutingDecision(id=judge_id, task_class=fix_rounds.TASK_CLASS, host_id=host,
                          executor="claude", model_alias="opus", status="running", escalation_reason=json.dumps(data))
    db.add(row)
    _charge(run, paid_calls=1, tool_calls=1, tokens_assumed=coordinator.COORDINATOR_TOKEN_ESTIMATE)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return fix_rounds.park(outcome, "residual_judge_already_claimed", judge_attempt_id=judge_id)

    try:
        result = estate_router.execute_claude(fix_rounds.prompt(evidence), timeout=timeout, role="opus")
    except Exception:
        result = {}
    answer = fix_rounds.verdict(result, evidence)
    run = _load(db, run_id)
    row = db.get(RoutingDecision, judge_id)
    if result:
        coordinator._meter_tokens(run, result, reserved=True)
    row.concrete_model = result["concrete_model"] if answer else None
    if answer is None:
        converted = fix_rounds.park(outcome, "residual_judge_unavailable_or_unreadable", judge_attempt_id=judge_id)
    else:
        if answer != "ambiguous" and run.state in {"running", "requested"}:
            fix_rounds.supersede_ready(db, prefix, judge_id)
        converted = fix_rounds.resolve(evidence, outcome, merge_eligibility, judge_id=judge_id,
                                       judge_model=row.concrete_model, answer=answer,
                                       rounds=fix_rounds.rounds_used(db, prefix))
        if run.state not in {"running", "requested"}:
            converted = fix_rounds.park(outcome, "activation_paused_or_stopped", judge_id=judge_id,
                                        judge_model=row.concrete_model, judge_verdict=answer)
        elif converted["action"] == "FIX" and (not _allowed_paths(card) or
                                                  str(card.get("status", "")).lower() in TASK_TERMINAL or
                                                  _classify({"bucket": "ready", "repo_id": repo_id}, card) != "implementation"):
            converted = fix_rounds.park(outcome, "fix_parent_write_scope_unavailable", judge_id=judge_id,
                                        judge_model=row.concrete_model, judge_verdict=answer)
        elif converted["action"] == "FIX" and fix_rounds.dispatched_for_head(db, prefix, pr["head_sha"]):
            converted = fix_rounds.park(outcome, "fix_round_already_dispatched_for_head", judge_id=judge_id,
                                        judge_model=row.concrete_model, judge_verdict=answer)

    row.status = {"FIX": "fix_ready", "MERGE": "complete", "OWNER_TAP": "owner_tap", "PARK": "parked"}[converted["action"]]
    if row.status == "fix_ready":
        data["residuals"] = evidence["residuals"]
    row.escalation_reason = json.dumps({**data, "reason": converted["reason"], "outcome": converted})
    db.commit()
    return converted


def _fix_round_frontier(db, run, frontier):
    records, contracts = list(frontier["records"]), {}
    for row, data in fix_rounds.records(db, run.created_by, "fix_ready"):
        if data["repo_id"] not in run.repo_scope:
            continue
        parent = _card_meta({"task_ref": data["task_ref"], "repo_id": data["repo_id"]}, frontier)
        if card_revision(parent, "") != data["parent_revision"]:
            continue
        record, contract = fix_rounds.build_card(row, data, parent)
        record.update(wip_parent_ref=data["task_ref"],
                      wip_parent_id=_wip_key({"ref": data["task_ref"]}, parent)[1])
        records.append(record)
        contracts[record["ref"]] = contract
    return {**frontier, "records": records, "fix_round_contracts": contracts}


def _fix_dispatch_evidence(db, run, judge_id):
    row = db.get(RoutingDecision, judge_id)
    if row is None or row.status != "fix_ready":
        return None
    data = fix_rounds.record_data(row)
    if data["owner"] != run.created_by:
        return None
    repo_id, ref = data["repo_id"], data["task_ref"]
    ledger = (run.checkpoint or {}).get("ledger") or {}
    card = _merge_cards([repo_id], ledger, run.id).get(repo_id, {}).get(ref, {})
    if card.get("_fix_parent_revision") != data["parent_revision"]:
        return None
    stage = merge_evaluation_stage
    endpoint = f"repos/{data['repository']}/pulls/{data['pull_request']}"
    deadline = stage.monotonic() + stage.READ_BUDGET_SECONDS
    try:
        pr = stage._snapshot(stage._get(endpoint, deadline))
        if pr.get("head_sha") != data["head_sha"] or pr.get("state") != "open":
            return None
        pr = stage._observe_files(pr, endpoint, deadline, stage._get)
    except stage.ObservationError:
        return None
    now = datetime.now(timezone.utc)
    outcome = merge_evaluator.evaluate(repo_id, pr, card, merge_evaluator.load_policy(), now=now, family=_family,
                                       residual_hook=True)
    if outcome["action"] != "FIX" or outcome["review_verdict_id"] != data["review_verdict_id"]:
        return None
    review = merge_evaluator.current_review(card, pr["head_sha"], now)
    evidence = fix_rounds.packet(repo_id, pr, review, outcome)
    if evidence and fix_rounds._hash(evidence["residuals"], evidence["files"]) == data["packet_digest"]:
        return data
    return None


def _defer_fix_dispatch(db, run, ref, revision, reason, *, release=False):
    run = _load(db, run.id)
    if release:
        _release_owned_lease(db, run)
    if run.state != "running":
        return _save(db, run, phase="idle")
    attempted = {**run.checkpoint.get("attempted", {}), ref: revision}
    skipped = {**run.checkpoint.get("skipped", {}), ref: reason}
    return _save(db, run, phase="idle", attempted=attempted, skipped=skipped)


def _observe_merge_evaluation(db):
    # Inventory and compare on GitHub without holding a run-row lock. A
    # competing observer may read the same PRs but can only append once.
    pending = LazyUsageRun.checkpoint["merge_evaluation_pending"][0].as_string()
    run = (db.query(LazyUsageRun).filter(pending.isnot(None))
           .order_by(LazyUsageRun.started_at).first())
    if run is None:
        db.commit()
        return
    checkpoint = run.checkpoint or {}
    stage_id = checkpoint["merge_evaluation_pending"][0]
    periodic = stage_id.startswith(pr_visibility.PERIODIC_SWEEP_PREFIX)
    if periodic and (run.state in {"stop_requested", "stopping", "stopped"} or
                     checkpoint.get("pause_reason") == "operator"):
        # An owner pause retains the committed slot for resume. Stop retires
        # it without any more observations for that activation.
        run = _load(db, run.id)
        if run.state in {"stop_requested", "stopping", "stopped"}:
            pending = run.checkpoint.get("merge_evaluation_pending") or []
            _checkpoint(run, merge_evaluation_pending=[key for key in pending if key != stage_id])
        db.commit()
        return
    run_id, owner, repo_scope, ledger = run.id, run.created_by, run.repo_scope, checkpoint.get("ledger") or {}
    sweeping = stage_id.startswith(pr_visibility.PERIODIC_SWEEP_PREFIX)
    prior_pulls = checkpoint.get("pull_request_ledger") or {}
    policy = None
    try:
        policy = merge_evaluator.load_policy()
        grants = merge_control.granted_repos(db, owner, policy)
        histories = _merge_history(db, owner)
        db.commit()
        audit = merge_audit.verify(histories.values())
        cards = _merge_cards(repo_scope, ledger, run_id)
        if sweeping:
            batch, pulls = pr_visibility.observe(repo_scope, cards, policy, prior_pulls, family=_family)
        else:
            def convert(*args):
                return _convert_fix(db, run_id, stage_id, *args)

            batch = merge_evaluation_stage.evaluate_batch(repo_scope, cards, policy, family=_family,
                                                          visibility_ledger=prior_pulls, convert_fix=convert)
    except _ResidualDecisionPending:
        db.rollback()
        return
    except Exception:
        db.rollback()
        log.exception("Merge evaluation could not read its inputs")
        policy = None
        at = utcnow_naive().isoformat() + "+00:00"
        reason = "evaluation_inputs_unavailable"
        batch = {"mode": "dry-run", "at": at,
                 "events": [{"repo_id": repo_id, **merge_evaluator.decision("PARK", reason)}
                            for repo_id in repo_scope]}
        pulls = {repo: {**prior_pulls.get(repo, {}), "last_attempt_at": at, "error": reason} for repo in repo_scope}
    run = _load(db, run_id)
    pending = run.checkpoint.get("merge_evaluation_pending") or []
    if stage_id in pending:
        if policy is not None:
            if _merge_history(db, owner) != histories:
                audit = {**audit, "ok": False, "errors": {**audit["errors"], "merge_history_changed": 1}}
            batch = merge_control.fence_batch(batch, grants=merge_control.granted_repos(db, owner, policy),
                                              veto=merge_control.suspended(db, owner), audit=audit)
            _checkpoint(run, merge_control=batch["merge_control"])
        run.checkpoint = merge_evaluation_stage.append_batch(run.checkpoint, stage_id, batch)
        _checkpoint(run, merge_evaluation_pending=[key for key in pending if key != stage_id])
        if sweeping:
            sweep = run.checkpoint.get("pr_sweep") or {}
            at = utcnow_naive().replace(tzinfo=timezone.utc)
            complete = all(observed.get("error") is None and (repo != pr_visibility.PHD_REPO or
                           all("embedded_card_ids" in pr for pr in observed["pulls"].values()))
                           for repo, observed in pulls.items())
            _checkpoint(run, pull_request_ledger=pulls,
                        pr_sweep={"stage_id": stage_id, "last_attempt_at": at.isoformat(),
                                  "last_success_at": at.isoformat() if complete else sweep.get("last_success_at"),
                                  "next_due_at": (at + pr_visibility.INTERVAL).isoformat()})
    db.commit()


def _owner_task_status(checkpoint, frontier):
    record = next((r for r in frontier["records"] if r["ref"] == checkpoint["task_ref"]), None)
    if record:
        return {"delivered": False, "status": record.get("status", "unknown"),
                "reason": "owner acceptance still pending"}
    # A disappeared card might have moved anywhere. Explicitly read the
    # done card through the same safe reader, never infer delivery from absence.
    root = frontier["roots"].get(checkpoint["repo_id"])
    if root:
        _, _, name = portfolio.parse_ref(checkpoint["task_ref"])
        try:
            queue = portfolio.queue_path(root, Path(portfolio.LAYOUT[checkpoint["repo_id"]][0]))
            meta, _ = portfolio.split_card(portfolio.read_card(queue, "done", name))
            status = str(meta.get("status", "")).lower()
            if status in TASK_TERMINAL:
                delivered = status in {"done", "completed"} and bool(meta.get("acceptance_evidence"))
                return {"delivered": delivered, "status": status,
                        "reason": "owner acceptance evidence recorded" if delivered else "owner task is terminal"}
        except (OSError, ValueError):
            pass
    return {"delivered": False, "status": "unknown", "reason": "owner acceptance evidence unavailable"}


def _release_owned_lease(db, run, context=None):
    # Preserve the completed attempt's accounting before expiring ORM state
    # or entering the lease helper's separate serialized transaction.
    db.commit()
    lease = (run.checkpoint if context is None else context).get("lease")
    if not lease:
        return True
    if context is not None:
        run = _load(db, run.id)
    # Check exact id and ownership before the repo-based public helper. It
    # serializes release and refuses ANY unresolved execution (including lost).
    db.expire_all()
    row = db.get(ParkLease, lease["lease_id"])
    if row is None or row.status == "released":
        # Released outside this run (for example by the operator's governed `am recover`): the debt is settled too,
        # or `_unsettled` would block the advisor checkpoint for the rest of the activation.
        _checkpoint(run, lease=None, lease_release_debt=None)
        return True
    if row.session_id != run.id or row.host_id != lease["host_id"]:
        _checkpoint(run, lease_release_debt="lease ownership changed")
        return False
    _charge(run, tool_calls=1)
    db.commit()
    try:
        park_lease_ops.release_repo(lease["repo_id"], lease["host_id"], expected_lease_id=lease["lease_id"])
    except (park_lease_ops.LeaseHasUnresolvedExecution, park_lease_ops.NoActiveLease) as exc:
        if context is not None:
            run = _load(db, run.id)
        _checkpoint(run, lease_release_debt=str(exc))
        return False
    if context is not None:
        run = _load(db, run.id)
    _checkpoint(run, lease=None, lease_release_debt=None)
    return True


def _unreported_interrupted_advisory(execution):
    return (execution is not None and execution.executor == "lazyusage-advisory"
            and execution.lifecycle_state == "interrupted" and execution.result_json is None)


def _observe(db, run, child_id=None):
    run = _load(db, run.id)
    execution_id = child_id or run.checkpoint.get("in_flight_execution_id")
    if (run.state in TERMINAL or execution_id not in _pending(run)
            or (child_id and run.checkpoint["phase"] != "idle")):
        db.commit()
        return run_dict(run)
    # Polling an in-flight execution (and renewing its lease) is controller bookkeeping, not model or
    # tool usage: charging it exhausted the tool-call ceiling in ~40 minutes and cancelled a healthy
    # write (live 2026-11-20). Real actions (dispatch, finalize, recovery, release) and the worker's
    # own reported usage are still charged; max_seconds bounds a stuck observation.
    if child_id:
        db.commit()
    else:
        _save(db, run, phase="observing", next_action="observe", in_flight_execution_id=execution_id)
    view = estate_router.get_estate_execution(execution_id, wait_s=0)
    run = _load(db, run.id)
    if (execution_id not in _pending(run) or run.state in TERMINAL
            or (child_id and run.checkpoint["phase"] != "idle")):
        db.commit()
        return run_dict(run)
    if view is None:
        if child_id:
            return _save(db, run, next_action="observe_reserved_execution")
        return _park(db, run, "dispatch outcome uncertain; reconcile the reserved execution id", automatic=False)
    if view.get("lifecycle_state") not in EXECUTION_TERMINAL:
        if view.get("lease_id"):
            db.commit()
            park_lease_ops.renew_lease_for_execution(execution_id)
        if view.get("lifecycle_state") == "lost":
            return _park(db, run, "execution lost; recover existing execution before any new dispatch")
        if child_id:
            db.commit()
            return run_dict(run)
        return _save(db, run, next_action="observe")
    child = db.get(LazyUsageChild, child_id, populate_existing=True) if child_id else None
    cp = child.context if child else run.checkpoint
    result = view.get("result") or {}
    # Advisory router results wrap the raw provider result. Preserve the
    # provider's original diagnostic rather than the router's summary.
    provider_result = result.get("execution") or result
    # Boundary totals include child attempts/restarts when reported. The
    # original dispatch was charged before admission, even if it crashed.
    started = None
    unreported_advisory = False
    usage = _reported_usage(result)
    if usage is None:
        execution = db.get(EstateExecution, execution_id, populate_existing=True)
        started = execution.worktree_resolution if execution is not None else None
        unreported_advisory = not child and _unreported_interrupted_advisory(execution)
        if started == "not_started":
            # The worker proved the writer never ran: nothing beyond the dispatch
            # charge can be owed, so there is no child usage to wait for.
            usage = {"paid_calls": 1, "tool_calls": 1}
    accounted = child.accounted if child else run.checkpoint.get("accounted_execution_id") == execution_id
    if not accounted and usage is not None:
        _charge(run, paid_calls=max(0, usage["paid_calls"] - 1),
                tool_calls=max(0, usage["tool_calls"] - 1))
    parked = _quota_debt(run, provider_result, context=cp, execution_id=execution_id)
    unknown_usage = bool(cp.get("dispatch_provider") and usage is None and not parked and not unreported_advisory)
    if not accounted:
        if not parked and not unreported_advisory and not (child and started == "not_started"):
            _charge_tokens(run, result, provider_result, context=cp)
        # Persist "accounted" together with the charges: a crash during the long finalize below
        # must not charge this execution a second time on re-entry.
        if child:
            child.accounted = True
            if unknown_usage:
                _checkpoint(run, usage_accounting_pending_ids=[
                    *run.checkpoint.get("usage_accounting_pending_ids", []), execution_id])
        else:
            _checkpoint(run, accounted_execution_id=execution_id)
    # A provider refusal before any model/tool execution needs no child
    # accounting. Quota failures park only dependent verification. Other
    # paid outcomes require worker-reported totals; absence is not zero.
    kind = cp.get("task_kind") or "implementation"
    wrote = bool(cp.get("dispatch_write", kind == "implementation"))
    ran_ok = view.get("lifecycle_state") == "succeeded" and result.get("ok") is True
    settlement_claim = None
    if child and wrote:
        settlement_claim = _claim_deadline()
        _save(db, run, phase="settling", claim_until=settlement_claim)
    finalization = None
    if wrote and ran_ok and not parked:
        finalization = (_finalize_owned(db, run, execution_id, cp) if child else
                        _finalize_owned(db, run, execution_id))
    # An operator stop deliberately preserves an unresolved lease for the controller; only the
    # next activation's orphan sweep (same clean-worktree proof) clears it.
    stopping = run.state in {"stop_requested", "stopping"}
    recovery = _recover_failed_write(db, run, execution_id) if (wrote and not ran_ok and not stopping) else None
    if child and wrote:
        run = _load(db, run.id)
        if run.checkpoint["phase"] != "settling" or run.checkpoint["claim_until"] != settlement_claim:
            db.commit()
            return run_dict(run)
        stopping = run.state in {"stop_requested", "stopping"}
        _release_owned_lease(db, run, cp)
        if run.checkpoint["phase"] != "settling" or run.checkpoint["claim_until"] != settlement_claim:
            db.rollback()
            return run_dict(run)
    task_ref, revision = cp["task_ref"], cp.get("task_revision")
    acceptance = reconcile_task_status(cp, view)
    card = acceptance.pop("_card", {})
    item = db.get(LazyUsageWorkItem, (run.created_by, *cp["wip_item"])) if cp.get("wip_item") else None
    execution = db.get(EstateExecution, execution_id, populate_existing=True) if child or item else None
    if child:
        # A done card's evidence must also cover this child's delivery.
        acceptance["delivered"] = bool(item and execution and item.execution_id == execution_id
                                       and _wip_shipment(item, execution, card)[0])
        head = (finalization or {}).get("commit_sha")
        card = {**card, "review_evidence": [
            entry for entry in _wip_records(card, "review_evidence")
            if (entry.get("commit_sha") == head if head else entry.get("execution_id") == execution_id)]}
        if cp.get("dispatch_review_required"):
            card["verification_route"] = "INDEPENDENT"
    stg = evidence_stages(view, result, acceptance, card,
                          author_provider=cp.get("dispatch_provider") or "local",
                          finalization=finalization)
    passed = stg["verification"]["status"] == "pass" and stg["execution"]["status"] == "succeeded" and not parked
    fin_failed = finalization is not None and not finalization.get("finalized")
    scope_failed = stg["verification"].get("basis") == "scope_violation"
    _reconcile_review_debts(run, task_ref, verified=passed, acceptance=acceptance)
    task_terminal = str(acceptance.get("status", "")).lower() in TASK_TERMINAL
    if not passed and not acceptance["delivered"] and not task_terminal:
        pending = parked or (ran_ok and not fin_failed and not scope_failed)
        acceptance = {"delivered": False, "status": "verification_pending" if pending else "failed"}
    now = utcnow_naive().isoformat()
    base = {"task_id": cp["current_task_id"], "task_ref": task_ref, "execution_id": execution_id,
            "provider": None, "error": None, "retry_after": None, "opened_at": now,
            "priority": card.get("priority"),
            "due": str(card.get("due_date") or "")[:10],
            "author_provider": cp.get("dispatch_provider") or "local",
            "commit_sha": (finalization or {}).get("commit_sha")}
    new_debts = []
    review_open = stg["review"]["status"] in {"required", "not_independent"}
    if (ran_ok and wrote and not fin_failed and not scope_failed and not task_terminal
            and not acceptance["delivered"] and stg["verification"]["status"] != "pass"):
        new_debts.append({**base, "gate": "verification", "evidence_gap": True,
                          "next_action": "deterministically verify the existing finalised execution; "
                                         "do not repeat implementation or infer checks from its commit"})
        if review_open:
            new_debts.append({**base, "gate": "independent_review", "evidence_gap": True,
                              "next_action": "independent review by another model family"})
    if passed and not acceptance["delivered"] and not task_terminal:
        if kind == "reconnaissance":
            # A re-adjudication report is not the task's output; it asks for ONE concrete owner step.
            if cp.get("dispatch_approval_required"):
                new_debts.append({**base, "gate": "owner_approval",
                                  "scope_sha256": cp.get("dispatch_approval_scope"),
                                  "next_action": "owner records an `approval` block in the task card (status: approved, "
                                                 "approved_by, approved_at, scope_sha256 as listed) once the "
                                                 "reconnaissance evidence justifies lifting the approval gate"})
        else:
            new_debts.append({**base, "gate": "owner_acceptance",
                              "next_action": "owner_acceptance_and_required_independent_verification"})
            if review_open:
                new_debts.append({**base, "gate": "independent_review", "evidence_gap": True,
                                  "next_action": "independent review by another model family, recorded as "
                                                 "`review_evidence` on the card"})
    elif acceptance["delivered"] and not stg["complete"]:
        # Accepted, but a required piece of evidence is missing: acceptance cannot stand in for it.
        if stg["verification"]["status"] != "pass":
            new_debts.append({**base, "gate": "verification", "evidence_gap": True,
                              "next_action": "deterministic verification evidence for the accepted work"})
        if review_open:
            new_debts.append({**base, "gate": "independent_review", "evidence_gap": True,
                              "next_action": "independent review by another model family"})
    rec_failed = recovery is not None and not recovery.get("recovered")
    if rec_failed:
        new_debts.append({**base, "gate": "recovery", "evidence_gap": True,
                          "error": str(recovery.get("code") or recovery.get("reason") or "recovery refused")[:300],
                          "next_action": "inspect the leased worktree, then recover or finalize this execution "
                                         "through the governed controller path"})
    if fin_failed:
        new_debts.append({**base, "gate": "finalization", "evidence_gap": True,
                          "error": str(finalization.get("reason") or "finalization failed")[:300],
                          "next_action": "recover or finalize this execution through the governed controller path"})
    if new_debts:
        _set_review_debts(run, [*run.checkpoint.get("owed_reviews", []), *new_debts])
    delivered_clean = acceptance["delivered"] and stg["complete"]
    if delivered_clean:
        outcome = "delivered"
    elif acceptance["delivered"]:
        outcome = "accepted_unproven"
    elif parked:
        outcome = "quota_parked"
    elif fin_failed:
        outcome = "finalize_failed"
    elif scope_failed:
        outcome = "scope_violation"
    elif passed:
        outcome = ("awaiting_approval" if kind == "reconnaissance" and cp.get("dispatch_approval_required")
                   else "delivered_pending_acceptance" if wrote else "advisory_complete")
    elif stg["execution"]["status"] == "succeeded":
        outcome = "unverified"
    elif (stopping or child and started == "not_started") and any(marker in " ".join(str(v or "") for v in (
            result.get("error"), provider_result.get("error"), view.get("error"))).lower()
                          for marker in ("cancel", "fenced", "never ran")):
        # Our own stop (budget or operator) cancelled or fenced the writer: that says nothing about the task.
        # A genuine failure that merely coincides with a pending stop stays a failure, so the
        # repeat-failure guard still binds on a task that fails deterministically.
        outcome = "interrupted"
    else:
        outcome = "failed"
    if delivered_clean:
        run.counters = {**run.counters, "no_delivery_turns": 0, "repeated_failures": 0,
                        "last_failure_signature": None}
    elif not accounted:
        if outcome == "interrupted":
            pass
        elif outcome in {"advisory_complete", "delivered_pending_acceptance", "awaiting_approval", "unverified",
                         "accepted_unproven"}:
            # Executed but not accepted: not a failure. It only spends a no-delivery turn.
            _no_delivery(run)
        else:
            cause = ("finalize_failed" if fin_failed else "scope_violation" if scope_failed else
                     str(result.get("error") or provider_result.get("error_code") or "verification_failed"))
            _failure(run, cause, scope=(task_ref, revision))
    commit_sha = None
    if finalization and finalization.get("committed") and not fin_failed and not scope_failed:
        commit_sha = finalization.get("commit_sha")
    if commit_sha and cp["repo_id"] in fix_rounds.REPOS:
        _request_merge_evaluation(run, "delivery:" + execution_id)
    _ledger_put(run, task_ref, revision, kind, outcome, execution_id, delivery_sha=commit_sha,
                author=base["author_provider"], context=cp)
    if item is not None and item.execution_id == execution_id:
        _update_wip_stage(item, execution, card)
    stages_map = dict(run.checkpoint.get("stages") or {})
    stages_map[task_ref] = stg
    if len(stages_map) > STAGES_MAX:
        for ref in list(stages_map)[:len(stages_map) - STAGES_MAX]:
            del stages_map[ref]
    attempted = dict(run.checkpoint.get("attempted", {}))
    if not child or not (started == "not_started" and outcome == "interrupted"):
        attempted[task_ref] = revision
    if child:
        child.settled_at = utcnow_naive()
        remaining = [eid for eid in _pending(run) if eid != execution_id]
        _checkpoint(run, in_flight_execution_ids=remaining, attempted=attempted, phase="idle", slot_retry_at=None,
                    last_execution_id=execution_id, acceptance=acceptance, stages=stages_map,
                    next_action="observe" if remaining else "refresh_frontier")
        if run.state in {"stop_requested", "stopping"}:
            return _save(db, run, next_action="cancel_and_observe")
        if fin_failed or rec_failed:
            return _park(db, run, "write settlement failed for execution " + execution_id, automatic=False)
        if unknown_usage:
            return _park(db, run, "no qualified metered continuation until existing execution usage is available")
        return _save(db, run)
    _checkpoint(run, attempted=attempted, last_execution_id=execution_id,
                in_flight_execution_id=None, phase="idle", acceptance=acceptance, stages=stages_map,
                accounted_execution_id=execution_id, next_action="refresh_frontier")
    if unknown_usage:
        _checkpoint(run, usage_accounting_pending=execution_id,
                    usage_accounting_reason="worker did not report child paid/tool totals; further dispatch fenced")
    _release_owned_lease(db, run)
    if run.state in {"stop_requested", "stopping"}:
        return _finish(db, run, run.checkpoint.get("pending_terminal", "stopped"),
                       run.checkpoint.get("budget_reason", "operator_stop"))
    reason = _budget_reason(run)
    if reason:
        return _budget_end(db, run, reason)
    if fin_failed or rec_failed:
        return _park(db, run, ("finalization" if fin_failed else "recovery") + " failed for execution " + execution_id +
                     "; resolve it through the governed finalize/recover path", automatic=False)
    if unknown_usage:
        return _park(db, run, "no qualified metered continuation until existing execution usage is available")
    return _save(db, run)


def _fence_pending_advisories(db, run):
    # AdvisoryDispatch.start consumes this exact marker with a compare-and-set.
    # Once the claim is consumed, the liveness path must prove quiescence.
    for execution_id in _pending(run):
        estate_router._advisory_update(
            db, execution_id, estate_router.ADVISORY_OWNERSHIP_PENDING,
            advisory_ownership_json='{"state":"not_launched"}',
            lifecycle_state="interrupted", worktree_resolution="not_started",
            finished_at=utcnow_naive(), error="advisory launch fenced by activation control")


def _close_unstarted_write(db, child, result, *, fenced=False):
    # Only after a positive admission refusal or a committed stop. In the
    # latter case the write lane's activation guard cannot admit this ID.
    if db.get(EstateExecution, child.execution_id, populate_existing=True) is None:
        lease = child.context["lease"]
        db.add(EstateExecution(
            id=child.execution_id, executor="codex-write", provider=child.context["dispatch_provider"],
            repo_id=child.repo_id, host_id=lease["host_id"], lease_id=lease["lease_id"],
            objective=child.context["task_ref"], lifecycle_state="interrupted" if fenced else "failed",
            worktree_resolution="not_started", finished_at=utcnow_naive(), result_json=json.dumps(result)))


def _cancel_writer(host, execution_id, *, charge):
    # Cancel alone cannot fence a start the worker has never seen.
    charge()
    response = call_worker(host, "status", {"execution_id": execution_id, "fence": True}, deadline_s=10)
    view = response.get("result") or {}
    estate_write_lane._apply_view(execution_id, view, fenced=True)
    if view.get("quiescent") is not True:
        charge()
        call_worker(host, "cancel", {"execution_id": execution_id}, deadline_s=10)


def _stop_parallel(db, run):
    run.state = "stopping"
    _fence_pending_advisories(db, run)
    children = _children(db, run)
    writers = []
    for child in children:
        if not child.context["dispatch_write"]:
            continue
        row = db.get(EstateExecution, child.execution_id, populate_existing=True)
        if row is None:
            _close_unstarted_write(db, child, {"error": "write launch fenced by activation stop"}, fenced=True)
        elif row.worker_handle_json and row.lifecycle_state not in EXECUTION_TERMINAL:
            writers.append((row.host_id, row.id))
    child_ids = [child.execution_id for child in children]
    _save(db, run, next_action="cancel_and_observe")

    def charge():
        current = _load(db, run.id)
        _charge(current, tool_calls=1)
        db.commit()

    for host, execution_id in writers:
        try:
            _cancel_writer(host, execution_id, charge=charge)
        except WorkerTransportError as exc:
            run = _load(db, run.id)
            _save(db, run, cancellation_error=str(exc))
    run = _load(db, run.id)
    _recover_parallel_claim(db, run)
    db.commit()
    for execution_id in child_ids:
        _observe(db, run, execution_id)
    run = _load(db, run.id)
    if run.state in TERMINAL or _pending(run):
        db.commit()
        return run_dict(run)
    return _stop_after_children(db, run)


def _stop(db, run):
    run = _load(db, run.id)
    if run.state in TERMINAL:
        db.commit()
        return run_dict(run)
    if _concurrency(run) > 1:
        return _stop_parallel(db, run)
    cp = run.checkpoint
    execution_id = cp.get("in_flight_execution_id")
    if execution_id:
        run.state = "stopping"
        _save(db, run, next_action="cancel_and_observe")
        row = db.get(EstateExecution, execution_id)
        db.commit()
        if row is None:
            # Admission's run-row guard is serialized with the already
            # committed stop. A later admission cannot pass it. No worker
            # start is possible without its EstateExecution row.
            _checkpoint(run, in_flight_execution_id=None, phase="idle")
            _release_owned_lease(db, run)
            return _finish(db, run, run.checkpoint.get("pending_terminal", "stopped"),
                           run.checkpoint.get("budget_reason", "operator_stop"))
        if row is not None and row.worker_handle_json is not None:
            try:
                def charge():
                    _charge(run, tool_calls=1)
                    _save(db, run)
                _cancel_writer(row.host_id, execution_id, charge=charge)
            except WorkerTransportError as exc:
                return _save(db, run, cancellation_error=str(exc), next_action="cancel_and_observe")
        # Advisory calls have no durable worker spool. Never kill a backend
        # PID or manufacture quiescence; observe the existing bounded call.
        return _observe(db, run)
    return _stop_after_children(db, run)


def _stop_after_children(db, run):
    cp = run.checkpoint
    if cp.get("phase") in PREPARING_PHASES:
        # The admitted planning call may still return a prepared lease. Its
        # owner sees stop_requested before dispatch and records/releases it.
        # On restart, recover the existing session's reservation first.
        if cp.get("claim_until", "9999") > utcnow_naive().isoformat():
            return _save(db, run, next_action="await_preparation_quiescence")
        if not _recover_preparation(db, run):
            return _save(db, run, next_action="resolve_preparing_reservation")
    _release_owned_lease(db, run)
    return _finish(db, run, run.checkpoint.get("pending_terminal", "stopped"),
                   run.checkpoint.get("budget_reason", "operator_stop"))


def _admission_guard(run_id):
    def guard(db, execution_id):
        run = db.query(LazyUsageRun).filter_by(id=run_id).with_for_update().one()
        return (run.state == "running" and not _budget_reason(run, reserved=True)
                and execution_id in _pending(run))
    return guard


def _recover_preparation(db, run):
    leases = db.query(ParkLease).filter(ParkLease.session_id == run.id,
                                      ParkLease.status.in_(("preparing", "active")))
    if _concurrency(run) > 1:
        reserved = [child.context["lease"]["lease_id"] for child in _children(db, run)
                    if child.context.get("lease")]
        leases = leases.filter(ParkLease.id.notin_(reserved))
    lease = leases.first()
    if lease:
        lease_id, status = lease.id, lease.status
        _save(db, run, lease={"lease_id": lease.id, "repo_id": lease.repo_id, "host_id": lease.host_id})
        if status == "preparing":
            outcome = park_lease_ops.resolve_preparing_reservation(lease_id)
            if not outcome.get("resolved"):
                return False
        _release_owned_lease(db, run)
    _checkpoint(run, phase="idle")
    return True


def _recover_parallel_claim(db, run):
    phase = run.checkpoint["phase"]
    if phase not in PREPARING_PHASES or run.checkpoint.get("claim_until", "9999") > utcnow_naive().isoformat():
        return False
    if phase == "settling":
        # Only idempotent finalisation/recovery can have crossed a boundary.
        _checkpoint(run, phase="idle")
        return True
    return _recover_preparation(db, run)


def _advisory_envelope(execution_id, ref, repo, host, provider, *, owned):
    return EstateExecution(id=execution_id, objective=ref, executor="lazyusage-advisory",
                           provider=provider or "local", repo_id=repo, host_id=host, lifecycle_state="running",
                           worker_pid=os.getpid(), worktree_resolution="legacy_closed",
                           advisory_ownership_json=estate_router.ADVISORY_OWNERSHIP_PENDING if owned else None)


def _dispatch_advisory(db, run, execution_id, task, provider, dispatch):
    task["_activation_deadline"] = (run.started_at.replace(tzinfo=timezone.utc) +
                                    timedelta(seconds=run.budgets["max_seconds"])).isoformat()
    if dispatch is not None:
        task["_advisory_dispatch"] = dispatch
    result_json, succeeded = None, False
    try:
        result = estate_router.run_task(task)
        if task.get("zotero_snapshot"):
            result = {**result, "zotero_snapshot": task["zotero_snapshot"]}
        if _reported_usage(result) is None:
            # As before, one synchronous dispatch was charged up front.
            # Without a terminal response the owned row preserves unknown usage.
            result = {**result, "usage": {"paid_calls": int(provider is not None), "tool_calls": 1}}
        succeeded = bool(result.get("ok") and result.get("executed"))
        exit_code = (result.get("execution") or {}).get("exit_code")
        if dispatch is None or type(exit_code) is not int or exit_code >= 0:
            result_json = json.dumps(result)
    finally:
        if dispatch is not None:
            estate_write_lane.settle_advisory_dispatch(db, execution_id, dispatch,
                                                     result_json=result_json, succeeded=succeeded)
    if dispatch is None:
        row = db.get(EstateExecution, execution_id)
        row.lifecycle_state = "succeeded" if succeeded else "failed"
        row.result_json = result_json
        row.finished_at = utcnow_naive()
        db.commit()


def _dispatch_parallel(db, run, execution_id, task, meta, host, judge_id, fix):
    context = {key: run.checkpoint.get(key) for key in CHILD_CONTEXT}
    context.update(host_id=host, dependencies=sorted(_dependency_ids(meta)), exclusive_host=_exclusive_host(meta))
    repo, task_id = context["wip_item"]
    provider, write = context["dispatch_provider"], context["dispatch_write"]
    child = LazyUsageChild(execution_id=execution_id, run_id=run.id, repo_id=repo, task_id=task_id,
                           revision=context["task_revision"], context=context,
                           token_reservation=UNMEASURED_WRITE_TOKEN_ESTIMATE if write else UNMEASURED_TOKEN_ESTIMATE)
    db.add(child)
    if not write:
        db.add(_advisory_envelope(execution_id, context["task_ref"], task["repo"], host, provider, owned=True))
    _save(db, run, phase="idle", lease=None, next_action="observe",
          in_flight_execution_ids=[*_pending(run), execution_id], slot_retry_at=None)

    # The planning cursor is free. Other advances can observe or reserve an
    # independent slot while this bounded call is outside the transaction.
    if not write:
        _dispatch_advisory(db, run, execution_id, task, provider, estate_router.AdvisoryDispatch(execution_id))
        return _observe(db, run, execution_id)
    result = _submit_write(run, execution_id, task, host)
    run = _load(db, run.id)
    if execution_id not in _pending(run):
        db.commit()
        return run_dict(run)
    if not result.get("execution_id"):
        _close_unstarted_write(db, child, result)
        if fix:
            row = db.get(RoutingDecision, judge_id)
            row.status, row.escalation_reason = "fix_ready", json.dumps(fix)
    elif result["execution_id"] != execution_id:
        # The lease lane found an unresolved execution. Keep this slot and
        # its lease fenced until ownership is independently reconciled.
        return _save(db, run, next_action="reconcile_write_admission",
                     dispatch_error="lease returned a different execution id")
    db.commit()
    return _observe(db, run, execution_id)


def _submit_write(run, execution_id, task, host):
    return estate_router.execute_write_via_worker(
        task["objective"], repo_id=task["repo"], host_id=host,
        execution_id=execution_id, admission_guard=_admission_guard(run.id), wait_timeout=0,
        deadline_at=run.started_at + timedelta(seconds=run.budgets["max_seconds"]),
        timeout=max(1, min(1800, run.budgets["max_seconds"] -
                          (utcnow_naive() - run.started_at).total_seconds())))


def _observe_children(db, run):
    child_ids = _pending(run)
    db.commit()
    for execution_id in child_ids:
        _observe(db, run, execution_id)
    return _load(db, run.id)


def _collect_late_usage(db, run):
    pending = []
    for execution_id in run.checkpoint.get("usage_accounting_pending_ids", []):
        execution = db.get(EstateExecution, execution_id, populate_existing=True)
        usage = _reported_usage(_json_record(execution.result_json)) if execution else None
        if usage is None:
            pending.append(execution_id)
        else:
            _charge(run, paid_calls=max(0, usage["paid_calls"] - 1), tool_calls=max(0, usage["tool_calls"] - 1))
    _checkpoint(run, usage_accounting_pending_ids=pending)
    return pending


def advance(db, run_id):
    """One governed attempt, or observation/reconciliation of the existing one.

    The committed phase is a dispatch fence across processes. Interrupted
    planning is parked, and interrupted dispatch is always observed, never
    replayed. Worker admission provides the same-lease backstop.
    """
    run = _load(db, run_id)
    cp = run.checkpoint
    refresh_owner_ledger(db, run.created_by)
    if run.state in TERMINAL:
        db.commit()
        return run_dict(run)
    if cp.get("usage_accounting_pending"):
        execution = db.get(EstateExecution, cp["usage_accounting_pending"], populate_existing=True)
        if _unreported_interrupted_advisory(execution):
            # The dispatch charge stands. A terminal advisory cannot report
            # later, so this stale fence has no accounting left to protect.
            _checkpoint(run, usage_accounting_pending=None, usage_accounting_reason=None)
            cp = run.checkpoint
    if run.state in {"stop_requested", "stopping"}:
        db.commit()
        return _stop(db, run)
    parallel = _concurrency(run) > 1
    if parallel:
        if _pending(run) and _budget_reason(run, reserved=True) == "max_seconds":
            run.state = "stop_requested"
            _save(db, run, pending_terminal="budget_exhausted", budget_reason="max_seconds")
            return _stop(db, run)
        if cp.get("phase") in PREPARING_PHASES:
            if not _recover_parallel_claim(db, run):
                db.commit()
                return run_dict(run)
            if cp.get("phase") != "settling":
                return _park(db, run, "interrupted planning; reconcile before resume", automatic=False)
        run = _observe_children(db, run)
        cp = run.checkpoint
        if (run.state in TERMINAL or run.state in {"stop_requested", "stopping"}
                or cp["phase"] in PREPARING_PHASES or len(_pending(run)) >= _concurrency(run)):
            db.commit()
            return run_dict(run)
        if _pending(run) and (_budget_reason(run) or cp.get("slot_retry_at", "") and
                              cp["slot_retry_at"] > utcnow_naive().isoformat()):
            # A fully committed budget is normal while children are running.
            # Settle them before ending the activation.
            db.commit()
            return run_dict(run)
        if cp.get("usage_accounting_pending_ids") and _collect_late_usage(db, run):
            if run.state == "paused" and cp.get("pause_reason") == "operator":
                return _save(db, run)
            return _park(db, run, "existing execution child usage remains unknown; dispatch fenced")
        cp = run.checkpoint
    if cp.get("in_flight_execution_id"):
        reason = _budget_reason(run, reserved=True)
        if reason:
            run.state = "stop_requested"
            _save(db, run, pending_terminal="budget_exhausted", budget_reason=reason)
            return _stop(db, run)
        db.commit()
        return _observe(db, run)
    if (run.state == "paused" and (run.checkpoint or {}).get("next_action") == "advisor_review"
            and (run.checkpoint or {}).get("pause_reason") == "advisor checkpoint"):
        from src import lazy_usage_advisor as advisor          # the owner's own pause carries another reason: it wins
        return advisor.run_checkpoint(db, run)
    reason = _budget_reason(run)
    if reason:
        return _budget_end(db, run, reason)
    if run.state == "paused":
        due = cp.get("recheck_at")
        if not due or utcnow_naive().isoformat() < due:
            db.commit()
            return run_dict(run)
    if cp.get("usage_accounting_pending"):
        execution = db.get(EstateExecution, cp["usage_accounting_pending"])
        usage = _reported_usage(json.loads(execution.result_json or "{}")) if execution else None
        if usage is None:
            return _park(db, run, "existing execution child usage remains unknown; dispatch fenced")
        _charge(run, paid_calls=max(0, usage["paid_calls"] - 1), tool_calls=max(0, usage["tool_calls"] - 1))
        _checkpoint(run, usage_accounting_pending=None, usage_accounting_reason=None)
        reason = _budget_reason(run)
        if reason:
            return _budget_end(db, run, reason)
    if cp.get("phase") in PREPARING_PHASES:
        # A competing advance, or interrupted pre-dispatch work. It cannot
        # safely issue anything while the owner may still be alive.
        due = cp.get("claim_until")
        if due and utcnow_naive().isoformat() >= due:
            _recover_preparation(db, run)
            return _park(db, run, "interrupted planning; reconcile before resume", automatic=False)
        db.commit()
        return run_dict(run)
    run.state = "running"
    _charge(run, tool_calls=1)
    claim = _claim_deadline()
    _save(db, run, phase="selecting", next_action="refresh_frontier", claim_until=claim)
    admitted_id = None
    try:
        _recover_orphan_leases(db, run)
        frontier = _fix_round_frontier(db, run, refresh_frontier(run.repo_scope))
        wip = _reconcile_wip(db, run, frontier)
        children = _children(db, run) if parallel else []
        if children:
            frontier = {**frontier, "_children": children}
        digest = _digest(frontier)
        _save(db, run, last_frontier_digest=digest)
        # Opt-in bounded cognitive step: one advisory plan per unchanged
        # frontier state, charged to this run's budgets, fail-closed.
        # Feasibility evidence is only computed when a coordinator call may
        # happen, so a plain activation pays nothing extra for it.
        evidence = (candidate_evidence(frontier, run)
                    if (run.checkpoint.get("coordinator") or {}).get("enabled") else None)
        # Workers already hold budget and provider reservations. Reuse the
        # advisory ranking without admitting another coordinator call.
        plan = ({"order": run.checkpoint.get("coordinator_order")} if children else
                coordinator.coordinator_step(db, run, frontier, digest, evidence))
        skips = {}
        development_inputs = _development_inputs(frontier)
        selection = {**frontier, "_selection_skips": skips, "_development_inputs": development_inputs, "_wip": wip}
        chosen = _choose(selection, run, plan)
        candidates, refused, reports = ([], {}, [])
        if chosen is None and frontier["roots"] and not children:
            candidates, refused, reports = _stage_development(frontier, run, skips, development_inputs)
        # Selection records skipped reasons, one-off handoff entries and reconciled
        # owed reviews on the checkpoint. Only that evidence is carried across a reload:
        # writing the whole pre-reload snapshot back would overwrite a concurrent
        # operator pause/stop that committed while selection ran (both the dispatch and
        # the nothing-eligible paths below start from the freshly locked row).
        evidence_cp = {key: run.checkpoint[key] for key in ("skipped", "ledger", "owed_reviews", "wip_denials")
                       if key in run.checkpoint}
        run = _load(db, run.id)
        if parallel and (run.checkpoint.get("claim_until") != claim or run.checkpoint["phase"] != "selecting"):
            db.commit()
            return run_dict(run)
        if run.state != "running":
            return _save(db, run, phase="idle", **evidence_cp)
        _checkpoint(run, **evidence_cp)
        if candidates or refused or run.checkpoint.get("development_proposals") or run.checkpoint.get("development_refusals"):
            _checkpoint(run, development_proposals=candidates, development_refusals=refused,
                        development_history=development.remember(run.checkpoint, candidates, utcnow_naive()))
        if chosen is None:
            if children:
                return _save(db, run, phase="idle", next_action="observe", slot_retry_at=_claim_deadline())
            triage = {}
            for report in reports:
                repo = report["repo"]
                try:
                    development.write_triage(frontier["roots"]["odysseus"], report)
                except (OSError, ValueError) as exc:
                    log.warning("inbox triage report unavailable for %s (%s)", repo, type(exc).__name__)
                    triage[repo] = {"state": "write_unavailable"}
                else:
                    triage[repo] = {"state": "written", "counts": report["counts"],
                                    "path": (development.OUTPUT / repo / "inbox.json").as_posix()}
            if triage:
                _checkpoint(run, inbox_triage=triage)
            if not frontier["records"] and not frontier["unavailable"] and not frontier["warnings"] and not run.checkpoint.get("owed_reviews"):
                return _finish(db, run, "completed", "authorised_work_exhausted")
            if "provider_usage_window" in skips.values():
                # Every admissible card waits on a provider-stated reset: that is a wait, not an empty turn.
                _checkpoint(run, phase="idle")
                return _park(db, run, "provider usage window: provider-stated reset pending",
                             recheck_seconds=USAGE_RECHECK_SECONDS)
            _charge(run, no_delivery_turns=1)
            _checkpoint(run, phase="idle")
            reason = _budget_reason(run)
            return _finish(db, run, "budget_exhausted", reason) if reason else _park(
                db, run, "no eligible frontier; recheck on frontier, authority or provider change")
        record, meta, task, write, host, provider, revision, kind, scope = chosen
        if parallel:
            reason = _parallel_blocker(run, _children(db, run), record, meta, write, host, provider)
            if reason:
                return _save(db, run, phase="idle", next_action="refresh_frontier",
                             skipped={**run.checkpoint.get("skipped", {}), record["ref"]: reason})
            if run.counters["tool_calls"] + (3 if write else 2) > _effective_budgets(run)["max_tool_calls"]:
                if children:
                    return _save(db, run, phase="idle", next_action="observe", slot_retry_at=_claim_deadline())
                return _budget_end(db, run, "max_tool_calls")
        judge_id = record.get("fix_round_id")
        fix = _fix_dispatch_evidence(db, run, judge_id) if judge_id else None
        if judge_id and fix is None:
            return _defer_fix_dispatch(db, run, record["ref"], revision, "fix_round_evidence_unavailable")
        refresh_owner_ledger(db, run.created_by)            # the ledger as it is NOW, not as it was at the top of this advance
        if (meta.get("approval_required") is True and kind in ("implementation", "evidence")      # the classes an approval unlocks
                and not _approval_valid(meta, record["repo_id"])):
            _checkpoint(run, phase="idle")
            return _park(db, run, "approval withdrawn before dispatch; recheck")
        wip_item, denial = _reserve_wip(db, run, record, meta, revision, frontier)
        if denial:
            _checkpoint(run, phase="idle",
                        wip_denials={**run.checkpoint.get("wip_denials", {}),
                                     record["ref"]: _wip_denial(run, denial)})
            return _park(db, run, denial)
        # The coordinator's decomposition/next_action stay checkpointed as
        # untrusted advisory evidence only (Sol review P1: never inject
        # model-generated instruction text into a worker objective).
        # Only criterion headings/identifiers belong in checkpoints, never
        # arbitrary body text. The full contract remains in its owner file.
        _save(db, run, current_task_id=str(meta.get("task_id") or record["ref"]),
              task_ref=record["ref"], repo_id=record["repo_id"],
              task_revision=revision, task_kind=kind, wip_item=wip_item,
              dispatch_provider=provider, dispatch_write=write, write_scope=scope,
              dispatch_fix_round={"parent_ref": fix["task_ref"], "pull_request": fix["pull_request"]} if fix else None,
              dispatch_zotero_snapshot=task.get("zotero_snapshot"),
              task_title=str(meta.get("title") or "")[:60],
              dispatch_approval_scope=approval_scope(meta) if kind == "reconnaissance" else None,
              dispatch_review_required=_review_required(meta),
              dispatch_approval_required=meta.get("approval_required") is True,
              acceptance_criteria={"contract_ref": record["ref"], "verification_route": meta.get("verification_route")},
              phase="preparing", next_action="preflight")
        if write:
            # This explicit activation, not preflight/run_task, owns the
            # acquisition. The deterministic branch/session also identifies
            # a preparation interrupted before its response was checkpointed.
            branch = "task/lazyusage-" + run.id + "-" + hashlib.sha256(record["ref"].encode()).hexdigest()[:10]
            _charge(run, tool_calls=1)
            db.commit()
            lease = park_lease_ops.park_with_worktree(record["repo_id"], host, branch, session_id=run.id,
                                                     **({"base_ref": fix["head_sha"]} if fix else {}))
            run = _load(db, run.id)
            if parallel and (run.checkpoint.get("claim_until") != claim or run.checkpoint["phase"] != "preparing"):
                db.commit()
                park_lease_ops.release_repo(record["repo_id"], host, expected_lease_id=lease["lease_id"])
                return run_dict(run)
            _save(db, run, lease={k: lease[k] for k in ("lease_id", "repo_id", "host_id")})
            if run.state != "running":
                if parallel:
                    _release_owned_lease(db, run)
                    return _save(db, run, phase="idle")
                return _stop(db, run) if run.state in {"stop_requested", "stopping"} else _save(db, run, phase="idle")
            if fix and lease.get("head_sha") != fix["head_sha"]:
                return _defer_fix_dispatch(db, run, record["ref"], revision, "fix_round_worktree_head_mismatch",
                                           release=True)
        _charge(run, tool_calls=1)
        _save(db, run, next_action="delegation_preflight")
        preflight = delegation_preflight([{
            "task_class": task["task_class"], "repo": task["repo"], "objective": task["objective"],
            "capabilities": task["requirements"]["capabilities"], "allow_paid_escalation": True,
            # This loop already owns the authoritative write classification
            # (contract execution_mode/approval metadata, lease acquired above
            # for write tasks); state it so the preflight text heuristic on
            # the embedded card body cannot demand a write lane for a
            # read-only reconnaissance unit (2026-11-16 live finding).
            # write_classified is a trusted in-process key the HTTP envelope
            # never sets (envelope write defaults False).
            "write_classified": True, "requires_repo_write": write,
            **({"paid_provider": provider} if provider is not None else {})}])
        if not preflight.get("ok"):
            _failure(run, "preflight_unavailable", scope=(record["ref"], revision))
            _checkpoint(run, phase="idle")
            _release_owned_lease(db, run)
            return _park(db, run, "delegation preflight has no qualified route")
        if fix and _fix_dispatch_evidence(db, run, judge_id) is None:
            return _defer_fix_dispatch(db, run, record["ref"], revision,
                                       "fix_round_evidence_changed_during_preparation", release=True)
        run = _load(db, run.id)
        if parallel and (run.checkpoint.get("claim_until") != claim or run.checkpoint["phase"] != "preparing"):
            db.commit()
            return run_dict(run)
        reason = _budget_reason(run)
        if not reason and _token_headroom_exhausted(
                run, provider, write, reserved=sum(c.token_reservation for c in children)):
            reason = "max_tokens"       # the conservative estimate of this dispatch would cross the ceiling
        if reason:
            _release_owned_lease(db, run)
            if parallel and _pending(run):
                return _save(db, run, phase="idle", next_action="observe", slot_retry_at=_claim_deadline())
            return _budget_end(db, run, reason)
        if run.state != "running":
            if parallel and write:
                _release_owned_lease(db, run)
            return _save(db, run, phase="idle")
        if parallel and not write and not estate_router.owns_advisory_on_lab(host):
            return _save(db, run, phase="idle", next_action="refresh_frontier",
                         skipped={**run.checkpoint.get("skipped", {}), record["ref"]: "advisory_ownership_unavailable"})
        if provider and not estate_router.provider_allows_dispatch(provider).get("allowed"):
            _checkpoint(run, phase="idle")
            _release_owned_lease(db, run)
            return _park(db, run, "provider unavailable before dispatch")
        block = _usage_block(provider, write) if provider else None
        if block:
            # Wait for the provider's own reset. An automatic park rechecks every USAGE_RECHECK_SECONDS (a due
            # recheck repeats the charged preparation, so it is spaced out) and resumes by itself.
            _checkpoint(run, phase="idle", usage_block=block)
            _release_owned_lease(db, run)
            run = _load(db, run.id)
            if run.state != "running":
                return _save(db, run, phase="idle", usage_block=None)      # the operator acted meanwhile: theirs wins
            return _park(db, run, "provider usage window: " + block["why"], recheck_seconds=USAGE_RECHECK_SECONDS)
        if (run.checkpoint or {}).get("usage_block"):
            _checkpoint(run, usage_block=None)
        execution_id = str(uuid.uuid4())
        if fix:
            row = db.get(RoutingDecision, judge_id)
            if row is None or row.status != "fix_ready":
                _release_owned_lease(db, run)
                return _save(db, run, phase="idle")
            row.status = "fix_dispatched"
            row.escalation_reason = json.dumps({**fix, "execution_id": execution_id})
        # Charge BEFORE dispatch, preserving spent calls across crashes.
        _charge(run, tool_calls=1, paid_calls=int(provider is not None))
        _bind_wip_execution(db, run, meta, revision, execution_id)
        if parallel:
            admitted_id = execution_id
            return _dispatch_parallel(db, run, execution_id, task, meta, host, judge_id, fix)
        _save(db, run, phase="dispatching", in_flight_execution_id=execution_id, next_action="observe")
        if write:
            result = _submit_write(run, execution_id, task, host)
            run = _load(db, run.id)
            if run.state in TERMINAL or run.checkpoint.get("in_flight_execution_id") != execution_id:
                # A concurrent stop/observer may already have settled this
                # exact admission while execute_write was returning.
                db.commit()
                return run_dict(run)
            actual_id = result.get("execution_id")
            if actual_id:
                return _save(db, run, phase="observing", in_flight_execution_id=actual_id)
            if fix:
                row = db.get(RoutingDecision, judge_id)
                row.status, row.escalation_reason = "fix_ready", json.dumps(fix)
            # Positive admission refusal: the reserved id was never launched.
            _quota_debt(run, result)
            _failure(run, str(result.get("error_code") or "admission_refused"),
                     scope=(record["ref"], revision))
            _checkpoint(run, in_flight_execution_id=None, phase="idle")
            _release_owned_lease(db, run)
            return _save(db, run)
        # The legacy serial path retains its cursor and advisory handling.
        run = _load(db, run.id)
        if run.state != "running":
            return _save(db, run, in_flight_execution_id=None, phase="idle")
        dispatch = estate_router.AdvisoryDispatch(execution_id) if estate_router.owns_advisory_on_lab(host) else None
        db.add(_advisory_envelope(execution_id, record["ref"], task["repo"], host, provider, owned=dispatch is not None))
        db.commit()
        _dispatch_advisory(db, run, execution_id, task, provider, dispatch)
        return _observe(db, run)
    except Exception as exc:
        db.rollback()
        run = _load(db, run_id)
        # Never store exception text: it can contain a task prompt or secrets.
        # Provider diagnostics are recorded only by the explicit quota path.
        if parallel and admitted_id:
            if admitted_id in _pending(run):
                return _save(db, run, dispatch_error=type(exc).__name__)
            if run.checkpoint.get("claim_until") != claim:
                db.commit()
                return run_dict(run)
        _failure(run, type(exc).__name__, scope=_task_scope(run))
        if run.checkpoint.get("in_flight_execution_id"):
            return _park(db, run, "dispatch observation required after " + type(exc).__name__, automatic=False)
        if run.checkpoint.get("phase") == "preparing":
            _recover_preparation(db, run)
        _checkpoint(run, phase="idle")
        _release_owned_lease(db, run)
        return _park(db, run, "attempt interrupted: " + type(exc).__name__)


def supersede_review_debts(db, owner, run_id, task_refs, *, reason, evidence):
    """Retire review debts that rest on unusable evidence (e.g. fabricated local-model output).

    Only the owner's explicit, evidenced decision may do this; the route requires the execute
    scope. The debt is not deleted silently: it is moved to `review_supersessions` with the
    principal, reason and evidence, which also becomes a tombstone for every later activation.
    It never marks a task delivered."""
    if not isinstance(owner, str) or not owner.strip():
        raise RunError(422, "owner is required")
    if not isinstance(reason, str) or not reason.strip():
        raise RunError(422, "a reason is required")
    if (not isinstance(evidence, list) or not evidence
            or any(not isinstance(item, str) or not item.strip() for item in evidence)):
        raise RunError(422, "evidence references are required")
    if not isinstance(task_refs, list) or not task_refs or any(not isinstance(r, str) for r in task_refs):
        raise RunError(422, "task_refs must be a non-empty list")
    run = _load(db, run_id)
    if run.state not in TERMINAL:
        db.rollback()
        raise RunError(409, "only a finished activation's debts can be superseded")
    owed = list((run.checkpoint or {}).get("owed_reviews") or [])
    missing = [ref for ref in task_refs if not any(d.get("task_ref") == ref for d in owed)]
    if missing:
        db.rollback()
        raise RunError(404, "no such owed review in this run: " + ", ".join(missing))
    now = utcnow_naive().isoformat()
    records = list((run.checkpoint or {}).get("review_supersessions") or [])
    for debt in owed:
        if debt.get("task_ref") in task_refs:
            records.append({"task_ref": debt["task_ref"], "gate": _debt_gate(debt), "original": dict(debt),
                            "reason": reason.strip(), "evidence": [e.strip() for e in evidence],
                            "by": owner, "at": now})
    _checkpoint(run, owed_reviews=[d for d in owed if d.get("task_ref") not in task_refs],
                review_supersessions=records)
    db.commit()
    return {"run_id": run.id, "superseded": sorted(set(task_refs)),
            "remaining": len(run.checkpoint["owed_reviews"])}


def all_owed_reviews(db, owner=None):
    """Every repository's pending debts, for the owner's decision view (debts are per repository, not per run).

    Terminal runs supply each repository's newest debts (`_inherited_history`); the live run, if any, is the
    truth for the repositories in its own scope, so debts it settled cannot return from an older copy."""
    live_query = db.query(LazyUsageRun).filter(LazyUsageRun.state.notin_(TERMINAL))
    if owner is not None:                       # a read for one owner never shows another owner's debts
        live_query = live_query.filter(LazyUsageRun.created_by == owner)
    live = live_query.first()
    live_scope = set(live.repo_scope or []) if live else set()

    def key(debt):
        ref = debt.get("task_ref")
        # a pre-upgrade debt has only a task_id: keep each one distinct, never collapse them
        return (_task_key(ref) if ref else "id:" + str(debt.get("task_id")), _debt_gate(debt))

    merged = {}
    for repo in portfolio.LAYOUT:
        if repo in live_scope:
            continue
        # per repository, so a quiet repo is never pushed out by the history cap of busier ones
        _, owed = _inherited_history(db, [repo], owner)
        for debt in owed:
            ref = debt.get("task_ref")
            if ref and str(ref).split(":", 1)[0] != repo:
                continue
            merged[key(debt)] = debt
    if live:
        for debt in (live.checkpoint or {}).get("owed_reviews") or []:
            merged[key(debt)] = debt
    return list(merged.values())


def _plan_extract(body) -> dict:
    """The card's own plan in a bounded form: its one-line goal and the first few 'done when' and 'risks and stops' lines.
    Plain text, shown to a model as data when it words the owner's question; never copied to the phone verbatim."""
    text = str(body or "")
    out = {}
    m = re.search(r"\*\*Goal in one line\.\*\*\s*(.+)", text) or re.search(r"^##\s+(?:Outcome|Why)\s*\n+(.+?)(?:\n\s*\n|\Z)", text, re.M | re.S)
    if m:
        out["goal"] = " ".join(m.group(1).split())[:300]
    for key, label in (("done", r"\*\*Done when:\*\*"), ("risks_text", r"\*\*Risks and stops:\*\*")):
        m = re.search(label + r"\s*\n((?:[ \t]*[-*].+\n?)+)", text)
        if m:
            out[key] = [" ".join(line.strip().lstrip("-* ").split())[:200] for line in m.group(1).splitlines() if line.strip()][:3]
    return out


def decision_context(debt, frontier, *, card=None):
    """The few structured card fields that let the owner decide: what the task is, its type, priority, risk, its
    write scope and how many paths are protected, plus a bounded extract of the card's own plan (goal, done-when and risk
    lines). A fixed allow-list: never a runtime error, model output or any other front-matter field. Empty when the card
    cannot be read."""
    ref = debt.get("task_ref") if isinstance(debt, dict) else None
    if not isinstance(ref, str) or ":" not in ref:
        return {}
    meta = card[0] if card is not None else _card_meta({"task_ref": ref, "repo_id": ref.split(":", 1)[0]}, frontier)
    if not meta:
        return {}
    kind = ", ".join(str(meta[k]) for k in ("task_type", "execution_mode") if meta.get(k))
    recorded = str(debt.get("scope_sha256") or "")
    changed = bool(debt.get("gate") == "owner_approval" and recorded and approval_scope(meta) != recorded)
    notes = meta.get("notes")
    denied = [p for p in (meta.get("denied_paths") or []) if isinstance(p, str)]
    try:
        body = card[1] if card is not None else _contract(frontier, {"ref": ref})[1]
        plan = _plan_extract(body)
    except Exception:
        plan = {}
    return {**plan, "title": meta.get("title") if isinstance(meta.get("title"), str) else "",
            **({"owner_gate_class": meta["owner_gate_class"]} if isinstance(meta.get("owner_gate_class"), str) else {}),
            "what": notes if isinstance(notes, str) else "", "kind": kind,
            "priority": str(meta.get("priority") or ""), "risk": str(meta.get("risk_level") or ""),
            "write_paths": _allowed_paths(meta), "denied_count": len(denied), "scope_changed": changed,
            "result_path": meta.get("result_path") if isinstance(meta.get("result_path"), str) else "",
            "outputs_count": len([o for o in (meta.get("outputs") or []) if isinstance(o, str)])}


def _context_provider():
    """A decision-context function that reads the task cards lazily, once, and only if a card is actually shown."""
    cache = {}

    def provide(debt):
        if "frontier" not in cache:
            cache["frontier"] = refresh_frontier(list(portfolio.LAYOUT))
        return decision_context(debt, cache["frontier"])
    return provide


def _inbox_active() -> bool:
    """True when the phone inbox (src/owner_inbox.py) is configured AND has finished a cycle recently: it then replaces the
    Discord decision cards and the alert channel's "decisions waiting" line and heartbeat, so the owner is not told the same
    thing twice, and a broken inbox never silences the channels that still work."""
    try:
        from src import owner_inbox, owner_inbox_runtime
        status, channel = owner_inbox.load_channel()
        return owner_inbox_runtime.enabled() and status == "ok" and owner_inbox.healthy(fingerprint=channel["fingerprint"])
    except Exception:
        return False


def _offer_owner_inbox():
    """Best-effort: one background cycle of the phone inbox (replies, at most one package, the daily digest)."""
    try:
        from src import owner_inbox_runtime
        return owner_inbox_runtime.offer()
    except Exception:
        log.warning("owner inbox offer failed")
        return None


def _offer_owner_decisions(db):
    """Best-effort: send the owner's pending decision cards (approvals, acceptances) to the private channel,
    each once, at most hourly. It can never affect the run: any failure is swallowed."""
    if _inbox_active():
        return
    try:
        from src import owner_decisions
        owner_decisions.notify(all_owed_reviews(db), context=_context_provider())
    except Exception:
        log.warning("owner decision notification failed")


def _offer_owner_alerts(db=None):
    """Best-effort phone alert for whatever reached the owner-oversight gate: waiting decisions, a run that
    ended or paused, a provider that needs the owner, and the daily heartbeat. It also runs when no run is
    active, because the news that a run just ended (or that decisions are still waiting) arrives exactly then.

    With no valid channel file this reads nothing and starts nothing. Otherwise the reads and the network send
    run on one background worker with its own short-lived session, so the lifecycle tick never waits for them.
    Any failure is swallowed: an alert can never affect a run."""
    try:
        from src import owner_alerts
        owner = owner_alerts.enabled_owner()
        if owner is None:
            return None
        return owner_alerts.start_worker(lambda: _deliver_owner_alerts(owner))
    except Exception:
        log.warning("owner alert failed")
        return None


def _deliver_owner_alerts(owner):
    """Worker body. Reports only on `owner`'s runs and debts (the channel names one owner), never another's.
    Runs are chosen by finish time, so an activation started during the cooldown cannot hide one that just ended.
    The database session is closed before anything touches the network."""
    from datetime import timedelta
    from sqlalchemy import or_
    from core.database import SessionLocal
    from src import owner_alerts
    db = SessionLocal()
    try:
        cutoff = utcnow_naive() - timedelta(hours=owner_alerts.FRESH_RUN_HOURS)
        recent = (db.query(LazyUsageRun).filter(LazyUsageRun.created_by == owner)
                  .filter(or_(LazyUsageRun.state.notin_(TERMINAL), LazyUsageRun.finished_at >= cutoff))
                  .order_by(LazyUsageRun.created_at.desc()).limit(30).all())
        latest = db.query(LazyUsageRun).filter(LazyUsageRun.created_by == owner).order_by(
            LazyUsageRun.created_at.desc()).first()
        if latest is not None and all(run.id != latest.id for run in recent):
            recent.insert(0, latest)           # the heartbeat names the newest run even when it is old news
        views = []
        for run in recent:
            view = run_dict(run)
            view["pause_reason"] = (run.checkpoint or {}).get("pause_reason")
            views.append(view)
        owed = all_owed_reviews(db, owner)
    finally:
        db.close()
    providers = {}
    for name in ("claude", "codex", "glm"):
        try:
            providers[name] = estate_router.provider_allows_dispatch(name)
        except Exception:
            providers[name] = {"state": "unknown"}          # unreadable health is unknown, never "ok"
    owner_alerts.notify(owed, views, providers, expected_owner=owner, inbox=_inbox_active())


def lifecycle_tick():
    from core.database import SessionLocal
    db = SessionLocal()
    try:
        _schedule_pr_sweep(db)
        _observe_merge_evaluation(db)
        # No row means no calls, no frontier scan and no paid work.
        run = db.query(LazyUsageRun).filter(LazyUsageRun.state.notin_(TERMINAL)).first()
        if run is None:
            _offer_owner_alerts(db)
            _offer_owner_inbox()
            return None
        run_id = run.id
        db.commit()
        _refresh_usage()                  # the dispatch gate only reads the cache: probing never runs inside a transaction
        estate_router.reconcile_stale_estate_executions(db, EstateExecution)
        db.commit()
        view = advance(db, run_id)
        _offer_owner_decisions(db)
        _offer_owner_alerts(db)
        _offer_owner_inbox()
        return view
    finally:
        db.close()


async def lazy_usage_lifecycle_loop():
    """Observer by default; only an explicit persisted activation permits work."""
    def advance_second_slot():
        from core.database import SessionLocal
        with SessionLocal() as db:
            run = db.query(LazyUsageRun).filter(LazyUsageRun.state.notin_(TERMINAL)).first()
            if run is None or _concurrency(run) == 1 or not _pending(run) or run.checkpoint["phase"] != "idle":
                return None
            return advance(db, run.id)

    async def tick(action):
        try:
            return await asyncio.to_thread(action)
        except Exception:
            log.exception("lazy usage observation failed; retry on next bounded tick")

    primary = secondary = None
    try:
        while True:
            if primary is None:
                primary = asyncio.create_task(tick(lifecycle_tick))
            done, _ = await asyncio.wait({primary}, timeout=1)
            if not done:
                # An owned advisory can block the primary tick in the router.
                # The second advance shares the same persisted admission
                # fence and leaves estate-wide maintenance to the primary.
                if secondary is None or secondary.done():
                    secondary = asyncio.create_task(tick(advance_second_slot))
                continue
            view = primary.result() or {}
            spare_slot = (view.get("max_concurrent_executions") == 2 and view.get("state") == "running"
                          and len(view["in_flight_execution_ids"]) == 1
                          and not view["checkpoint"].get("slot_retry_at"))
            primary = None
            await asyncio.sleep(1 if spare_slot else LOOP_SECONDS)
    finally:
        for task in (primary, secondary):
            if task is not None and not task.done():
                task.cancel()
