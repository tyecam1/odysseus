from datetime import datetime, timedelta, timezone

from src import estate_router, estate_worker_client

ROUTE = {"route": {"host": "lab"}, "decision_id": "decision"}


def _capture(monkeypatch):
    seen = {}

    def fake_dispatch(host_id, executor, task, **kwargs):
        seen.update(host_id=host_id, executor=executor, **kwargs)
        return {"ok": True, "executed": True}

    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    monkeypatch.setattr(estate_router, "_record_advisory_call", lambda *args: None)
    return seen


def test_activation_advisory_gets_the_larger_ceiling(monkeypatch):
    seen = _capture(monkeypatch)
    deadline = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()

    estate_router._dispatch_advisory_call({"objective": "reconnoitre", "_activation_deadline": deadline}, ROUTE)

    assert seen["timeout"] == estate_router.ACTIVATION_ADVISORY_TIMEOUT_SECONDS == 600.0


def test_interactive_advisory_keeps_the_historical_bound(monkeypatch):
    seen = _capture(monkeypatch)

    estate_router._dispatch_advisory_call({"objective": "review"}, ROUTE)

    assert seen["timeout"] == estate_router.ADVISORY_TIMEOUT_SECONDS == 180.0


def test_activation_deadline_still_clamps_the_larger_ceiling(monkeypatch):
    payloads = []

    def call_worker(host_id, verb, payload, *, deadline_s):
        payloads.append(payload)
        return {"result": {"ok": True, "executed": True}, "attestation": {"host_id": host_id}}

    monkeypatch.setattr(estate_worker_client, "call_worker", call_worker)
    monkeypatch.setattr(estate_router, "_load_yaml", lambda name: {"hosts": []})
    deadline = (datetime.now(timezone.utc) + timedelta(seconds=40)).isoformat()

    estate_router._dispatch_read_only(
        "lab", "codex", {"objective": "reconnoitre", "_activation_deadline": deadline},
        timeout=estate_router.ACTIVATION_ADVISORY_TIMEOUT_SECONDS)

    assert 35.0 <= payloads[0]["timeout_s"] <= 40.0


def test_larger_ceiling_reaches_the_worker_payload(monkeypatch):
    payloads = []

    def call_worker(host_id, verb, payload, *, deadline_s):
        payloads.append((payload, deadline_s))
        return {"result": {"ok": True, "executed": True}, "attestation": {"host_id": host_id}}

    monkeypatch.setattr(estate_worker_client, "call_worker", call_worker)
    monkeypatch.setattr(estate_router, "_load_yaml", lambda name: {"hosts": []})
    deadline = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

    estate_router._dispatch_read_only(
        "lab", "codex", {"objective": "reconnoitre", "_activation_deadline": deadline},
        timeout=estate_router.ACTIVATION_ADVISORY_TIMEOUT_SECONDS)

    payload, deadline_s = payloads[0]
    assert payload["timeout_s"] == 600.0
    assert deadline_s == 615.0
