"""Tests for the durable implementation-mode execution lifecycle
(EstateExecution): submission/polling decoupled from the HTTP request
that submitted it, process/watchdog provenance, restart reconciliation,
and finalisation. Recovers the intent of the preserved pre-incident
draft (recovery/odysseus-live-dirty-20260901-162516/files/
test_estate_execution_runtime.py) adapted to the actual current API --
execution_id is server-generated (not caller-supplied), state lives on
EstateExecution via get_estate_execution/_update_estate_execution, and
_execute_codex_with_sandbox's own timeout/process-group-kill handling
(d8f9836/70844c3/8d529d5) is exercised unmodified, not reimplemented.

Not ported from the preserved draft: a "repeated call with the same
execution_id launches two workers" test -- it asserted the opposite of
what a live in-progress debugging session (caught mid-incident,
2026-09-01) was trying to fix (idempotent-retry dedup), and doesn't map
onto execution_id being server-generated here. Whether idempotent-retry
dedup should be added is an open design question, not decided by this
file either way.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from tests.helpers.import_state import clear_fake_database_modules
from tests.helpers.sqlite_db import make_temp_sqlite

clear_fake_database_modules()

import core.database as cdb
from core.database import EstateExecution, RoutingDecision, get_db_session

import src.estate_router as estate_router
from src import estate_write_lane as lane


def _fake_popen_factory(hold_event, exit_code=0, output="ok"):
    instances = []
    next_pid = 40000

    class _FakeProcess:
        def __init__(self, argv, **kwargs):
            nonlocal next_pid
            self.argv = argv
            self.kwargs = kwargs
            self.pid = next_pid
            next_pid += 1
            self.returncode = None
            self._killed_event = threading.Event()
            self._out_path = None
            if "-o" in argv:
                self._out_path = argv[argv.index("-o") + 1]
            instances.append(self)

        def communicate(self, timeout=None):
            if self.returncode is not None:
                # Already killed/reaped -- a real Popen.communicate()
                # called after the process has exited returns
                # immediately rather than re-blocking.
                stderr = "" if self.returncode == 0 else output
                return "", stderr
            if timeout is None:
                hold_event.wait()
            elif not hold_event.wait(timeout):
                raise subprocess.TimeoutExpired(self.argv, timeout)
            if self._out_path is not None:
                from pathlib import Path
                out_file = Path(self._out_path)
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(output)
            if self.returncode is None:
                self.returncode = exit_code
            stderr = "" if self.returncode == 0 else output
            return "", stderr

        def kill(self):
            self.returncode = -9
            self._killed_event.set()

        def wait(self, timeout=None):
            if self.returncode is None:
                if timeout is None:
                    self._killed_event.wait()
                elif not self._killed_event.wait(timeout):
                    raise subprocess.TimeoutExpired(self.argv, timeout)
            return self.returncode

    def _factory(argv, **kwargs):
        return _FakeProcess(argv, **kwargs)

    _factory.instances = instances
    return _factory


@pytest.fixture
def runtime_db(monkeypatch):
    session_local, engine, tmpfile = make_temp_sqlite(cdb.Base.metadata)
    monkeypatch.setattr(cdb, "SessionLocal", session_local)
    # The legacy in-process lane only ever ran on the backend's own host;
    # Stage 6 reconciliation marks a NULL-handle row on any OTHER host
    # `lost`, so these legacy-lane tests run as that host.
    monkeypatch.setattr(estate_router, "current_host_id", lambda: "test-lab")
    yield
    engine.dispose()
    os.unlink(tmpfile.name)


def _insert_decision(decision_id):
    with get_db_session() as db:
        db.add(RoutingDecision(
            id=decision_id, task_class="bounded_code_implementation",
            host_id="test-lab", executor="codex-write", status="complete",
            escalated=True, retries=0,
        ))


def _fresh_authority(tmp_path, monkeypatch, *, lease_id="lease-1", branch="feat/x"):
    monkeypatch.setattr(
        estate_router, "_codex_write_authority",
        lambda repo_id, host_id: {"ok": True, "cwd": str(tmp_path), "lease_id": lease_id},
    )
    monkeypatch.setattr(
        estate_router, "active_lease_for_repo",
        lambda repo_id, host_id: {
            "lease_id": lease_id, "worktree_path": str(tmp_path),
            "branch": branch, "allowed_write_scope": "repo",
        },
    )


def _patch_os_kill_for_fake_popen(monkeypatch, fake_popen):
    """Reconciliation calls the real os.kill(pid, 0) to check whether a
    recorded worker_pid still exists. A fake test pid never does, so
    without this a poll while a fake worker is still "running" would
    have reconciliation (correctly, for what it can observe) mark the
    row interrupted. Map liveness onto the fake process table instead."""
    real_kill = os.kill

    def _fake_kill(pid, sig):
        for proc in fake_popen.instances:
            if proc.pid == pid:
                if proc.returncode is None:
                    return  # still "alive"
                raise ProcessLookupError(pid)
        real_kill(pid, sig)

    monkeypatch.setattr(os, "kill", _fake_kill)


# ---------------------------------------------------------------------
# Submission / lifecycle
# ---------------------------------------------------------------------





# ---------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------


def test_authority_denial_creates_no_execution_row(runtime_db, monkeypatch, tmp_path):
    monkeypatch.setattr(
        estate_router, "_codex_write_authority",
        lambda repo_id, host_id: {
            "ok": False,
            "error": f"refusing implementation mode in live registered checkout for {repo_id!r}",
        },
    )
    result = estate_router.execute_codex_write_durable(
        "implement it", repo_id="test-repo", host_id="test-lab",
    )
    assert result["ok"] is False
    assert result["authority_denied"] is True
    assert "execution_id" not in result




# ---------------------------------------------------------------------
# Process handling
# ---------------------------------------------------------------------



def test_no_permanent_phantom_running_after_process_death(runtime_db, monkeypatch, tmp_path):
    """Simulates a row left "running" with a worker_pid that no longer
    exists on the host (backend restarted or worker crashed) -- a poll
    must reconcile it to a truthful terminal state, not leave it
    running forever."""
    from datetime import timedelta
    from core.database import SessionLocal, utcnow_naive

    _fresh_authority(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        # A pid essentially guaranteed not to exist. Backdated well past
        # the pid-not-found grace period so this represents a genuinely
        # stale row (e.g. from a backend restart), not a process that
        # simply exited an instant ago and is about to be marked
        # succeeded by its own _run() thread.
        phantom_pid = 2**30
        stale_time = utcnow_naive() - timedelta(seconds=60)
        db.add(EstateExecution(
            id="exec-phantom", objective="x", executor="codex-write", provider="codex",
            host_id="test-lab", repo_id="test-repo", lease_id="lease-1",
            worktree_path=str(tmp_path), branch="feat/x",
            lifecycle_state="running", worker_pid=phantom_pid, process_group_id=phantom_pid,
            submitted_at=stale_time, updated_at=stale_time,
        ))
        db.commit()
    finally:
        db.close()

    state = estate_router.get_estate_execution("exec-phantom")
    assert state["lifecycle_state"] == "interrupted"
    assert "no longer exists" in state["error"]


# ---------------------------------------------------------------------
# Restart / reconciliation


def test_sqlite_advisory_ownership_migration_preserves_legacy_rows(runtime_db, monkeypatch):
    from sqlalchemy import text

    with get_db_session() as db:
        engine = db.get_bind()
        db.add(EstateExecution(id="legacy", objective="synthetic", executor="lazyusage-advisory", provider="codex",
                               host_id="test-lab", repo_id="odysseus", lifecycle_state="running"))
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE estate_executions DROP COLUMN advisory_ownership_json"))
    monkeypatch.setattr(cdb, "engine", engine)
    cdb._migrate_add_estate_execution_worker_columns()
    cdb._migrate_add_estate_execution_worker_columns()
    with get_db_session() as db:
        row = db.get(EstateExecution, "legacy")
        assert row.lifecycle_state == "running"
        assert row.advisory_ownership_json is None and row.worker_handle_json is None


@pytest.mark.parametrize("scenario,expected,signal_calls", [
    ("group_already_exited", "interrupted", 0),
    ("controller_alive", "running", 0),
    ("verified_group", "interrupted", 1),
    ("group_unproved", "running", 1),
    ("binding_missing", "running", 1),
    ("same_machine_reboot", "interrupted", 0),
    ("different_machine_reboot", "running", 0),
    ("different_host_reboot", "running", 0),
    ("namespace_unknown", "running", 0),
    ("identity_unavailable", "running", 0),
    ("pending", "running", 0),
    ("not_launched", "interrupted", 0),
])
def test_advisory_recovery_requires_machine_controller_and_group_proof(
    runtime_db, monkeypatch, scenario, expected, signal_calls,
):
    identity = {"host_id": "test-lab", "machine_id": "test-machine", "boot_id": "test-boot",
                "pid_namespace": "test-namespace"}
    record = {**identity, "state": "recorded", "pid": 4200, "pgid": 4200, "start_ticks": 4,
              "proc_inode": 17, "controller_pid": 4100, "controller_start_ticks": 3}
    if scenario.endswith("reboot"):
        identity["boot_id"] = "new-boot"
    if scenario == "different_machine_reboot":
        identity["machine_id"] = "different-machine"
    if scenario == "different_host_reboot":
        identity["host_id"] = "different-host"
    if scenario == "namespace_unknown":
        identity["pid_namespace"] = "different-namespace"
    if scenario == "pending":
        record = {"state": "launching"}
    if scenario == "not_launched":
        record = {"state": "not_launched"}

    def here():
        if scenario == "identity_unavailable":
            raise OSError("unavailable identity")
        return identity

    probes, bindings = [], []

    def group_empty(ownership):
        probes.append(ownership)
        return scenario == "group_already_exited" or (scenario == "verified_group" and len(probes) >= 3)

    def signal_group(ownership):
        assert probes == [record]
        bindings.append(ownership)
        return scenario != "binding_missing"

    clock = iter((0.0, 2.0)) if scenario == "group_unproved" else iter((0.0, 0.1))
    monkeypatch.setattr(estate_router, "_advisory_host_identity", here)
    monkeypatch.setattr(lane, "_advisory_controller_gone", lambda ownership: scenario != "controller_alive")
    monkeypatch.setattr(lane, "_advisory_session_empty", group_empty)
    monkeypatch.setattr(lane, "_signal_verified_advisory_group", signal_group)
    monkeypatch.setattr(lane.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(lane.time, "sleep", lambda seconds: None)
    with get_db_session() as db:
        db.add(EstateExecution(id="advisory", objective="synthetic", executor="lazyusage-advisory", provider="codex",
                               host_id="test-lab", repo_id="odysseus", lifecycle_state="running",
                               advisory_ownership_json=json.dumps(record)))
    with get_db_session() as db:
        assert lane._reconcile_legacy(db, EstateExecution) == int(expected == "interrupted")
        row = db.get(EstateExecution, "advisory")
        assert row.lifecycle_state == expected
        assert bool(row.finished_at) == (expected == "interrupted")
        assert row.error and row.result_json is None and row.worker_handle_json is None
    assert bindings == [record] * signal_calls


@pytest.mark.parametrize("within_grace", [False, True])
def test_advisory_keeps_attested_result_after_late_group_exit(runtime_db, monkeypatch, within_grace):
    from src.estate_router import AdvisoryDispatch

    identity = {"host_id": "test-lab", "machine_id": "test-machine", "boot_id": "test-boot",
                "pid_namespace": "test-namespace"}
    record = {**identity, "state": "recorded", "pid": 4200, "pgid": 4200, "start_ticks": 4,
              "proc_inode": 17, "controller_pid": 4100, "controller_start_ticks": 3}
    exited, probes = [], []

    def session_empty(ownership):
        probes.append(ownership)
        return bool(exited)

    def sleep_until_exit(delay):
        assert probes == [record]
        assert delay > 0
        exited.append(True)

    monkeypatch.setattr(estate_router, "_advisory_host_identity", lambda: identity)
    monkeypatch.setattr(lane, "ADVISORY_SETTLE_GRACE_SECONDS", 5.0 if within_grace else 0.0)
    monkeypatch.setattr(lane, "_advisory_controller_gone", lambda ownership: False)
    monkeypatch.setattr(lane, "_advisory_session_empty", session_empty)
    monkeypatch.setattr(lane, "_signal_verified_advisory_group", lambda ownership: False)
    monkeypatch.setattr(lane.time, "sleep", sleep_until_exit)
    with get_db_session() as db:
        db.add(EstateExecution(id="advisory", objective="synthetic", executor="lazyusage-advisory", provider="codex",
                               host_id="test-lab", repo_id="odysseus", lifecycle_state="running",
                               advisory_ownership_json=json.dumps(record)))
    dispatch = AdvisoryDispatch("advisory")
    dispatch.started = dispatch.acknowledged = True
    attested = json.dumps({"ok": True, "executed": True})
    with get_db_session() as db:
        lane.settle_advisory_dispatch(db, "advisory", dispatch, result_json=attested, succeeded=True)
        row = db.get(EstateExecution, "advisory")
        if within_grace:
            assert probes == [record, record]
            assert row.lifecycle_state == "succeeded" and row.finished_at and row.result_json == attested
            assert "released" not in json.loads(row.advisory_ownership_json)
            return
        assert row.lifecycle_state == "running" and row.result_json == attested
        assert json.loads(row.advisory_ownership_json)["released"] is True
    with get_db_session() as db:
        assert lane._reconcile_legacy(db, EstateExecution) == 0
        assert db.get(EstateExecution, "advisory").lifecycle_state == "running"
    exited.append(True)
    with get_db_session() as db:
        assert lane._reconcile_legacy(db, EstateExecution) == 1
        row = db.get(EstateExecution, "advisory")
        assert row.lifecycle_state == "succeeded" and row.result_json == attested and row.finished_at
        assert row.error is None


@pytest.mark.parametrize("acknowledged,expected", [(False, "failed"), (True, "succeeded")])
def test_not_launched_advisory_requires_acknowledgement_for_success(runtime_db, acknowledged, expected):
    with get_db_session() as db:
        db.add(EstateExecution(id="unlaunched", objective="synthetic", executor="lazyusage-advisory",
                               provider="codex", host_id="test-lab", repo_id="odysseus", lifecycle_state="running",
                               advisory_ownership_json='{"state":"not_launched"}'))
    dispatch = estate_router.AdvisoryDispatch("unlaunched")
    dispatch.started = True
    dispatch.acknowledged = acknowledged
    with get_db_session() as db:
        lane.settle_advisory_dispatch(db, dispatch.execution_id, dispatch, result_json='{"ok":true}', succeeded=True)
        row = db.get(EstateExecution, dispatch.execution_id)
        assert row.lifecycle_state == expected and row.finished_at is not None


@pytest.mark.skipif(sys.platform != "linux", reason="requires a real Linux process group")
def test_advisory_group_binding_rejects_reused_identity(monkeypatch):
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE, start_new_session=True) as proc:
        backend = estate_router._advisory_process(proc.pid)
        record = {"pid": proc.pid, "pgid": proc.pid, "start_ticks": backend["start_ticks"],
                  "proc_inode": backend["proc_inode"]}
        signals = []

        def pidfd_signal(fd, sig, info, flags):
            assert estate_router._advisory_proc_identity(fd)["pgid"] == proc.pid
            signals.append((sig, flags))

        monkeypatch.setattr(signal, "pidfd_send_signal", pidfd_signal, raising=False)
        try:
            assert not lane._signal_verified_advisory_group({**record, "start_ticks": record["start_ticks"] + 1})
            assert not lane._signal_verified_advisory_group({**record, "proc_inode": record["proc_inode"] + 1})
            assert signals == []
            assert lane._signal_verified_advisory_group(record)
            assert signals == [(signal.SIGKILL, 1 << 2)]
        finally:
            proc.stdin.close()


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux procfs and orphan adoption")
def test_advisory_controller_restart_mid_run(runtime_db, monkeypatch, tmp_path):
    import ctypes

    ready = tmp_path / "provider-started"
    release = tmp_path / "provider-release"
    provider = """
import json, os, sqlite3, sys, time
from pathlib import Path
with sqlite3.connect(sys.argv[1]) as db:
    ownership = json.loads(db.execute('select advisory_ownership_json from estate_executions where id=?',
                                      ('restart',)).fetchone()[0])
assert ownership['state'] == 'recorded' and ownership['pid'] == os.getpid()
Path(sys.argv[2]).touch()
deadline = time.monotonic() + 15
while not Path(sys.argv[3]).exists() and time.monotonic() < deadline:
    time.sleep(0.02)
"""
    controller = """
import sys
from src import estate_router as router
router.current_host_id = lambda: 'test-lab'
dispatch = router.AdvisoryDispatch('restart')
claim = ('restart', dispatch.start('test-lab'))
with router._spawn_advisory_backend([sys.executable, '-c', sys.argv[1], *sys.argv[2:]],
                                    claim=claim, start_new_session=True) as backend:
    backend.wait(timeout=20)
"""
    with get_db_session() as db:
        path = db.get_bind().url.database
        db.add(EstateExecution(id="restart", objective="synthetic", executor="lazyusage-advisory", provider="codex",
                               host_id="test-lab", repo_id="odysseus", lifecycle_state="running",
                               advisory_ownership_json=estate_router.ADVISORY_OWNERSHIP_PENDING))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    monkeypatch.setattr(lane, "_signal_verified_advisory_group", lambda ownership: False)
    libc = ctypes.CDLL(None, use_errno=True)
    previous = ctypes.c_int()
    assert libc.prctl(37, ctypes.byref(previous), 0, 0, 0) == 0  # PR_GET_CHILD_SUBREAPER
    assert libc.prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
    backend_pid = None
    proc = None
    try:
        proc = subprocess.Popen([sys.executable, "-c", controller, provider, path, str(ready), str(release)])
        deadline = time.monotonic() + 8
        while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        with get_db_session() as db:
            row = db.get(EstateExecution, "restart")
            backend_pid = json.loads(row.advisory_ownership_json)["pid"]
            assert lane._reconcile_legacy(db, EstateExecution) == 0
            assert "controller" in db.get(EstateExecution, "restart").error
        proc.kill()
        assert proc.wait(timeout=5) == -signal.SIGKILL
        with get_db_session() as db:
            assert lane._reconcile_legacy(db, EstateExecution) == 0
            assert "no verified signal binding" in db.get(EstateExecution, "restart").error
        release.touch()
        assert os.waitpid(backend_pid, 0) == (backend_pid, 0)
        backend_pid = None
        with get_db_session() as db:
            assert lane._reconcile_legacy(db, EstateExecution) == 1
            row = db.get(EstateExecution, "restart")
            assert row.lifecycle_state == "interrupted" and row.result_json is None
    finally:
        release.touch(exist_ok=True)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if backend_pid is not None:
            os.waitpid(backend_pid, 0)
        assert libc.prctl(36, previous.value, 0, 0, 0) == 0
# ---------------------------------------------------------------------

def test_completed_execution_survives_reconciliation_sweep(runtime_db, monkeypatch, tmp_path):
    from core.database import SessionLocal

    _fresh_authority(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        db.add(EstateExecution(
            id="exec-done", objective="x", executor="codex-write", provider="codex",
            host_id="test-lab", repo_id="test-repo", lease_id="lease-1",
            worktree_path=str(tmp_path), branch="feat/x",
            lifecycle_state="succeeded", worker_pid=99999, result_json='{"ok": true}',
        ))
        db.commit()
    finally:
        db.close()

    state = estate_router.get_estate_execution("exec-done")
    assert state["lifecycle_state"] == "succeeded"
    assert state["result"]["ok"] is True


def test_young_accepted_row_with_no_pid_yet_is_not_reconciled_prematurely(runtime_db, monkeypatch, tmp_path):
    from core.database import SessionLocal, utcnow_naive

    db = SessionLocal()
    try:
        db.add(EstateExecution(
            id="exec-young", objective="x", executor="codex-write", provider="codex",
            host_id="test-lab", repo_id="test-repo", lease_id="lease-1",
            worktree_path=str(tmp_path), branch="feat/x",
            lifecycle_state="accepted", submitted_at=utcnow_naive(),
        ))
        db.commit()
    finally:
        db.close()

    state = estate_router.get_estate_execution("exec-young")
    assert state["lifecycle_state"] == "accepted"


def test_reconciliation_never_relaunches_a_paid_executor(runtime_db, monkeypatch, tmp_path):
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "/fake/codex"))
    calls = []
    monkeypatch.setattr(estate_router, "_execute_codex_with_sandbox",
                        lambda *a, **k: calls.append((a, k)))

    from core.database import SessionLocal
    db = SessionLocal()
    try:
        db.add(EstateExecution(
            id="exec-orphan", objective="x", executor="codex-write", provider="codex",
            host_id="test-lab", repo_id="test-repo", lease_id="lease-1",
            worktree_path=str(tmp_path), branch="feat/x",
            lifecycle_state="running", worker_pid=2**30,
        ))
        db.commit()
    finally:
        db.close()

    estate_router.get_estate_execution("exec-orphan")
    assert calls == []


# ---------------------------------------------------------------------
# Finalisation
# ---------------------------------------------------------------------


# Gate round 7 (finding 1): the legacy in-process durable lane is closed and
# delegates to the Stage 6 worker lane. Its lane-mechanics tests were
# replaced by the Stage 6 equivalents: submission/observation (U13, U18, I4),
# admission reuse (U16), lifecycle (U19-U22, I5), cwd = verified worktree
# (U13 start payload), authority denial with no row (U14/U15), unresolved
# blocking (U21/U34/U37/U38). What remains here: the codex process-group
# timeout cleanup the worker runner still uses, and legacy NULL-handle
# reconciliation for rows created before Stage 6.


def test_codex_process_group_is_killed_on_timeout(runtime_db, monkeypatch, tmp_path):
    """_execute_codex_with_sandbox (used by the worker runner) kills the
    codex process group on timeout and reports it."""
    hold_event = threading.Event()
    fake_popen = _fake_popen_factory(hold_event)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(estate_router, "_codex_available", lambda: (True, "/fake/codex"))
    # The subscription policy resolves the model via `codex debug models`
    # (a subprocess.run call, which itself uses Popen as a context manager).
    # This test targets timeout kill behaviour, so patch the policy seam.
    monkeypatch.setattr(estate_router, "resolve_latest_codex_model",
                        lambda binary: "gpt-6.1-sol")
    monkeypatch.setattr(estate_router, "subscription_effort", lambda: "high")
    kill_calls = []

    def _fake_killpg(pgid, sig):
        assert sig == signal.SIGKILL
        kill_calls.append(pgid)
        for proc in fake_popen.instances:
            if proc.pid == pgid:
                proc.kill()
                return
        raise AssertionError(f"unknown pgid {pgid}")

    monkeypatch.setattr(os, "killpg", _fake_killpg)
    started = []
    result = estate_router._execute_codex_with_sandbox(
        "implement it", sandbox="workspace-write", provider="codex", timeout=0.05, cwd=str(tmp_path),
        on_started=started.append,
    )
    assert kill_calls == [fake_popen.instances[0].pid] == started
    assert result["ok"] is False and "timed out" in result["error"]


def test_legacy_durable_lane_only_delegates_to_the_worker_lane(runtime_db, monkeypatch):
    """No in-process workspace-write remains: the legacy name forwards to
    execute_write_via_worker (which re-validates the lease in-transaction)."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("no in-process codex"))
    seen = {}
    monkeypatch.setattr(estate_router, "execute_write_via_worker",
                        lambda objective, **kw: seen.update(objective=objective, **kw) or {"ok": False})
    estate_router.execute_codex_write_durable("x", repo_id="r", host_id="h", decision_id="d")
    assert seen == {"objective": "x", "repo_id": "r", "host_id": "h", "decision_id": "d",
                    "wait_timeout": 30.0, "timeout": 1800.0}
