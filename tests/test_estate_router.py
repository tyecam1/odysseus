"""Tests for src/estate_router.py — the central model+host routing
authority (docs/aoteru-model-host-routing-contract.md, Phase B).

Uses a fixture config dir (not the real repo config/) so these tests don't
break when the real estate/models registries change, and don't depend on
this machine's actual hostname/tailnet state.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest
import yaml

import src.estate_router as estate_router
from tests.test_estate_execution_runtime import runtime_db  # noqa: F401

_CODEX_PROCESS_GROUP_FIXTURE = Path(__file__).parent / "fixtures" / "codex_process_group_probe.sh"


@pytest.fixture(autouse=True)
def _mock_latest_model_for_existing_executor_tests(monkeypatch):
    # Existing sandbox/process-group tests exercise CLI mechanics, not the
    # authenticated catalogue. Catalogue selection has independent tests.
    monkeypatch.setattr(estate_router, "resolve_latest_codex_model", lambda _: "gpt-6.1-sol", raising=False)


@pytest.fixture
def fixture_config(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_dir.mkdir()

    (config_dir / "estate.yaml").write_text(yaml.safe_dump({
        "hosts": [
            {
                "id": "test-lab", "hostname": "THIS-HOST", "role": "lab", "tailscale": True,
                "identity_verified": True,
                # Stage 7: the paid lane requires `codex` qualified on route.host
                # (the shipped lab config qualifies it too).
                "worker": {"enabled": True, "transport": "local", "qualified_executors": ["local", "codex"]},
            },
            {
                "id": "test-home", "hostname": "OTHER-HOST", "role": "home", "tailscale": False,
                "identity_verified": True,
                "worker": {"enabled": True, "transport": "ssh", "qualified_executors": ["local"]},
            },
            {
                "id": "test-interface", "hostname": "INTERFACE-HOST", "role": "interface", "tailscale": True,
                "identity_verified": True,
            },
        ],
    }))
    (config_dir / "models.yaml").write_text(yaml.safe_dump({
        "paid_providers": [{"name": "codex", "concrete_model_label": "codex-cli"}],
        "default_paid_provider": "codex",
        "capabilities": [
            {"alias": "local-fast", "binding": "test-model-fast", "qualified_hosts": {"test-lab": {"evidence": "t"}, "test-home": {"evidence": "t"}}},
            {"alias": "reasoning-strong", "binding": None},
        ],
    }))

    monkeypatch.setattr(estate_router, "_CONFIG_DIR", config_dir)
    monkeypatch.setattr(socket, "gethostname", lambda: "THIS-HOST")

    # Stage 5: eligible_hosts()/resolve_alias(host_id=...)/_select_host()
    # all now call through to a real worker via estate_worker_client — a
    # real LocalTransport would subprocess against the *actual* checkout's
    # config/estate.yaml, not this fixture's, and always fail identity
    # checks. Fake a healthy worker for any host by default; tests that
    # care about a specific health/inventory shape override these.
    import src.estate_worker_client as estate_worker_client

    def _fake_worker_health(host_id, *, deadline_s=20.0):
        return {
            "ollama": {"reachable": True, "base_url": "http://127.0.0.1:11434", "error": None},
            "codex": {"available": True, "detail": "/usr/bin/codex"},
            "gpu_yield": {"active": False, "reason": "idle"},
            "in_flight": [],
        }

    def _fake_worker_inventory(host_id, models_of_interest=None, *, deadline_s=30.0):
        names = list(models_of_interest or [])
        return {
            "models": [{"name": name, "digest": "fake"} for name in names],
            "context": {name: {"length": 8192, "known": True} for name in names},
        }

    def _fake_worker_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        # Default: any repo resolves on any host. Tests exercising repo
        # locality (Stage 5 review finding) override this per host.
        return {"resolved": True, "path": f"/fake/{host_id}/{repo_id}", "head_sha": "fake", "branch": "main", "clean": True}

    monkeypatch.setattr(estate_worker_client, "worker_health", _fake_worker_health)
    monkeypatch.setattr(estate_worker_client, "worker_inventory", _fake_worker_inventory)
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", _fake_worker_repo_probe)
    return config_dir


def _wait_for_pid_exit(pid: int, *, timeout: float = 5.0) -> bool:
    proc_path = Path(f"/proc/{pid}")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not proc_path.exists():
            return True
        time.sleep(0.05)
    return not proc_path.exists()


def test_eligible_hosts_excludes_interface_role(fixture_config):
    hosts = estate_router.eligible_hosts()
    ids = {h["host_id"] for h in hosts}
    assert "test-interface" not in ids, "interface role must never be a routing candidate (invariant 9)"
    assert {"test-lab", "test-home"} == ids


def test_eligible_hosts_this_host_is_reachable_by_construction(fixture_config):
    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts()}
    assert hosts["test-lab"]["eligible"] is True
    assert hosts["test-lab"]["reason"] == "this host"


def test_current_host_id_matches_registered_hostname(fixture_config):
    assert estate_router.current_host_id() == "test-lab"


def test_current_host_id_none_when_hostname_not_registered(fixture_config, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "UNREGISTERED-HOST")
    assert estate_router.current_host_id() is None


def test_eligible_hosts_home_fails_truthfully_not_a_tailnet_member(fixture_config):
    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts()}
    assert hosts["test-home"]["eligible"] is False
    assert "not a tailnet member" in hosts["test-home"]["reason"]


def _make_home_reachable(fixture_config) -> None:
    """Test-only helper: test-home starts out unreachable (not a tailnet
    member) in `fixture_config` -- repo-locality tests need both hosts
    reachable so the repo check itself is what's under test."""
    estate = yaml.safe_load((fixture_config / "estate.yaml").read_text())
    for host in estate["hosts"]:
        if host["id"] == "test-home":
            host["tailscale"] = True
    (fixture_config / "estate.yaml").write_text(yaml.safe_dump(estate))


def test_eligible_hosts_excludes_host_missing_the_requested_repo(fixture_config, monkeypatch):
    """Stage 5 review finding: repo locality was missing entirely from
    host selection -- a host with no evidence the repo resolves there
    must not be treated as eligible for a repo-scoped task."""
    _make_home_reachable(fixture_config)
    import src.estate_worker_client as estate_worker_client

    def fake_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        return {"resolved": host_id == "test-lab"}
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", fake_repo_probe)

    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts("test-repo")}
    assert hosts["test-lab"]["eligible"] is True
    assert hosts["test-home"]["eligible"] is False
    assert "does not resolve" in hosts["test-home"]["reason"]


def test_eligible_hosts_repo_probe_failure_is_ineligible_not_a_crash(fixture_config, monkeypatch):
    _make_home_reachable(fixture_config)
    import src.estate_worker_client as estate_worker_client
    from src.estate_worker_client import WorkerTransportError

    def fake_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        if host_id == "test-home":
            raise WorkerTransportError("worker_unreachable", "connection refused")
        return {"resolved": True}
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", fake_repo_probe)

    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts("test-repo")}
    assert hosts["test-lab"]["eligible"] is True
    assert hosts["test-home"]["eligible"] is False
    assert "probe failed" in hosts["test-home"]["reason"]


def test_resolve_route_auto_skips_host_missing_repo(fixture_config, monkeypatch):
    """'auto routing skips a healthy/model-capable host that lacks the
    requested repo and selects another qualified host that has it.'"""
    _make_home_reachable(fixture_config)
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client

    def fake_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        return {"resolved": host_id == "test-lab"}
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", fake_repo_probe)

    route = estate_router.resolve_route({
        "task_class": "coding", "repo": "test-repo",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert route["ok"] is True
    assert route["route"]["host"] == "test-lab"


def test_resolve_route_auto_skips_higher_priority_host_missing_repo(fixture_config, monkeypatch):
    """Adversarial version of the test above (pre-Stage-6 review finding):
    in `fixture_config`'s estate order, lab is both first *and* the host
    with the repo, so that test alone can't distinguish "repo locality
    actually filtered the ineligible host" from "lab just happened to be
    first anyway." Here the *first* candidate in estate order
    (test-home) is healthy and model-capable but lacks the repo, and the
    *second* (test-lab) has it -- auto routing must still select
    test-lab, proving eligibility filtering (not host-list order alone)
    is what drives the selection."""
    estate = yaml.safe_load((fixture_config / "estate.yaml").read_text())
    hosts_by_id = {h["id"]: h for h in estate["hosts"]}
    hosts_by_id["test-home"]["tailscale"] = True
    estate["hosts"] = [
        hosts_by_id["test-home"], hosts_by_id["test-lab"], hosts_by_id["test-interface"],
    ]
    (fixture_config / "estate.yaml").write_text(yaml.safe_dump(estate))
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client

    def fake_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        return {"resolved": host_id == "test-lab"}
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", fake_repo_probe)

    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts("test-repo")}
    assert list(hosts) == ["test-home", "test-lab"]  # confirms home really is checked first
    assert hosts["test-home"]["eligible"] is False

    route = estate_router.resolve_route({
        "task_class": "coding", "repo": "test-repo",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert route["ok"] is True
    assert route["route"]["host"] == "test-lab"


def test_resolve_route_explicit_requested_host_missing_repo_fails_before_dispatch(fixture_config, monkeypatch):
    """'explicit requested_host with the repo absent fails before
    execution' -- never silently substituted."""
    _make_home_reachable(fixture_config)
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client

    def fake_repo_probe(host_id, repo_id, *, deadline_s=15.0):
        return {"resolved": host_id == "test-lab"}
    monkeypatch.setattr(estate_worker_client, "worker_repo_probe", fake_repo_probe)

    route = estate_router.resolve_route({
        "task_class": "coding", "repo": "test-repo",
        "placement": {"requested_host": "test-home"},
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert route["ok"] is False
    assert "test-home" in route["error"]


def test_resolve_route_no_candidate_has_repo_is_truthfully_blocked(fixture_config, monkeypatch):
    """'no candidate with repo -> truthful blocked route.'"""
    _make_home_reachable(fixture_config)
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client
    monkeypatch.setattr(
        estate_worker_client, "worker_repo_probe",
        lambda host_id, repo_id, **k: {"resolved": False},
    )

    route = estate_router.resolve_route({
        "task_class": "coding", "repo": "test-repo",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert route["ok"] is False
    assert route["error"] == "no eligible host"


def test_select_host_codex_escalation_evidence_matches_selected_host(fixture_config, monkeypatch):
    """Stage 5 review finding: when `_select_host` falls through to a
    codex-qualified host for escalation, the returned
    `capability_resolutions` must describe *that* host -- not
    `eligible[0]`, which a route selecting a different host must never
    carry as its alias/capability evidence."""
    import src.estate_worker_client as estate_worker_client

    def fake_worker_health(host_id, *, deadline_s=20.0):
        return {
            "ollama": {"reachable": True, "base_url": "x", "error": None},
            "codex": {"available": host_id == "test-home"},
            "gpu_yield": {"active": False, "reason": "idle"},
            "in_flight": [],
        }
    monkeypatch.setattr(estate_worker_client, "worker_health", fake_worker_health)

    def fake_resolve_alias(alias, host_id=None):
        # Unresolved everywhere (forces the codex fallback path), but
        # the reason names the host it was actually checked against.
        return {
            "alias": alias, "resolved": False, "concrete_model": "test-model-fast",
            "reason": f"unavailable on {host_id}",
        }
    monkeypatch.setattr(estate_router, "resolve_alias", fake_resolve_alias)

    eligible = [
        {"host_id": "test-lab", "role": "lab", "qualified_executors": ["local", "codex"]},
        {"host_id": "test-home", "role": "home", "qualified_executors": ["local", "codex"]},
    ]
    host, resolutions, executor = estate_router._select_host(eligible, ["local-fast"])
    assert host["host_id"] == "test-home"
    assert executor == "none"
    assert resolutions[0]["reason"] == "unavailable on test-home"


def test_home_identity_verified_but_worker_disabled_is_ineligible_with_worker_reason(fixture_config):
    estate = yaml.safe_load((fixture_config / "estate.yaml").read_text())
    for host in estate["hosts"]:
        if host["id"] == "test-home":
            host["worker"]["enabled"] = False
    (fixture_config / "estate.yaml").write_text(yaml.safe_dump(estate))

    hosts = {h["host_id"]: h for h in estate_router.eligible_hosts()}
    assert hosts["test-home"]["eligible"] is False
    assert hosts["test-home"]["identity_verified"] is True
    assert hosts["test-home"]["worker_enabled"] is False
    assert hosts["test-home"]["reason"] == (
        "test-home identity verified; worker not enabled (worker qualification pending)"
    )


def test_legacy_verified_false_still_blocks(fixture_config):
    reachable, reason = estate_router.host_reachable(
        {
            "id": "legacy-home", "hostname": "THIS-HOST", "verified": False,
            "worker": {"enabled": True},
        },
        "THIS-HOST",
    )
    assert reachable is False
    assert reason == "legacy-home identity not verified"


def test_missing_identity_keys_fail_closed(fixture_config):
    reachable, reason = estate_router.host_reachable(
        {"id": "unknown-host", "hostname": "THIS-HOST", "worker": {"enabled": True}},
        "THIS-HOST",
    )
    assert reachable is False
    assert reason == "unknown-host identity not verified"


def test_identity_verified_never_implies_worker_enabled(fixture_config):
    host = {"id": "identity-only", "hostname": "THIS-HOST", "identity_verified": True}
    assert estate_router.host_static_state(host)["worker_enabled"] is False
    reachable, reason = estate_router.host_reachable(host, "THIS-HOST")
    assert reachable is False
    assert reason == (
        "identity-only identity verified; worker not enabled (worker qualification pending)"
    )


def test_shipped_estate_config_home_worker_is_compute_only_and_pinned():
    """Stage 8: home is enabled for deterministic compute and, since the live canary on a free GPU
    (lm4-canary-be6cd25f2a, docs/aoteru-multihost-execution-evidence.md), local inference. It must never gain write
    authority by accident: `codex` and `codex-write` stay unqualified (operator decision; S6.12 Windows job
    objects are not implemented), and the transport stays pinned."""
    import base64
    import hashlib

    estate_path = Path(__file__).parents[1] / "config" / "estate.yaml"
    estate = yaml.safe_load(estate_path.read_text())
    home = next(host for host in estate["hosts"] if host["id"] == "desktop-in7o23d")
    worker = home["worker"]
    assert worker["enabled"] is True and worker["transport"] == "ssh"
    assert worker["qualified_executors"] == ["deterministic", "local"]
    assert "codex-write" not in worker["qualified_executors"] and "codex" not in worker["qualified_executors"]

    # the host key is pinned and is exactly the documented, operator-supplied fingerprint
    ssh = worker["ssh"]
    assert ssh["target"] and ssh["host_public_key"]
    blob = base64.b64decode(ssh["host_public_key"].split()[1])
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    assert fingerprint == "SHA256:rmuPA4DUnFnR8UPXBHrksljQbT86l2aZZAztNZ1TIeU"

    # Windows OpenSSH already runs a forced command through cmd.exe: a nested `cmd.exe /c` loses the `cd /d`
    assert "cmd.exe" not in ssh["command"] and ssh["command"].startswith("cd /d ")

    # qualification evidence names a file that exists
    for evidence in worker["qualification_evidence"]:
        assert (Path(__file__).parents[1] / evidence).is_file(), evidence


def test_no_alias_is_qualified_on_home_without_benchmark_evidence():
    """Home may only appear under an alias's `qualified_hosts` once a passing benchmark is recorded for it."""
    models = yaml.safe_load((Path(__file__).parents[1] / "config" / "models.yaml").read_text())
    for entry in models["capabilities"]:
        home = (entry.get("qualified_hosts") or {}).get("desktop-in7o23d")
        if home is not None:
            assert home.get("evidence"), f"{entry['alias']} is qualified on home without recorded evidence"


def test_shipped_estate_config_lab_worker_local():
    estate_path = Path(__file__).parents[1] / "config" / "estate.yaml"
    estate = yaml.safe_load(estate_path.read_text())
    lab = next(host for host in estate["hosts"] if host["id"] == "hz2-workstation")
    assert lab["identity_verified"] is True
    assert lab["worker"]["enabled"] is True
    assert lab["worker"]["transport"] == "local"


def test_resolve_alias_bound_and_live(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    result = estate_router.resolve_alias("local-fast")
    assert result == {
        "alias": "local-fast", "resolved": True,
        "concrete_model": "test-model-fast", "evidence": None,
    }


def test_resolve_alias_bound_but_not_live_fails_truthfully(fixture_config, monkeypatch):
    """P9 fault test: a config binding alone is not proof the model is
    actually loadable right now (Ollama could be down, model removed)."""
    monkeypatch.setattr(
        estate_router, "_ollama_model_live",
        lambda model, timeout=3.0: (False, "Ollama unreachable at http://127.0.0.1:11434: connection refused"),
    )
    result = estate_router.resolve_alias("local-fast")
    assert result["resolved"] is False
    assert "not currently live" in result["reason"]
    assert result["concrete_model"] == "test-model-fast"  # still reported, for diagnosis


def test_resolve_alias_unbound_fails_truthfully_not_silently(fixture_config):
    result = estate_router.resolve_alias("reasoning-strong")
    assert result["resolved"] is False
    assert "no evidence-backed binding" in result["reason"]


def test_resolve_alias_gpu_heavy_eligible_when_idle(fixture_config, monkeypatch):
    """P12.4 idle state: a gpu_priority: yield_to_experiment alias resolves
    normally when no experiment is reserved/active."""
    models_path = fixture_config / "models.yaml"
    data = yaml.safe_load(models_path.read_text())
    data["capabilities"][1] = {"alias": "reasoning-strong", "binding": "test-heavy-model", "gpu_priority": "yield_to_experiment", "qualified_hosts": {"test-lab": {"evidence": "t"}, "test-home": {"evidence": "t"}}}
    models_path.write_text(yaml.safe_dump(data))
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    monkeypatch.setattr(estate_router, "experiment_priority_active", lambda: (False, "idle"))

    result = estate_router.resolve_alias("reasoning-strong")
    assert result["resolved"] is True
    assert result["concrete_model"] == "test-heavy-model"


def test_resolve_alias_gpu_heavy_withheld_when_experiment_active(fixture_config, monkeypatch):
    """P12.4 reserved state: robotics experiments outrank background
    Aoteru model use (boundary 5) — a heavy alias must fail truthfully,
    not silently degrade or contend for the GPU, while a reservation is
    active. A non-heavy alias (local-fast) is unaffected."""
    models_path = fixture_config / "models.yaml"
    data = yaml.safe_load(models_path.read_text())
    data["capabilities"][1] = {"alias": "reasoning-strong", "binding": "test-heavy-model", "gpu_priority": "yield_to_experiment", "qualified_hosts": {"test-lab": {"evidence": "t"}, "test-home": {"evidence": "t"}}}
    models_path.write_text(yaml.safe_dump(data))
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    monkeypatch.setattr(estate_router, "experiment_priority_active", lambda: (True, "robotics run reserved"))

    heavy = estate_router.resolve_alias("reasoning-strong")
    assert heavy["resolved"] is False
    assert "experiment priority active" in heavy["reason"]

    light = estate_router.resolve_alias("local-fast")
    assert light["resolved"] is True


def test_resolve_alias_unknown(fixture_config):
    result = estate_router.resolve_alias("does-not-exist")
    assert result["resolved"] is False
    assert "unknown alias" in result["reason"]


def test_malformed_config_fails_cleanly_not_a_raw_traceback(fixture_config):
    """P9 fault test ("stale inventory"): a malformed registry file must
    raise a clear, catchable error, not an unhandled yaml.YAMLError."""
    (fixture_config / "models.yaml").write_text("not: valid: yaml: [")
    with pytest.raises(estate_router.RoutingConfigError, match="models.yaml is malformed"):
        estate_router.resolve_alias("local-fast")


def test_resolve_route_deterministic_task_needs_no_model(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    route = estate_router.resolve_route({"task_class": "audit"})
    assert route["ok"] is True
    assert route["route"]["executor"] == "deterministic"
    assert route["route"]["host"] == "test-lab"


def test_resolve_route_bound_alias_resolves_to_local(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    route = estate_router.resolve_route({
        "task_class": "coding", "requirements": {"capabilities": ["local-fast"]},
    })
    assert route["ok"] is True
    assert route["route"]["executor"] == "local"
    assert route["route"]["concrete_model"] == "test-model-fast"


def test_resolve_route_validates_all_capabilities_not_just_first(fixture_config, monkeypatch):
    """Finding: 'validate all requested capabilities rather than only the
    first.' Two capabilities requested, first bound+live, second unbound
    — the route must fail even though capabilities[0] alone would pass."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    route = estate_router.resolve_route({
        "task_class": "coding",
        "requirements": {"capabilities": ["local-fast", "reasoning-strong"]},
    })
    assert route["ok"] is False
    assert route["route"]["executor"] == "none"
    assert len(route["capability_resolutions"]) == 2
    assert route["capability_resolutions"][0]["resolved"] is True
    assert route["capability_resolutions"][1]["resolved"] is False


def test_resolve_route_all_capabilities_resolved_succeeds(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    (fixture_config / "models.yaml").write_text(yaml.safe_dump({
        "capabilities": [
            {"alias": "local-fast", "binding": "test-model-fast", "qualified_hosts": {"test-lab": {"evidence": "t"}, "test-home": {"evidence": "t"}}},
            {"alias": "embedding", "binding": "test-model-embed", "qualified_hosts": {"test-lab": {"evidence": "t"}, "test-home": {"evidence": "t"}}},
        ],
    }))
    route = estate_router.resolve_route({
        "task_class": "coding",
        "requirements": {"capabilities": ["local-fast", "embedding"]},
    })
    assert route["ok"] is True
    assert route["route"]["executor"] == "local"


def test_resolve_route_explicit_requested_host_narrows_eligibility(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    route = estate_router.resolve_route({
        "task_class": "audit", "placement": {"requested_host": "test-lab"},
    })
    assert route["ok"] is True
    assert route["route"]["host"] == "test-lab"


def test_resolve_route_explicit_requested_host_fails_truthfully_when_ineligible(fixture_config, monkeypatch):
    """Must not silently substitute a different (eligible) host when the
    caller explicitly asked for one that isn't eligible."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    route = estate_router.resolve_route({
        "task_class": "audit", "placement": {"requested_host": "test-home"},
    })
    assert route["ok"] is False
    assert "test-home" in route["error"]


def test_resolve_route_quality_floor_never_fabricated(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    route = estate_router.resolve_route({
        "task_class": "coding",
        "requirements": {"capabilities": ["local-fast"]},
        "routing": {"quality_floor": "high"},
    })
    assert route["ok"] is False
    assert "quality_floor_error" in route
    assert "no benchmarked quality" in route["quality_floor_error"]


def test_resolve_route_context_tokens_exceeding_known_window_fails_truthfully(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client
    monkeypatch.setattr(
        estate_worker_client, "worker_inventory",
        lambda host_id, models=None, *, deadline_s=30.0: {
            "models": [{"name": "test-model-fast"}],
            "context": {"test-model-fast": {"length": 8192, "known": True}},
        },
    )
    route = estate_router.resolve_route({
        "task_class": "coding",
        "requirements": {"capabilities": ["local-fast"], "context_tokens": 32000},
    })
    assert route["ok"] is False
    assert "context_error" in route


def test_resolve_route_context_tokens_unknown_window_reported_not_assumed(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    import src.estate_worker_client as estate_worker_client
    monkeypatch.setattr(
        estate_worker_client, "worker_inventory",
        lambda host_id, models=None, *, deadline_s=30.0: {
            "models": [{"name": "test-model-fast"}],
            "context": {"test-model-fast": {"length": 0, "known": False}},
        },
    )
    route = estate_router.resolve_route({
        "task_class": "coding",
        "requirements": {"capabilities": ["local-fast"], "context_tokens": 32000},
    })
    assert route["ok"] is True  # unknown != exceeded — not silently blocked either
    assert "context_note" in route
    assert "could not be verified" in route["context_note"]


def test_resolve_route_budget_fields_reported_as_unverified_not_silently_ignored(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    route = estate_router.resolve_route({
        "task_class": "audit", "budget": {"max_worker_calls": 3},
    })
    assert route["ok"] is True
    assert "budget.max_worker_calls" in route["unverified_constraints"]


def test_resolve_route_unbound_alias_needs_escalation_not_silent_failure(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    route = estate_router.resolve_route({
        "task_class": "research", "requirements": {"capabilities": ["reasoning-strong"]},
    })
    assert route["ok"] is False
    assert route["route"]["executor"] == "none"
    assert route["alias_resolution"]["resolved"] is False


# --- run_task / execute_local: closes "resolves routes but does not execute them" ---

def _fake_placement(host_id: str) -> dict:
    return {"routed_host": host_id, "executed_host": host_id, "attested": True, "transport": "local"}


def test_run_task_executes_local_route_and_persists_outcome(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        assert executor == "local"
        return {"ok": True, "output": "pong", "latency_ms": 42, "placement": _fake_placement(host_id)}
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["executed"] is True
    assert result["execution"]["output"] == "pong"
    assert result["deterministic_gate"] == "pass"
    assert recorded["status"] == "complete"
    assert recorded["deterministic_gate"] == "pass"
    assert recorded["executed_host_id"] == "test-lab"


def test_run_task_passes_multimodal_objective_through_unmodified(fixture_config, monkeypatch):
    """P12.2: run_task() must carry OpenAI-style multimodal content
    (text + image_url blocks) through to the worker dispatch unchanged,
    not stringify or drop it — closing the gap LM4 found where vision
    tasks had to bypass run_task() and call resolve_route()+llm_call
    directly."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    received = {}

    def fake_dispatch(host_id, executor, task, **k):
        received["objective"] = task["objective"]
        return {"ok": True, "output": "7421", "latency_ms": 10, "placement": _fake_placement(host_id)}

    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)

    multimodal_objective = [
        {"type": "text", "text": "What number is shown?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]
    result = estate_router.run_task({
        "task_class": "document_image_understanding",
        "objective": multimodal_objective,
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["executed"] is True
    assert result["deterministic_gate"] == "pass"
    assert received["objective"] == multimodal_objective


def test_run_task_marks_empty_output_as_failed_gate(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        return {"ok": True, "output": "", "latency_ms": 5, "placement": _fake_placement(host_id)}
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    # An attested worker did run (placement.executed_host is set) — the
    # attempt happened, it just produced nothing usable, distinct from
    # the dispatch never reaching an attested host at all (the next two
    # tests below).
    assert result["executed"] is True
    assert result["deterministic_gate"] == "fail"
    assert recorded["status"] == "failed"
    assert recorded["escalation_reason"] == "worker_failed"


def test_run_task_records_worker_disappearance_as_failed_not_a_crash(fixture_config, monkeypatch):
    """Workstream J: 'worker/model/provider disappearance mid-task' — a
    model that resolved as live at routing time but errors out entirely
    by execution time (e.g. unloaded, host restarted, Ollama itself
    down) must be recorded as a truthful failed RoutingDecision, not
    raise or silently report success. Distinct from the empty-output test
    above only in *why* the attested worker's own attempt failed
    (execute_local itself reporting ok=False inside the worker, the
    actual disappearance shape) — the worker still attested it actually
    ran the task, so `executed` stays True; only the deterministic gate
    fails. `_dispatch_read_only` is the seam this crosses now (Stage 3),
    not `execute_local` directly, which only ever runs worker-side."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        return {
            "ok": False, "error": "502: Upstream ... 404: model not found", "retries": 0,
            "latency_ms": 42, "placement": _fake_placement(host_id),
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["executed"] is True
    assert result["deterministic_gate"] == "fail"
    assert result["execution"]["ok"] is False
    assert recorded["status"] == "failed"
    assert recorded["escalation_reason"] == "worker_failed"
    assert recorded["executed_host_id"] == "test-lab"


def test_run_task_local_dispatch_failure_is_not_executed(fixture_config, monkeypatch):
    """Stage 3 review finding: a transport/protocol/pre-execution worker
    failure — no host ever attested it ran anything — must report
    `executed: False`, `placement.executed_host: None`, and truthful
    failure telemetry. There is no in-process or alternate-host fallback:
    a failed dispatch is reported as a failed dispatch. `status` is
    `failed`, not `blocked` — routing itself succeeded, dispatch is what
    failed (pre-Stage-6 review finding; `blocked` stays reserved for
    pre-execution admission/authority refusals that never reach
    dispatch)."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        return {
            "ok": False, "error": "worker unreachable: worker_unreachable: connection refused",
            "error_code": "worker_unreachable",
            "placement": {"routed_host": host_id, "executed_host": None, "attested": False, "transport": "local"},
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["ok"] is False
    assert result["executed"] is False
    assert result["placement"]["executed_host"] is None
    assert result["execution_error"]
    assert recorded["status"] == "failed"
    assert recorded["escalation_reason"] == "worker_failed"


def test_run_task_codex_read_only_dispatch_failure_is_not_executed(fixture_config, monkeypatch):
    """Same truthful-failure requirement as the local case above, for the
    advisory (read-only) Codex escalation path."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")

    def fake_dispatch(host_id, executor, task, **k):
        assert executor == "codex"
        return {
            "ok": False, "error": "worker unreachable: worker_unreachable: connection refused",
            "error_code": "worker_unreachable",
            "placement": {"routed_host": host_id, "executed_host": None, "attested": False, "transport": "ssh"},
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "fix the bug",
        "requirements": {"capabilities": ["code-strong"]},
        "routing": {"allow_paid_escalation": True},
    })
    assert result["ok"] is False
    assert result["executed"] is False
    assert result["placement"]["executed_host"] is None
    assert result["execution_error"]
    assert recorded["status"] == "failed"
    assert recorded["escalation_reason"] == "worker_failed"


def test_run_task_local_placement_mismatch_preserves_observed_host_in_telemetry(fixture_config, monkeypatch):
    """Pre-Stage-6 review finding: a placement mismatch must fail closed
    (never executed) while still telling routing telemetry *which* host
    actually attested wrongly, via
    `actual_route = "placement_mismatch:<observed-host>"`."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        return {
            "ok": False, "error": "attested host 'test-home' does not match routed host 'test-lab'",
            "error_code": "placement_mismatch",
            "placement": {
                "routed_host": host_id, "executed_host": None, "attested": False,
                "transport": "local", "observed_host": "test-home",
            },
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["ok"] is False
    assert result["executed"] is False
    assert result["placement"]["executed_host"] is None
    assert result["placement"]["observed_host"] == "test-home"
    assert recorded["status"] == "failed"
    assert recorded["escalation_reason"] == "worker_failed"
    assert recorded["actual_route"] == "placement_mismatch:test-home"


def test_run_task_codex_read_only_placement_mismatch_preserves_observed_host_in_telemetry(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")

    def fake_dispatch(host_id, executor, task, **k):
        assert executor == "codex"
        return {
            "ok": False, "error": "attested host 'test-home' does not match routed host 'test-lab'",
            "error_code": "placement_mismatch",
            "placement": {
                "routed_host": host_id, "executed_host": None, "attested": False,
                "transport": "ssh", "observed_host": "test-home",
            },
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "fix the bug",
        "requirements": {"capabilities": ["code-strong"]},
        "routing": {"allow_paid_escalation": True},
    })
    assert result["ok"] is False
    assert result["executed"] is False
    assert result["placement"]["executed_host"] is None
    assert result["placement"]["observed_host"] == "test-home"
    assert recorded["status"] == "failed"
    assert recorded["actual_route"] == "placement_mismatch:test-home"


def test_run_task_worker_unreachable_leaves_actual_route_unset(fixture_config, monkeypatch):
    """A plain transport failure (no attested host observed at all) must
    not fabricate a `placement_mismatch:*` actual_route -- that string is
    reserved for a genuine observed-but-wrong attestation."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **k):
        return {
            "ok": False, "error": "local worker timed out", "error_code": "worker_unreachable",
            "placement": {"routed_host": host_id, "executed_host": None, "attested": False, "transport": "local"},
        }
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert "actual_route" not in recorded or recorded["actual_route"] is None


def test_run_task_does_not_execute_deterministic_route(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    called = []
    monkeypatch.setattr(estate_router, "execute_local", lambda *a, **k: called.append(1))

    result = estate_router.run_task({"task_class": "audit"})
    assert result["executed"] is False
    assert called == []


def test_run_task_does_not_execute_needs_escalation_route(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    called = []
    monkeypatch.setattr(estate_router, "execute_local", lambda *a, **k: called.append(1))

    result = estate_router.run_task({
        "task_class": "research", "objective": "prove P=NP",
        "requirements": {"capabilities": ["reasoning-strong"]},
    })
    assert result["ok"] is False
    assert result["executed"] is False
    assert called == []


def test_run_task_does_not_escalate_to_paid_without_opt_in(fixture_config, monkeypatch):
    """P12.3: a needs_escalation route stays unexecuted unless the caller
    explicitly opts in via routing.allow_paid_escalation — evidence
    triggered escalation, not automatic paid fallback for every task."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    called = []
    monkeypatch.setattr(estate_router, "execute_codex", lambda *a, **k: called.append(1))

    result = estate_router.run_task({
        "task_class": "research", "objective": "prove P=NP",
        "requirements": {"capabilities": ["reasoning-strong"]},
    })
    assert result["executed"] is False
    assert called == []


def test_run_task_escalates_to_codex_when_opted_in(fixture_config, monkeypatch):
    """P12.3: an unbound local alias (e.g. code-strong) with explicit
    routing.allow_paid_escalation executes against the provider-neutral
    paid worker and updates the same RoutingDecision row (executor=codex,
    escalated=True) rather than writing a second telemetry row."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")

    def fake_dispatch(host_id, executor, task, **k):
        assert executor == "codex"
        return {"ok": True, "provider": "codex", "output": "done", "latency_ms": 99, "placement": _fake_placement(host_id)}
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    recorded = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: recorded.update(k))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "fix the bug",
        "requirements": {"capabilities": ["code-strong"]},
        "routing": {"allow_paid_escalation": True},
    })
    assert result["executed"] is True
    assert result["ok"] is True
    assert result["route"]["executor"] == "codex"
    assert result["execution"]["output"] == "done"
    assert recorded["executor"] == "codex"
    assert recorded["escalated"] is True
    assert recorded["executed_host_id"] == "test-lab"


def test_resolve_paid_provider_uses_alias_specific_config(fixture_config, monkeypatch):
    """Workstream C: "cheap/strong paid capability aliases via config,
    not hardcoded names" — an alias with its own paid_provider entry
    must use it, not silently fall back to the default."""
    (fixture_config / "models.yaml").write_text(__import__("yaml").safe_dump({
        "paid_providers": [
            {"name": "codex", "concrete_model_label": "codex-cli"},
            {"name": "other-provider", "concrete_model_label": "other-cli"},
        ],
        "default_paid_provider": "codex",
        "capabilities": [
            {"alias": "code-strong", "binding": None, "paid_provider": "other-provider"},
        ],
    }))

    choice = estate_router._resolve_paid_provider("code-strong")
    assert choice == {"provider": "other-provider", "concrete_model_label": "other-cli"}


def test_resolve_paid_provider_falls_back_to_default(fixture_config):
    """An alias with no paid_provider of its own (or not registered at
    all) uses default_paid_provider — this is what makes an unbound alias
    like reasoning-strong (no paid_provider entry in the fixture) still
    escalate to codex today, from config rather than a hardcoded literal."""
    choice = estate_router._resolve_paid_provider("reasoning-strong")
    assert choice == {"provider": "codex", "concrete_model_label": "codex-cli"}


def test_resolve_paid_provider_no_config_fails_truthfully(fixture_config):
    (fixture_config / "models.yaml").write_text(__import__("yaml").safe_dump({
        "capabilities": [{"alias": "code-strong", "binding": None}],
    }))
    choice = estate_router._resolve_paid_provider("code-strong")
    assert choice["provider"] is None
    assert "reason" in choice


def test_run_task_uses_configured_provider_name_not_hardcoded_codex(fixture_config, monkeypatch):
    """The exact regression this change fixes: executor/concrete_model
    must come from config/models.yaml's paid_providers registry, not the
    literal strings "codex"/"codex-cli" baked into run_task()."""
    (fixture_config / "models.yaml").write_text(__import__("yaml").safe_dump({
        "paid_providers": [{"name": "codex", "concrete_model_label": "codex-cli-renamed"}],
        "default_paid_provider": "codex",
        "capabilities": [{"alias": "code-strong", "binding": None, "paid_provider": "codex"}],
    }))
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")

    def fake_dispatch(host_id, executor, task, **k):
        return {"ok": True, "provider": "codex", "output": "done", "latency_ms": 99, "placement": _fake_placement(host_id)}
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **k: None)

    result = estate_router.run_task({
        "task_class": "coding", "objective": "fix the bug",
        "requirements": {"capabilities": ["code-strong"]},
        "routing": {"allow_paid_escalation": True},
    })
    assert result["route"]["concrete_model"] == "codex-cli-renamed"


def test_run_task_unresolvable_paid_provider_fails_truthfully_not_silently(fixture_config, monkeypatch):
    (fixture_config / "models.yaml").write_text(__import__("yaml").safe_dump({
        "capabilities": [{"alias": "code-strong", "binding": None}],
    }))
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    called = []
    monkeypatch.setattr(estate_router, "execute_codex", lambda *a, **k: called.append(1))

    result = estate_router.run_task({
        "task_class": "coding", "objective": "fix the bug",
        "requirements": {"capabilities": ["code-strong"]},
        "routing": {"allow_paid_escalation": True},
    })
    assert result["executed"] is False
    assert "execution_error" in result
    assert called == [], "must never fall back to codex when no provider is configured"


def test_run_task_local_route_without_objective_does_not_execute(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    called = []
    monkeypatch.setattr(estate_router, "execute_local", lambda *a, **k: called.append(1))

    result = estate_router.run_task({
        "task_class": "coding", "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["executed"] is False
    assert "execution_error" in result
    assert called == []


def test_execute_local_bounds_and_reports_upstream_failure(fixture_config, monkeypatch):
    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (131072, True))

    def _raise(*a, **k):
        raise ConnectionError("connection refused")
    monkeypatch.setattr(estate_router, "llm_call", _raise, raising=False)
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", _raise)

    result = estate_router.execute_local("qwen3:8b", "hello", timeout=1.0)
    assert result["ok"] is False
    assert "connection refused" in result["error"]


def test_execute_local_retries_transient_transport_failure(fixture_config, monkeypatch):
    """A retryable failure (connection refused) gets one bounded retry and
    succeeds if the second attempt works — must not require the caller to
    retry manually for a transient blip."""
    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (131072, True))

    calls = {"n": 0}

    def flaky(url, model, messages, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("connection refused")
        return "recovered"
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", flaky)

    result = estate_router.execute_local("qwen3:8b", "hello", timeout=1.0)
    assert result["ok"] is True
    assert result["output"] == "recovered"
    assert result["retries"] == 1
    assert calls["n"] == 2


def test_execute_local_does_not_retry_deterministic_rejection(fixture_config, monkeypatch):
    """An HTTPException (e.g. bad request/model-not-found) is a deterministic
    upstream rejection — retrying it would just double latency for the same
    answer, so it must fail on the first attempt."""
    from fastapi import HTTPException
    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (131072, True))

    calls = {"n": 0}

    def always_bad_request(url, model, messages, **kwargs):
        calls["n"] += 1
        raise HTTPException(status_code=400, detail="bad request")
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", always_bad_request)

    result = estate_router.execute_local("qwen3:8b", "hello", timeout=1.0)
    assert result["ok"] is False
    assert calls["n"] == 1, "deterministic upstream rejections must not be retried"


def test_execute_local_gives_up_after_max_retries_on_persistent_transport_failure(fixture_config, monkeypatch):
    """A connection failure that never recovers must still terminate (bounded
    retry, not infinite) and report the retry count actually spent."""
    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (131072, True))

    calls = {"n": 0}

    def always_refused(url, model, messages, **kwargs):
        calls["n"] += 1
        raise ConnectionError("connection refused")
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", always_refused)

    result = estate_router.execute_local("qwen3:8b", "hello", timeout=1.0, max_retries=2)
    assert result["ok"] is False
    assert result["retries"] == 2
    assert calls["n"] == 3


def test_execute_local_uses_bounded_context_not_full_window(fixture_config, monkeypatch):
    """A1 repair: production execute_local must not blindly request a
    model's full advertised window regardless of prompt size — this is the
    exact production bug LM1 found and fixed only in the benchmark harness,
    leaving `execute_local` (the real production call path) unfixed."""
    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (262144, True))

    captured = {}

    def fake_llm_call(url, model, messages, **kwargs):
        captured.update(kwargs)
        return "pong"
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", fake_llm_call)

    result = estate_router.execute_local("qwen3.5:9b", "hello", timeout=5.0)
    assert result["ok"] is True
    assert captured["num_ctx"] < 262144, "must not request the full advertised window for a short prompt"
    assert captured["num_ctx"] >= 4096


def test_run_task_end_to_end_uses_bounded_context(fixture_config, monkeypatch):
    """Same repair, exercised through the full run_task -> execute_local ->
    llm_call production path, not just execute_local in isolation.
    `_dispatch_read_only` is patched to call `execute_local` directly
    in-process (the real worker/transport seam is exercised separately
    by test_estate_worker_client.py's LocalTransport integration test) —
    this test's job is only to prove the bounded-context selection
    still runs on that path."""
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "fake-decision-id")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda *a, **k: None)

    import src.model_context as model_context
    monkeypatch.setattr(model_context, "_query_context_length", lambda url, model: (262144, True))

    captured = {}

    def fake_llm_call(url, model, messages, **kwargs):
        captured.update(kwargs)
        return "pong"
    import src.llm_core as llm_core
    monkeypatch.setattr(llm_core, "llm_call", fake_llm_call)

    def fake_dispatch(host_id, executor, task, *, concrete_model=None, timeout=None):
        result = estate_router.execute_local(concrete_model, task["objective"], timeout=timeout or 60.0)
        result["placement"] = _fake_placement(host_id)
        return result
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)

    result = estate_router.run_task({
        "task_class": "coding", "objective": "say pong",
        "requirements": {"capabilities": ["local-fast"]},
    })
    assert result["executed"] is True
    assert result["execution"]["output"] == "pong"
    assert captured["num_ctx"] < 262144


def test_model_config_change_and_rollback_both_take_effect_live(fixture_config):
    """Workstream J audit item: 'rollback of model/config/executor
    changes'. config/models.yaml is read fresh on every _load_yaml() call
    (no lru_cache/module-level caching anywhere in this file) — a
    binding edit takes effect on the very next resolve_alias() call, and
    critically, so does reverting it back. This is what actually makes a
    rollback safe: there is no cached/stale state anywhere in this
    process that a config revert could fail to reach."""
    models_path = fixture_config / "models.yaml"
    original = yaml.safe_load(models_path.read_text())

    assert estate_router.resolve_alias("local-fast")["concrete_model"] == "test-model-fast"

    # Simulate a model/config change (e.g. a binding swap during an
    # incident) landing live.
    changed = yaml.safe_load(models_path.read_text())
    for cap in changed["capabilities"]:
        if cap["alias"] == "local-fast":
            cap["binding"] = "test-model-changed"
    models_path.write_text(yaml.safe_dump(changed))
    assert estate_router.resolve_alias("local-fast")["concrete_model"] == "test-model-changed"

    # Roll it back — must take effect immediately too, not just the
    # forward change.
    models_path.write_text(yaml.safe_dump(original))
    assert estate_router.resolve_alias("local-fast")["concrete_model"] == "test-model-fast"


class TestResolveCodexBinary:
    """docs/aoteru-final-convergence-activation.agent-task.md item 4:
    'prefer fixing/updating tooling over disabling the sandbox'. The
    system codex-cli on this host was running against an incompatible
    bubblewrap version; a user-local install (no root needed) fixed it.
    _resolve_codex_binary must prefer that local install when present,
    without ever changing the --sandbox invocation itself."""

    def test_prefers_user_local_install_when_present(self, monkeypatch, tmp_path):
        fake_home = tmp_path
        local_bin = fake_home / ".local" / "codex-cli" / "node_modules" / ".bin" / "codex"
        local_bin.parent.mkdir(parents=True)
        local_bin.write_text("#!/bin/sh\n")
        monkeypatch.setattr(estate_router.Path, "home", lambda: fake_home)

        binary, source = estate_router._resolve_codex_binary()
        assert binary == str(local_bin)
        assert "user-local" in source

    def test_falls_back_to_system_path_when_no_local_install(self, monkeypatch, tmp_path):
        monkeypatch.setattr(estate_router.Path, "home", lambda: tmp_path)  # empty — no ~/.local/codex-cli
        import shutil as _shutil
        monkeypatch.setattr(_shutil, "which", lambda name: "/usr/bin/codex")

        binary, source = estate_router._resolve_codex_binary()
        assert binary == "/usr/bin/codex"
        assert source == "system PATH"

    def test_returns_none_when_neither_exists(self, monkeypatch, tmp_path):
        monkeypatch.setattr(estate_router.Path, "home", lambda: tmp_path)
        import shutil as _shutil
        monkeypatch.setattr(_shutil, "which", lambda name: None)

        binary, source = estate_router._resolve_codex_binary()
        assert binary is None
        assert "not found" in source


def test_execute_codex_with_sandbox_kills_entire_process_group_on_timeout(runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "timeout")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    started = time.monotonic()
    result = estate_router._execute_codex_with_sandbox(
        "timeout probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path),
    )
    elapsed = time.monotonic() - started

    launch = result.pop("_advisory_launch")
    assert UUID(launch["id"])
    assert datetime.fromisoformat(launch["started_at"]).utcoffset().total_seconds() == 0
    assert result == {
        "ok": False,
        "provider": "codex",
        "error": "codex exec timed out after 1.0s",
        "latency_ms": result["latency_ms"],
    }
    # Must return promptly after the 1s worker timeout, not block for
    # anywhere near the fixture child's full 30s natural lifetime - a slow
    # return here would mean cleanup is relying on the child dying on its
    # own rather than actually killing it (see the leader-exits test below
    # for exactly this masking failure mode against the prior
    # implementation).
    assert elapsed < 10.0, f"took {elapsed:.1f}s to return - cleanup should be prompt, not waiting on natural exit"
    wrapper_pid = int((pid_dir / "wrapper.pid").read_text().strip())
    child_pid = int((pid_dir / "child.pid").read_text().strip())
    assert _wait_for_pid_exit(wrapper_pid), f"wrapper pid {wrapper_pid} still exists after timeout cleanup"
    assert _wait_for_pid_exit(child_pid), f"child pid {child_pid} still exists after timeout cleanup"


def test_a_codex_deadline_after_a_model_response_is_recorded_as_an_attempt_and_health_is_unchanged(
        runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "timeout_after_response")
    monkeypatch.setenv("AOTERU_TEST_MODEL", "gpt-6.1-sol")          # the model the autouse fixture resolves
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))

    result.pop("_advisory_launch")
    assert result["ok"] is False and result["error"] == "codex exec timed out after 1.0s"
    assert result["model_response_verified"] is True
    assert "model: gpt-6.1-sol" in result["stderr_tail"] and len(result["stderr_tail"]) <= 1000
    assert estate_router.provider_allows_dispatch("codex")["allowed"] is True
    from core.database import RoutingDecision, get_db_session
    with get_db_session() as db:
        rows = db.query(RoutingDecision).filter_by(executor="codex").all()
        assert [r.task_class for r in rows] == ["provider_attempt"]
        assert rows[0].status == "failed"
    assert _wait_for_pid_exit(int((pid_dir / "child.pid").read_text().strip()))


def _cooldown_started():
    health = estate_router.provider_allows_dispatch("codex")
    return health["allowed"] is False and health["state"] == "unreachable"


def test_a_cli_that_already_exited_nonzero_with_a_pipe_held_is_not_an_attempt(runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "exit_with_pipe_held")
    monkeypatch.setenv("AOTERU_TEST_MODEL", "gpt-6.1-sol")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))
    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))
    assert "model_response_verified" not in result and "timed out" in result["error"]
    assert _cooldown_started()


def test_incomplete_cleanup_never_converts_a_deadline_into_an_attempt(runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "timeout_after_response")
    monkeypatch.setenv("AOTERU_TEST_MODEL", "gpt-6.1-sol")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))
    real = estate_router._kill_process_tree

    def survivor(*args, **kwargs):
        real(*args, **kwargs)
        return {"ok": False, "still_alive_pids": [999999]}

    monkeypatch.setattr(estate_router, "_kill_process_tree", survivor)
    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))
    assert result["cleanup_incomplete"] is True and "model_response_verified" not in result
    assert _cooldown_started()


@pytest.mark.parametrize("status,attempt", [(1, False), (0, False), (-11, False), (-9, True)])
def test_only_our_own_kill_may_end_a_verified_attempt(runtime_db, tmp_path, monkeypatch, status, attempt):
    import subprocess
    transcript = ("OpenAI Codex v0.0.0\n--------\nmodel: gpt-6.1-sol\nsession id: 01a1face\n--------\nuser\nprobe\n"
                  "codex\nworking\n")

    class FakePopen:
        calls = 0
        pid = 424242
        returncode = None

        def __init__(self, *args, **kwargs):
            pass

        def communicate(self, timeout=None):
            type(self).calls += 1
            if type(self).calls == 1:
                raise subprocess.TimeoutExpired("codex", timeout)
            self.returncode = status           # the status collected after cleanup
            return "", transcript

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(estate_router, "_kill_process_tree", lambda *a, **k: {"ok": True, "still_alive_pids": []})
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "/bin/true"))
    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))
    assert result.get("model_response_verified", False) is attempt
    assert estate_router.provider_allows_dispatch("codex")["allowed"] is attempt


def test_a_cli_error_only_in_the_drain_snapshot_defeats_verification(runtime_db, tmp_path, monkeypatch):
    import subprocess
    banner = (b"OpenAI Codex v0.0.0\n--------\nmodel: gpt-6.1-sol\nsession id: 01a1face\n--------\nuser\nprobe\n"
              b"codex\nworking\n")

    class FakePopen:
        calls = 0
        pid = 424242
        returncode = None

        def __init__(self, *args, **kwargs):
            pass

        def poll(self):
            return None

        def communicate(self, timeout=None):
            type(self).calls += 1
            extra = b"" if type(self).calls == 1 else b"ERROR: connection reset by peer\n"
            raise subprocess.TimeoutExpired("codex", timeout, output=b"", stderr=banner + extra)

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(estate_router, "_kill_process_tree", lambda *a, **k: {"ok": True, "still_alive_pids": []})
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "/bin/true"))
    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))
    assert "model_response_verified" not in result and "connection reset" in result["stderr_tail"]
    assert _cooldown_started()


def test_a_codex_deadline_with_only_a_banner_still_starts_the_unreachable_cooldown(
        runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "timeout_banner_only")
    monkeypatch.setenv("AOTERU_TEST_MODEL", "gpt-6.1-sol")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    result = estate_router._execute_codex_with_sandbox(
        "probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path))

    assert "model_response_verified" not in result
    health = estate_router.provider_allows_dispatch("codex")
    assert health["allowed"] is False and health["state"] == "unreachable"
    assert _wait_for_pid_exit(int((pid_dir / "child.pid").read_text().strip()))


def test_execute_codex_with_sandbox_kills_process_that_escaped_pgid(runtime_db, tmp_path, monkeypatch):
    """The actual incident-observed topology (2026-09-01): a codex-
    launched MCP server descendant called setpgid(0, 0), landing in its
    own process group while staying in the leader's session. Proves the
    tree-walk cleanup (which reads real /proc parent-child links, not
    process-group membership) reaches it -- os.killpg(leader_pgid,
    SIGKILL) alone, the prior implementation, provably cannot: it only
    signals processes still in that one pgid, and this descendant left
    it deliberately."""
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "escaped_pgid")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    started = time.monotonic()
    result = estate_router._execute_codex_with_sandbox(
        "escaped-pgid probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path),
    )
    elapsed = time.monotonic() - started

    assert result["ok"] is False
    assert result.get("cleanup_incomplete") is not True, (
        f"cleanup reported incomplete for the escaped descendant: {result}"
    )
    assert elapsed < 10.0, f"took {elapsed:.1f}s to return - cleanup should be prompt"

    wrapper_pid = int((pid_dir / "wrapper.pid").read_text().strip())
    child_pid = int((pid_dir / "child.pid").read_text().strip())
    escaped_pid = int((pid_dir / "escaped_child.pid").read_text().strip())
    assert child_pid == escaped_pid, "fixture wiring sanity check"

    assert _wait_for_pid_exit(wrapper_pid), f"wrapper pid {wrapper_pid} still exists after cleanup"
    assert _wait_for_pid_exit(escaped_pid), (
        f"escaped-pgid descendant {escaped_pid} still exists after cleanup -- "
        "process-group-only kill would have left this one running"
    )


def test_kill_process_tree_reports_incomplete_when_a_pid_cannot_be_reaped(monkeypatch):
    """Fail-closed contract: if a descendant genuinely cannot be
    confirmed terminated within the reap window, _kill_process_tree
    must say so rather than silently reporting a clean kill.

    Entirely synthetic -- fake pids that were never real processes,
    os.kill/os.killpg fully mocked (never call the real syscall), and
    _process_tree_pids mocked so the tree is exactly these fake pids.
    Must never touch the real pid/pgid of the test process itself."""
    import os as _os

    fake_root_pid = 1234567  # never a real pid on this host
    fake_pgid = 7654321
    immortal_pid = 999999999  # simulates a descendant that never disappears
    kill_calls = []
    killpg_calls = []

    def _fake_kill(pid, sig):
        kill_calls.append((pid, sig))
        # No real process backs any of these pids -- nothing to do.

    def _fake_killpg(pgid, sig):
        killpg_calls.append((pgid, sig))

    fake_root_starttime = 100
    immortal_starttime = 42

    def _fake_stat_fields(pid):
        # Both pids "exist" with a starttime matching their tree
        # snapshot (so the pid-reuse-safety check lets the kill attempt
        # through for both) -- fake_root_pid reports as a zombie ('Z',
        # already dead, just unreaped) so it correctly drops out of the
        # post-kill still-alive re-scan, while immortal_pid reports as
        # genuinely running ('S') forever, exercising the fail-closed
        # path this test is actually about.
        if pid == fake_root_pid:
            return ("Z", 1, fake_root_starttime)
        if pid == immortal_pid:
            return ("S", 1, immortal_starttime)
        return None

    monkeypatch.setattr(_os, "kill", _fake_kill)
    monkeypatch.setattr(_os, "killpg", _fake_killpg)
    monkeypatch.setattr(estate_router, "_proc_stat_fields", _fake_stat_fields)
    monkeypatch.setattr(
        estate_router, "_process_tree_pids",
        lambda root: {root: fake_root_starttime, immortal_pid: immortal_starttime},
    )

    outcome = estate_router._kill_process_tree(fake_root_pid, fake_pgid, reap_timeout=0.5)

    assert outcome["ok"] is False
    assert immortal_pid in outcome["still_alive_pids"]
    assert killpg_calls == [(fake_pgid, __import__("signal").SIGKILL)]
    assert (fake_root_pid, __import__("signal").SIGKILL) in kill_calls
    assert (immortal_pid, __import__("signal").SIGKILL) in kill_calls


def test_execute_codex_with_sandbox_kills_descendant_when_leader_exits_first(runtime_db, tmp_path, monkeypatch):
    """Adversarial case controller review flagged: the wrapper/group leader
    can exit before the timeout fires (e.g. it forked a detached child and
    returned), leaving os.getpgid(proc.pid) unable to resolve a live
    process by the time cleanup runs - but a descendant, which inherited
    the same process group independent of the leader continuing to exist,
    is still alive and still holds the inherited stdout/stderr pipe open,
    so parent-side communicate() still times out.

    A plain background job in this fixture stays a reachable zombie under
    this test process until reaped, so os.getpgid(proc.pid) would still
    happen to succeed even under the old (buggy) code in that narrow case -
    that is exactly why this test forces the failure os.getpgid() would hit
    in the wider real case (the leader pid no longer resolving at all, for
    any reason - reaped by something else, a stale/reused pid, etc.)
    directly, rather than relying on incidental zombie-reaping timing. The
    retained process_group_id (captured immediately after Popen, never
    rediscovered afterward) must still be enough to kill the descendant
    even when os.getpgid(proc.pid) would raise."""
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "leader_exits_child_survives")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    import os as _os

    def _getpgid_fails_like_a_reaped_leader(pid):
        raise ProcessLookupError(f"simulated: pid {pid} no longer resolves by cleanup time")

    monkeypatch.setattr(_os, "getpgid", _getpgid_fails_like_a_reaped_leader)

    started = time.monotonic()
    result = estate_router._execute_codex_with_sandbox(
        "leader-exits probe", sandbox="read-only", provider="codex", timeout=1.0, cwd=str(tmp_path),
    )
    elapsed = time.monotonic() - started

    launch = result.pop("_advisory_launch")
    assert UUID(launch["id"])
    assert datetime.fromisoformat(launch["started_at"]).utcoffset().total_seconds() == 0
    assert result == {
        "ok": False,
        "provider": "codex",
        "error": "codex exec timed out after 1.0s",
        "latency_ms": result["latency_ms"],
    }
    # The critical proof, not just a nice-to-have: against the prior
    # implementation (os.killpg(os.getpgid(proc.pid), ...) plus an
    # unbounded final proc.communicate()), killpg never runs here (getpgid
    # raises), so the descendant is never actually killed - it only dies
    # ~30s later on its own, once its sleep completes, while the unbounded
    # communicate() blocks the whole call waiting for that. By the time
    # _wait_for_pid_exit runs afterward the descendant would already be
    # gone *on its own*, incorrectly satisfying a PID-existence-only
    # assertion and masking the fact that cleanup never actually killed
    # anything. This wall-clock bound is what actually distinguishes
    # "killed promptly" from "happened to die naturally while we waited".
    assert elapsed < 10.0, (
        f"took {elapsed:.1f}s to return - if this is anywhere near the fixture "
        "child's full 30s sleep, cleanup let it die naturally instead of killing it"
    )
    child_pid = int((pid_dir / "child.pid").read_text().strip())
    assert _wait_for_pid_exit(child_pid), (
        f"descendant pid {child_pid} still exists after timeout cleanup - "
        "cleanup must not depend on os.getpgid(proc.pid) resolving"
    )


def test_execute_codex_with_sandbox_success_shape_unchanged(runtime_db, tmp_path, monkeypatch):
    pid_dir = tmp_path / "pids"
    pid_dir.mkdir()
    monkeypatch.setenv("AOTERU_TEST_PID_DIR", str(pid_dir))
    monkeypatch.setenv("AOTERU_TEST_MODE", "success")
    monkeypatch.setenv("AOTERU_TEST_OUTPUT_TEXT", "fixture success output")
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, str(_CODEX_PROCESS_GROUP_FIXTURE)))

    result = estate_router._execute_codex_with_sandbox(
        "success probe", sandbox="read-only", provider="codex", timeout=5.0, cwd=str(tmp_path),
    )

    assert result["ok"] is True
    assert result["provider"] == "codex"
    assert result["output"] == "fixture success output"
    assert result["codex_binary"] == str(_CODEX_PROCESS_GROUP_FIXTURE)
    assert isinstance(result["latency_ms"], int)


class TestResolveRepoPath:
    """docs/aoteru-final-convergence-activation.agent-task.md item 4:
    grounding a paid-escalation task in its actual repo. Regression
    coverage for the exact live-confirmed bug: run_task()'s codex
    escalation previously never passed cwd, so a real repo_reconnaissance
    task reported 'No src/ directory found' — it was pointed at an empty
    scratch dir regardless of task['repo']."""

    def _fixture_repos(self, config_dir, real_repo_path):
        (config_dir / "repositories.yaml").write_text(yaml.safe_dump({
            "repos": [
                {"id": "test-repo", "path": "${TEST_ROOT}/test-repo"},
                {"id": "literal-path-repo", "path": str(real_repo_path)},
            ],
        }))

    def test_resolves_via_host_local_root_var(self, fixture_config, monkeypatch, tmp_path):
        real_path = tmp_path / "resolved" / "test-repo"
        real_path.mkdir(parents=True)
        self._fixture_repos(fixture_config, real_path)

        home = tmp_path / "fakehome"
        (home / ".aoteru").mkdir(parents=True)
        (home / ".aoteru" / "config.local.json").write_text(
            __import__("json").dumps({"TEST_ROOT": str(tmp_path / "resolved")})
        )
        monkeypatch.setattr(estate_router.Path, "home", lambda: home)

        assert estate_router.resolve_repo_path("test-repo") == str(real_path)

    def test_unknown_repo_id_returns_none(self, fixture_config, monkeypatch, tmp_path):
        self._fixture_repos(fixture_config, tmp_path)
        monkeypatch.setattr(estate_router.Path, "home", lambda: tmp_path / "fakehome")
        assert estate_router.resolve_repo_path("does-not-exist") is None

    def test_unset_root_var_returns_none_not_a_guess(self, fixture_config, monkeypatch, tmp_path):
        self._fixture_repos(fixture_config, tmp_path)
        home = tmp_path / "fakehome-no-config"
        monkeypatch.setattr(estate_router.Path, "home", lambda: home)  # no config.local.json at all
        assert estate_router.resolve_repo_path("test-repo") is None

    def test_root_set_but_path_missing_returns_none(self, fixture_config, monkeypatch, tmp_path):
        self._fixture_repos(fixture_config, tmp_path)
        home = tmp_path / "fakehome2"
        (home / ".aoteru").mkdir(parents=True)
        (home / ".aoteru" / "config.local.json").write_text(
            __import__("json").dumps({"TEST_ROOT": str(tmp_path / "nonexistent-root")})
        )
        monkeypatch.setattr(estate_router.Path, "home", lambda: home)
        assert estate_router.resolve_repo_path("test-repo") is None


def test_dispatch_read_only_grounds_codex_in_the_named_repo(fixture_config, monkeypatch):
    """The exact live-confirmed regression: without repo grounding, codex
    escalation always ran against an empty scratch dir regardless of
    task['repo']. Grounding now happens on the worker — it resolves
    `repo_id` to a real path on its own host (Stage 3, D3) — so this
    proves only that `_dispatch_read_only` forwards `task['repo']` as
    `repo_id` in the worker payload; the path resolution itself is
    `resolve_repo_path`'s own tests above."""
    captured = {}

    def fake_call_worker(host_id, verb, payload, *, deadline_s):
        captured.update(payload)
        return {"result": {"ok": True, "output": "done"}, "attestation": {"host_id": host_id}}

    import src.estate_worker_client as estate_worker_client
    monkeypatch.setattr(estate_worker_client, "call_worker", fake_call_worker)

    estate_router._dispatch_read_only("test-lab", "codex", {"objective": "fix the bug", "repo": "test-repo"})
    assert captured["repo_id"] == "test-repo"


@pytest.mark.skipif(sys.platform != "linux", reason="requires the Linux launch gate")
@pytest.mark.parametrize("exit_code", [0, 7])
def test_owned_codex_dispatch_preserves_worker_protocol_and_synchronous_result(
    fixture_config, runtime_db, monkeypatch, tmp_path, exit_code,
):
    from core.database import EstateExecution, get_db_session
    from src import estate_write_lane

    marker = tmp_path / "provider-launches"
    launcher = tmp_path / "test-codex"
    launcher.write_text(f"#!{sys.executable}\n" + """
import json, os, sqlite3, sys
from pathlib import Path
with sqlite3.connect(os.environ['TEST_ADVISORY_DB']) as db:
    raw, handle = db.execute('select advisory_ownership_json, worker_handle_json from estate_executions').fetchone()
ownership = json.loads(raw)
assert handle is None and ownership['state'] == 'recorded'
assert ownership['pid'] == os.getpid() == os.getpgid(0)
assert '--sandbox' in sys.argv and sys.argv[sys.argv.index('--sandbox') + 1] == 'read-only'
assert sys.stdin.read() == ''
with open(os.environ['TEST_ADVISORY_MARKER'], 'a') as marker:
    marker.write('launched\\n')
Path(sys.argv[sys.argv.index('-o') + 1]).write_text('test answer')
sys.exit(int(os.environ['TEST_ADVISORY_EXIT']))
""")
    launcher.chmod(0o700)
    with get_db_session() as db:
        database = db.get_bind().url.database
        db.add(EstateExecution(id="advisory", objective="synthetic", executor="lazyusage-advisory", provider="codex",
                               host_id="test-lab", repo_id="test-repo", lifecycle_state="running",
                               advisory_ownership_json=estate_router.ADVISORY_OWNERSHIP_PENDING))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    monkeypatch.setenv("TEST_ADVISORY_DB", database)
    monkeypatch.setenv("TEST_ADVISORY_MARKER", str(marker))
    monkeypatch.setenv("TEST_ADVISORY_EXIT", str(exit_code))
    real_popen = subprocess.Popen

    def worker_with_test_provider(argv, **kwargs):
        assert "_run_owned_advisory_worker" in argv[2]
        setup = f"""
from pathlib import Path
from src import estate_router as router, estate_worker as worker
router.current_host_id = lambda: 'test-lab'
router.provider_allows_dispatch = lambda provider, launch_timeout: {{'allowed': launch_timeout == 180.0, 'outcome_id': 'synthetic'}}
router._codex_available = lambda: (True, {str(launcher)!r})
router.resolve_latest_codex_model = lambda binary: 'test-model'
router._record_provider_outcome = lambda *args: None
worker._SPOOL_ROOT = Path({str(tmp_path / 'spool')!r})
"""
        return real_popen([*argv[:2], setup + argv[2], *argv[3:]], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", worker_with_test_provider)
    dispatch = estate_router.AdvisoryDispatch("advisory")
    task = {"objective": "synthetic", "_advisory_dispatch": dispatch}
    result = estate_router._dispatch_read_only("test-lab", "codex", task)
    assert result["placement"] == {"routed_host": "test-lab", "executed_host": "test-lab", "attested": True,
                                   "observed_host": None, "transport": "local"}
    assert result["ok"] == (exit_code == 0) and result["exit_code"] == exit_code
    if exit_code == 0:
        assert result["output"] == "test answer"
    retry = estate_router._dispatch_read_only("test-lab", "codex", {
        **task, "_advisory_dispatch": estate_router.AdvisoryDispatch("advisory"),
    })
    assert retry["error_code"] == "authority_denied"
    assert marker.read_text().splitlines() == ["launched"]
    with get_db_session() as db:
        estate_write_lane.settle_advisory_dispatch(db, "advisory", dispatch, result_json=json.dumps(result),
                                                  succeeded=result["ok"])
        row = db.get(EstateExecution, "advisory")
        assert row.lifecycle_state == ("succeeded" if exit_code == 0 else "failed")
        assert json.loads(row.result_json) == result


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux advisory process ownership")
@pytest.mark.parametrize("escape_group", [False, True])
def test_owned_worker_timeout_releases_until_provider_session_exits(
    fixture_config, runtime_db, monkeypatch, tmp_path, escape_group,
):
    from core.database import EstateExecution, get_db_session
    from src import estate_write_lane as lane
    from src.estate_worker_client import WorkerTransportError

    with get_db_session() as db:
        db.add(EstateExecution(id="hung-worker", objective="synthetic", executor="lazyusage-advisory",
                               provider="codex", host_id="test-lab", repo_id="test-repo", lifecycle_state="running",
                               advisory_ownership_json=estate_router.ADVISORY_OWNERSHIP_PENDING))
    dispatch = estate_router.AdvisoryDispatch("hung-worker")
    child_ready, child_exit = tmp_path / "child-ready", tmp_path / "child-exit"
    backend_code = """
import os, sys, time
from pathlib import Path
if sys.argv[1] == 'True':
    if os.fork() == 0:
        os.setpgid(0, 0)
        marker = Path(sys.argv[2]).with_suffix('.tmp')
        marker.write_text(str(os.getpid()))
        marker.replace(sys.argv[2])
        while not Path(sys.argv[3]).exists():
            time.sleep(0.01)
        os._exit(0)
sys.stdin.read()
"""
    own_worker = []
    group_probe = os.killpg

    def refuse_numeric_signal(pid, sig):
        pytest.fail(f"unexpected numeric PID signal {sig} to {pid}")

    def probe_only(pgid, sig):
        assert sig == 0
        return group_probe(pgid, sig)

    def spawn_hanging_worker(argv, *, claim, **kwargs):
        assert claim is None and argv[-2] == dispatch.execution_id
        starting = argv[-1]
        ownership = json.loads(starting)
        launching = estate_router._advance_advisory_ownership(dispatch.execution_id, starting,
                                                             {**ownership, "state": "launching"})
        estate_router._advance_advisory_ownership(dispatch.execution_id, launching, {
            **ownership, "state": "recorded", "pid": backend.pid, "pgid": backend.pid,
            "start_ticks": identity["start_ticks"], "proc_inode": identity["proc_inode"],
        })
        # Preserve the real worker's deadline bootstrap, then hang instead
        # of entering the worker main function.
        bootstrap, _, _ = argv[2].partition("from src.estate_router import")
        proc = subprocess.Popen([*argv[:2], bootstrap + "time.sleep(30)", *argv[3:]], **kwargs)
        own_worker.append(proc)
        return proc

    monkeypatch.setattr(estate_router, "_ADVISORY_TRANSPORT_MARGIN_SECONDS", 0.1)
    monkeypatch.setattr(lane, "ADVISORY_SETTLE_GRACE_SECONDS", 0)
    monkeypatch.setattr(lane, "_signal_verified_advisory_group", lambda record: False)
    with subprocess.Popen([sys.executable, "-c", backend_code, str(escape_group), str(child_ready), str(child_exit)],
                          stdin=subprocess.PIPE, start_new_session=True) as backend:
        try:
            identity = estate_router._advisory_process(backend.pid)
            if escape_group:
                timeout = time.monotonic() + 5
                while not child_ready.exists() and time.monotonic() < timeout:
                    time.sleep(0.01)
                child_pid = int(child_ready.read_text())
                assert os.getsid(child_pid) == backend.pid and os.getpgid(child_pid) == child_pid
                backend.stdin.close()
                assert backend.wait(timeout=5) == 0
                with pytest.raises(ProcessLookupError):
                    group_probe(backend.pid, 0)
            monkeypatch.setattr(estate_router, "_spawn_advisory_backend", spawn_hanging_worker)
            with monkeypatch.context() as patch:
                patch.setattr(os, "kill", refuse_numeric_signal)
                patch.setattr(os, "killpg", probe_only)
                with pytest.raises(WorkerTransportError, match="TimeoutExpired"):
                    estate_router._call_owned_advisory("test-lab", {"kind": "codex-readonly"},
                                                      dispatch, deadline_s=0.5)
                assert own_worker[0].wait(timeout=5) == -signal.SIGALRM
                assert dispatch.started and not dispatch.acknowledged
                with get_db_session() as db:
                    lane.settle_advisory_dispatch(db, dispatch.execution_id, dispatch, result_json=None, succeeded=False)
                    row = db.get(EstateExecution, dispatch.execution_id)
                    assert row.lifecycle_state == "running" and row.result_json is None
                    assert row.execution_deadline_at is not None
                    assert json.loads(row.advisory_ownership_json)["released"] is True
                    assert lane._reconcile_legacy(db, EstateExecution) == 0
        finally:
            child_exit.touch()
            backend.stdin.close()
        assert backend.wait(timeout=5) == 0
    with monkeypatch.context() as patch, get_db_session() as db:
        patch.setattr(os, "kill", refuse_numeric_signal)
        patch.setattr(os, "killpg", probe_only)
        timeout = time.monotonic() + 5
        while lane._reconcile_legacy(db, EstateExecution) == 0 and time.monotonic() < timeout:
            time.sleep(0.01)
        row = db.get(EstateExecution, dispatch.execution_id)
        assert row.lifecycle_state == "interrupted" and row.finished_at is not None and row.result_json is None


def test_dispatch_read_only_without_repo_field_passes_no_repo_id(fixture_config, monkeypatch):
    """No task['repo'] named at all — must not guess a repo_id; the worker
    keeps its own default (empty scratch dir) rather than this function
    inventing one."""
    captured = {}

    def fake_call_worker(host_id, verb, payload, *, deadline_s):
        captured.update(payload)
        return {"result": {"ok": True, "output": "done"}, "attestation": {"host_id": host_id}}

    import src.estate_worker_client as estate_worker_client
    monkeypatch.setattr(estate_worker_client, "call_worker", fake_call_worker)

    estate_router._dispatch_read_only("test-lab", "codex", {"objective": "fix the bug"})
    assert "repo_id" not in captured


def test_dispatch_read_only_surfaces_nonce_mismatch_as_placement_mismatch(fixture_config, monkeypatch):
    """Stage 3 contract fix, end to end through the real
    `_dispatch_read_only` -> `estate_worker_client.call_worker` seam
    (not a stubbed `_dispatch_read_only`, unlike the run_task-level
    telemetry tests below): a nonce-mismatch `WorkerTransportError` must
    surface as `error_code: placement_mismatch` with
    `placement.observed_host` set and `placement.executed_host` left
    `None` -- never treated as a successful/attested execution."""
    import src.estate_worker_client as estate_worker_client

    def fake_call_worker(host_id, verb, payload, *, deadline_s):
        raise estate_worker_client.WorkerTransportError(
            "placement_mismatch", "attestation nonce does not match request",
            observed_host_id=host_id,
        )
    monkeypatch.setattr(estate_worker_client, "call_worker", fake_call_worker)

    result = estate_router._dispatch_read_only("test-lab", "codex", {"objective": "fix the bug"})
    assert result["ok"] is False
    assert result["error_code"] == "placement_mismatch"
    assert result["placement"]["executed_host"] is None
    assert result["placement"]["observed_host"] == "test-lab"


def _qualify_codex_write(fixture_config, host_id="test-lab"):
    estate_path = fixture_config / "estate.yaml"
    estate = yaml.safe_load(estate_path.read_text())
    for host in estate["hosts"]:
        if host["id"] == host_id:
            host["worker"]["qualified_executors"] = sorted(
                set(host["worker"].get("qualified_executors") or []) | {"codex-write"})
    estate_path.write_text(yaml.safe_dump(estate))


def test_scenario_a_implementation_mode_dispatches_codex_write_under_active_lease(
        fixture_config, monkeypatch, tmp_path):
    """Stage 6: implementation mode dispatches through the WORKER write lane
    on route.host -- never in-process -- once route.host holds the lease
    and has codex-write qualified."""
    repo_path = tmp_path / "test-repo"
    repo_path.mkdir()
    (fixture_config / "repositories.yaml").write_text(yaml.safe_dump({
        "repos": [{"id": "test-repo", "path": str(repo_path)}],
    }))
    _qualify_codex_write(fixture_config)
    recorded_route = {}

    def fake_record(task, **kwargs):
        recorded_route.update(task=task, **kwargs)
        return "implementation-decision"

    monkeypatch.setattr(estate_router, "_record_decision", fake_record)
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda *a, **k: None)
    import src.estate_write_lane as write_lane
    monkeypatch.setattr(write_lane, "_lease_authority", lambda repo_id, host_id: {
        "ok": True, "lease_id": "lease-1", "branch": "feature/demo", "worktree_path": "/w",
    })
    monkeypatch.setattr(estate_router, "_execute_codex_with_sandbox",
                        lambda *a, **k: pytest.fail("the control plane must never run codex in-process"))
    dispatched = {}

    def fake_lane(objective, **kwargs):
        dispatched.update(objective=objective, **kwargs)
        return {"ok": True, "provider": "codex-write", "execution_id": "exec-scenario-a",
                "lifecycle_state": "running", "dispatch": "new",
                "next_action": {"http": "GET /api/estate/run/exec-scenario-a?wait=60",
                                "cli": "aoteru execution exec-scenario-a --wait 60"}}

    monkeypatch.setattr(estate_router, "execute_write_via_worker", fake_lane)

    result = estate_router.run_task({
        "task_class": "bounded_code_implementation", "objective": "implement it", "repo": "test-repo",
        "requirements": {"capabilities": ["reasoning-strong"]},
        "subject": "test-repo:pr:226", "head_sha": "a" * 40, "function": "feat(router)",
        "routing": {"allow_paid_escalation": True, "mode": "implementation"},
    })

    assert result["ok"] is True and result["executed"] is True
    assert result["execution_id"] == "exec-scenario-a"
    assert result["dispatch"] == "new"
    assert result["next_action"]["cli"] == "aoteru execution exec-scenario-a --wait 60"
    assert dispatched == {"objective": "implement it", "repo_id": "test-repo",
                          "host_id": result["route"]["host"], "decision_id": "implementation-decision",
                          "subject": "test-repo:pr:226", "head_sha": "a" * 40, "function": "feat(router)"}
    assert recorded_route["task"]["recommended_route"] == "codex_eligible"


def test_implementation_mode_refused_when_codex_write_not_qualified_on_route_host(fixture_config, monkeypatch, tmp_path):
    repo_path = tmp_path / "test-repo"
    repo_path.mkdir()
    (fixture_config / "repositories.yaml").write_text(yaml.safe_dump({
        "repos": [{"id": "test-repo", "path": str(repo_path)}],
    }))
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "implementation-decision")
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda *a, **k: None)
    monkeypatch.setattr(estate_router, "execute_write_via_worker", lambda *a, **k: pytest.fail("must not dispatch"))
    result = estate_router.run_task({
        "task_class": "bounded_code_implementation", "objective": "implement it", "repo": "test-repo",
        "requirements": {"capabilities": ["reasoning-strong"]},
        "routing": {"allow_paid_escalation": True, "mode": "implementation"},
    })
    assert result["ok"] is False and result["executed"] is False
    assert "not qualified" in result["execution_error"]
    assert result["escalation_reason"] == "write_lease_missing"


def test_record_decision_rejects_invalid_nondelegation_reason_even_off_preflight_path(fixture_config):
    """`/api/estate/route` and `/api/estate/run` accept `nondelegation_reason`
    on the raw envelope (routes/estate_routing_routes.py) without routing
    through `delegation_preflight`'s validation — `_record_decision` must
    re-validate itself so a caller can't stamp an arbitrary/junk reason
    onto telemetry by skipping `/api/estate/preflight`."""
    from src.routing_evaluator import get_decision_by_id

    junk_id = estate_router._record_decision(
        {"task_class": "audit", "nondelegation_reason": "because I said so"},
        host_id="test-lab", executor="deterministic", model_alias=None,
        concrete_model=None, status="complete",
    )
    assert get_decision_by_id(junk_id)["nondelegation_reason"] is None

    fixed_id = estate_router._record_decision(
        {"task_class": "audit", "nondelegation_reason": "architecture_judgement"},
        host_id="test-lab", executor="deterministic", model_alias=None,
        concrete_model=None, status="complete",
    )
    assert get_decision_by_id(fixed_id)["nondelegation_reason"] == "architecture_judgement"

    freeform_id = estate_router._record_decision(
        {"task_class": "audit", "nondelegation_reason": "other: bespoke evidence-backed reason"},
        host_id="test-lab", executor="deterministic", model_alias=None,
        concrete_model=None, status="complete",
    )
    assert get_decision_by_id(freeform_id)["nondelegation_reason"] == "other: bespoke evidence-backed reason"


def test_implementation_mode_without_active_lease_hard_fails(fixture_config, monkeypatch, tmp_path):
    repo_path = tmp_path / "test-repo"
    repo_path.mkdir()
    (fixture_config / "repositories.yaml").write_text(yaml.safe_dump({
        "repos": [{"id": "test-repo", "path": str(repo_path)}],
    }))
    _qualify_codex_write(fixture_config)
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "implementation-decision")
    import src.park_lease_ops as ops
    monkeypatch.setattr(ops, "active_lease_for_repo", lambda repo_id, host_id: None)
    called = []
    monkeypatch.setattr(estate_router, "_execute_codex_with_sandbox", lambda *a, **k: called.append(True))
    monkeypatch.setattr(estate_router, "execute_write_via_worker", lambda *a, **k: called.append(True))
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda *a, **k: None)

    result = estate_router.run_task({
        "task_class": "bounded_code_implementation", "objective": "implement it", "repo": "test-repo",
        "requirements": {"capabilities": ["reasoning-strong"]},
        "routing": {"allow_paid_escalation": True, "mode": "implementation"},
    })

    assert result["ok"] is False
    assert result["executed"] is False
    assert "authoritative active lease" in result["execution_error"]
    assert called == []


def test_codex_write_authority_denies_live_checkout_path_even_if_leased(fixture_config, monkeypatch, tmp_path):
    repo_path = tmp_path / "test-repo"
    repo_path.mkdir()
    (fixture_config / "repositories.yaml").write_text(yaml.safe_dump({
        "repos": [{"id": "test-repo", "path": str(repo_path)}],
    }))
    monkeypatch.setattr(
        estate_router,
        "active_lease_for_repo",
        lambda repo_id, host_id: {
            "lease_id": "lease-1",
            "repo_id": repo_id,
            "host_id": host_id,
            "worktree_path": str(repo_path),
            "branch": "feature/demo",
            "allowed_write_scope": "repo",
        },
    )
    monkeypatch.setattr(estate_router.worktree_ops, "is_live_checkout_path", lambda repo_id, path: True)

    result = estate_router._codex_write_authority("test-repo", "test-lab")

    assert result["ok"] is False
    assert "live registered checkout" in result["error"]


def test_codex_write_authority_denies_invalid_or_mismatched_worktree(fixture_config, monkeypatch, tmp_path):
    repo_path = tmp_path / "test-repo"
    repo_path.mkdir()
    bad_worktree = tmp_path / "not-a-real-worktree"
    bad_worktree.mkdir()
    (fixture_config / "repositories.yaml").write_text(yaml.safe_dump({
        "repos": [{"id": "test-repo", "path": str(repo_path)}],
    }))
    monkeypatch.setattr(
        estate_router,
        "active_lease_for_repo",
        lambda repo_id, host_id: {
            "lease_id": "lease-1",
            "repo_id": repo_id,
            "host_id": host_id,
            "worktree_path": str(bad_worktree),
            "branch": "feature/demo",
            "allowed_write_scope": "repo",
        },
    )
    monkeypatch.setattr(estate_router.worktree_ops, "is_live_checkout_path", lambda repo_id, path: False)
    monkeypatch.setattr(
        estate_router.worktree_ops,
        "verify_worktree",
        lambda repo_id, path, branch: {"ok": False, "reason": "path is not a registered linked git worktree for this repo"},
    )

    result = estate_router._codex_write_authority("test-repo", "test-lab")

    assert result["ok"] is False
    assert "failed verification" in result["error"]


def test_scenario_b_repetitive_compute_dispatches_to_remote_local_executor(fixture_config, monkeypatch):
    monkeypatch.setattr(estate_router, "_record_decision", lambda *a, **k: "remote-decision")
    monkeypatch.setattr(estate_router, "_ollama_model_live", lambda model, timeout=3.0: (True, "live"))

    def fake_dispatch(host_id, executor, task, **kwargs):
        return {"ok": True, "output": "scan complete", "latency_ms": 4, "placement": _fake_placement(host_id)}
    monkeypatch.setattr(estate_router, "_dispatch_read_only", fake_dispatch)
    outcome = {}
    monkeypatch.setattr(estate_router, "_update_decision_outcome", lambda decision_id, **kwargs: outcome.update(kwargs))

    result = estate_router.run_task({
        "task_class": "batch_repository_scan", "objective": "scan repository",
        "requirements": {"capabilities": ["local-fast"]},
    })

    assert result["executed"] is True
    assert result["route"]["host"] == "test-lab"
    assert result["route"]["executor"] == "local"
    assert outcome["actual_route"] == "local"


@pytest.mark.parametrize(
    ("executor", "expected_sandbox"),
    [("execute_codex", "read-only"), ("execute_codex_write", "workspace-write")],
)
def test_codex_lanes_preserve_distinct_sandbox_authority(
        runtime_db, fixture_config, monkeypatch, tmp_path, executor, expected_sandbox):
    import subprocess

    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "codex"))
    captured = {}

    class FakeProc:
        def __init__(self, args, **kwargs):
            captured["args"] = args
            output_path = args[args.index("-o") + 1]
            estate_router.Path(output_path).write_text("done")
            self.returncode = 0
            self.pid = 4242

        def communicate(self, timeout=None):
            return ("", "")

    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    fn = getattr(estate_router, executor)
    if executor == "execute_codex_write":
        # Stage 6: the direct in-process write lane fails closed and never
        # launches a process (the worker lane owns workspace-write).
        result = estate_router.execute_codex_write("do it", repo_id="test-repo", host_id="test-lab")
        assert result["ok"] is False and result["authority_denied"] is True
        assert "args" not in captured
        return
    if executor == "execute_codex_write":  # pragma: no cover - retained for Stage 9 removal
        worktree_path = tmp_path / "isolated-worktree"
        worktree_path.mkdir()
        monkeypatch.setattr(estate_router, "resolve_repo_path", lambda repo_id: str(tmp_path))
        monkeypatch.setattr(estate_router, "active_lease_for_repo", lambda repo_id, host_id: {
            "lease_id": "lease-1", "worktree_path": str(worktree_path), "branch": "feature/demo", "allowed_write_scope": "repo",
        })
        monkeypatch.setattr(estate_router.worktree_ops, "is_live_checkout_path", lambda repo_id, path: False)
        monkeypatch.setattr(
            estate_router.worktree_ops,
            "verify_worktree",
            lambda repo_id, path, branch: {"ok": True, "path": str(worktree_path), "branch": branch},
        )
        result = fn("do it", repo_id="test-repo", host_id="test-lab")
    else:
        result = fn("do it", cwd=str(tmp_path))

    assert result["ok"] is True
    sandbox_index = captured["args"].index("--sandbox")
    assert captured["args"][sandbox_index + 1] == expected_sandbox
    args = captured["args"]
    assert args[args.index("--model") + 1] == "gpt-6.1-sol"
    assert args[args.index("-c") + 1] == "model_reasoning_effort=high"


def test_codex_executor_fails_before_launch_if_current_model_is_unverifiable(runtime_db, monkeypatch):
    import subprocess
    from src.subscription_model_policy import SubscriptionModelError
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "/usr/bin/codex"))
    def unavailable(_binary):
        raise SubscriptionModelError("known newer subscription version is missing")
    monkeypatch.setattr(estate_router, "resolve_latest_codex_model", unavailable)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not execute an old model"))
    result = estate_router.execute_codex("do not downgrade")
    assert result["ok"] is False
    assert result["model_policy"] == "fail_closed"
    assert "newer" in result["error"]
