"""Operator controls for durable, explicitly activated lazy usage runs."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictInt

from core.database import LazyUsageRun, get_db_session
from routes.estate_routing_routes import _scope_owner
from src import lazy_usage_runtime as runtime


class Activation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo_scope: list[str] | None = None
    budget_overrides: dict[str, StrictInt] | None = None
    coordinator: dict | None = None
    max_active_work_items_per_operator: StrictInt | None = None
    max_concurrent_executions: StrictInt = 1


class WorkItemParking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_ref: str
    evidence: str
    next_step: str
    exception: str | None = None


class Supersession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    task_refs: list[str]
    reason: str
    evidence: list[str]


class Revocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learning_id: str


class DecisionRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_id: str


class RunControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str


def setup_lazy_usage_routes():
    router = APIRouter(prefix="/api/lazy-usage", tags=["lazy-usage"])

    @router.post("/start")
    def start(request: Request, activation: Activation):
        owner = _scope_owner(request, {"estate:execute"})
        try:
            with get_db_session() as db:
                return runtime.activate_run(db, owner, activation.repo_scope,
                                            activation.budget_overrides, activation.coordinator,
                                            activation.max_active_work_items_per_operator,
                                            activation.max_concurrent_executions)
        except runtime.RunError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc

    @router.get("/status")
    def status(request: Request, run_id: str | None = None):
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        with get_db_session() as db:
            if run_id:
                try:
                    run = runtime._load(db, run_id, owner)
                except runtime.RunError as exc:
                    raise HTTPException(exc.status_code, exc.detail) from exc
            else:
                run = db.query(LazyUsageRun).filter_by(created_by=owner).order_by(LazyUsageRun.created_at.desc()).first()
            view = runtime.run_dict(run) if run else {"state": None, "counters": {}, "budgets": {},
                                                     "checkpoint": {}, "owed_reviews": [],
                                                     "max_concurrent_executions": 1, "in_flight_execution_ids": []}
            wip = runtime.wip_status(db, owner, run)
            if "wip_denials" in view["checkpoint"]:
                view["checkpoint"] = {**view["checkpoint"], "wip_denials": wip["denial_reasons"]}
            return {**view, "wip": wip}

    @router.post("/wip/park")
    def park_work_item(request: Request, payload: WorkItemParking):
        owner = _scope_owner(request, {"estate:execute"})
        try:
            with get_db_session() as db:
                return runtime.park_work_item(db, owner, payload.task_ref, payload.evidence,
                                              payload.next_step, payload.exception)
        except runtime.RunError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc

    @router.get("/queue")
    def queue(request: Request):
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        with get_db_session() as db:
            run = db.query(LazyUsageRun).filter_by(created_by=owner).order_by(LazyUsageRun.created_at.desc()).first()
            if run is not None:
                db.expunge(run)
        return runtime.queue_listing(run)

    @router.get("/decisions")
    def decisions(request: Request):
        """The owner decisions currently pending (ranked cards), read-only; no webhook or secret is returned."""
        from src import owner_decisions
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        with get_db_session() as db:
            run = db.query(LazyUsageRun).filter_by(created_by=owner).order_by(LazyUsageRun.created_at.desc()).first()
            run_id = run.id if run else None
            owed = runtime.all_owed_reviews(db, owner)   # every repository, but only this owner's runs
        cards = owner_decisions.build_cards(owed)
        message = owner_decisions.render(cards, context=runtime._context_provider())
        public = ("key", "gate", "ref", "title", "why", "options", "default", "due", "opened_at", "scope_digest")
        return {"run_id": run_id,
                "cards": [{k: (c[k] if isinstance(c.get(k), str) else "") for k in public} for c in cards],
                "message": message}

    @router.get("/learnings")
    def learnings(request: Request, limit: int = 50):
        """Advisor learnings (adopted hints and proposals), read-only."""
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        from src import lazy_usage_advisor as advisor
        with get_db_session() as db:
            return {"learnings": advisor.list_learnings(db, owner, limit), "in_force": advisor.learnings_in_force(db, owner)}

    @router.post("/learnings/revoke")
    def revoke_learning(request: Request, body: Revocation):
        owner = _scope_owner(request, {"estate:execute"})
        from src import lazy_usage_advisor as advisor
        with get_db_session() as db:
            if not advisor.revoke(db, body.learning_id, owner):
                raise HTTPException(404, "learning not found or already revoked")
            return {"revoked": body.learning_id}

    @router.get("/owner-decisions")
    def owner_decisions_listing(request: Request, limit: int = 50):
        """The owner decision ledger: approvals, declines and snoozes (by the owner or a delegated advisor), read-only."""
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        from src import owner_ledger
        with get_db_session() as db:
            return {"decisions": owner_ledger.listing(db, owner, limit)}

    @router.post("/owner-decisions/revoke")
    def revoke_decision(request: Request, body: DecisionRevocation):
        owner = _scope_owner(request, {"estate:execute"})
        from src import owner_ledger
        with get_db_session() as db:
            if not owner_ledger.revoke(db, body.decision_id, owner):
                raise HTTPException(404, "decision not found or already revoked")
            return {"revoked": body.decision_id}

    @router.get("/history")
    def history(request: Request, limit: int = 20):
        owner = _scope_owner(request, {"estate:read", "estate:execute"})
        with get_db_session() as db:
            rows = db.query(LazyUsageRun).filter_by(created_by=owner).order_by(
                LazyUsageRun.created_at.desc()).limit(max(1, min(limit, 100))).all()
            return {"runs": [runtime.run_dict(run) for run in rows]}

    def control(request, payload, function):
        owner = _scope_owner(request, {"estate:execute"})
        try:
            with get_db_session() as db:
                return function(db, payload.run_id, owner)
        except runtime.RunError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc

    @router.post("/supersede")
    def supersede(request: Request, payload: Supersession):
        # The owner's evidenced decision to retire review debts that rest on unusable output.
        owner = _scope_owner(request, {"estate:execute"})
        try:
            with get_db_session() as db:
                return runtime.supersede_review_debts(db, owner, payload.run_id, payload.task_refs,
                                                      reason=payload.reason, evidence=payload.evidence)
        except runtime.RunError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc

    @router.post("/stop")
    def stop(request: Request, payload: RunControl):
        return control(request, payload, runtime.stop_run)

    @router.post("/pause")
    def pause(request: Request, payload: RunControl):
        return control(request, payload, runtime.pause_run)

    @router.post("/resume")
    def resume(request: Request, payload: RunControl):
        return control(request, payload, runtime.resume_run)

    return router
