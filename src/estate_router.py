"""estate_router.py — central model+host routing authority.

docs/aoteru-model-host-routing-contract.md (Phase B of the long-horizon
continuation contract). One routing authority for Odysseus: resolves
WHERE (host, via config/estate.yaml + ParkLease availability) before WHAT
(model/mechanism, via config/models.yaml's evidence-backed capability
aliases). Deliberately extends existing surfaces rather than duplicating
them — confirmed by a targeted audit before this file was written:

- `core.database.ModelEndpoint` / `src.llm_core.list_model_ids` remain the
  live model *inventory*; this module does not re-discover models, it
  resolves an *alias* to whatever `config/models.yaml` already records as
  evidence-backed.
- `src.llm_core` remains the actual provider-call layer; this module never
  makes an HTTP call to a model provider itself.
- `routes/task_routes.py`'s `ScheduledTask`/`TaskRun` remain the cron/event
  automation system; `core.database.RoutingDecision` is a separate,
  smaller outcome log for ad-hoc routing decisions, not a second job queue.
- `src.misumi_task_router` remains persona/task-file dispatch (a different
  concern entirely) and is untouched by this module.

Lab-first: only the `lab` host role is ever actually eligible right now
(`home` fails the live reachability check honestly, same as
`scripts/agent`'s dispatch logic) — this module still goes through the
same `eligible_hosts()` a future multi-host scoring pass would extend,
rather than hardcoding "always lab".
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

import yaml

from src.subscription_model_policy import (
    SubscriptionModelError, resolve_latest_codex_model, subscription_effort,
)
from src.runtime_paths import get_app_root
from src.park_lease_ops import active_lease_for_repo
from src import worktree_ops
from src import sol_packet_compiler as _packets
from src import estate_worker_procs as _estate_worker_procs
from src.estate_worker_procs import (
    _kill_process_tree as _worker_kill_process_tree,
    _proc_is_live_nonzombie,
    _proc_ppid,
    _proc_stat_fields,
    _process_tree_pids,
)

_CONFIG_DIR = Path(get_app_root()) / "config"


def _provider_outcome(result: dict, now=None, *, host_tz=None) -> dict:
    """Failure evidence always wins; reset clocks are relative to the outcome."""
    if result.get("provider") in {"glm", "claude"} and result.get("error_code") in {"bad_output", "model_mismatch", "nonzero_exit"}:
        return {"state": "unknown", "retry_after": None, "reason": "GLM output could not be verified",
                "retry_after_assumed": False}
    now = now or datetime.now().astimezone()
    host_tz = host_tz or now.tzinfo
    states = [result[k] for k in ("status", "state", "terminal_state", "lifecycle_state") if result.get(k) is not None]
    exits = [result[k] for k in ("exit_code", "exit_status", "returncode") if result.get(k) is not None]
    if (result.get("ok") is True and not result.get("error") and not result.get("evidence_truncated") and exits and states
            and all(type(code) in (int, str) and code in (0, "0") for code in exits)
            and all(s in {"complete", "completed", "succeeded"} for s in states)):
        # Structural success is decided before any text is read: a long transcript that quotes "# noqa: F401", "timeout"
        # or an old error line must never turn a clean run into a failure. Text only explains runs that did not succeed.
        return {"state": "ok", "retry_after": None, "reason": "no provider error", "retry_after_assumed": False}
    glm_code = result.get("error_code") if result.get("provider") in {"glm", "claude"} else None
    # A FAILED call that ran an agent session leaves a transcript, and execute_codex embeds the last 1000
    # characters of it in `error`. That prose (a model reading code that mentions "authentication" or "usage
    # limit") must never create an auth or quota state: live 2026-11-21 a plain Codex timeout was recorded as
    # auth_failed and gated the provider. So, for a call that ran a session (its output carries the session
    # markers) the state comes only from the launcher's own header and from the CLI's own error lines (a line
    # that starts, after an optional timestamp, with ERROR or FATAL); a timeout is classified from its header
    # alone. A launch that failed before any session keeps the full text (a bare failure message is evidence).
    fields = {k: str(result.get(k) or "") for k in ("error", "stderr", "output", "stdout")}
    header = fields["error"].partition("\n")[0]
    session = re.search(r"openai codex v\d|session id:|tokens used", "\n".join(fields.values()), re.I) is not None
    # execute_codex embeds the LAST 1000 characters of a transcript in `error`, which may have lost its banner.
    # A long multi-line failure text without session markers is such a tail: its words never set `auth_failed`
    # (Sol review of #304). Quota and transport evidence are unchanged.
    transcript_tail = not session and len(fields["error"]) > 400
    if "timed out" in header.lower() and len(header) < 200:
        evidence = [header]
    elif session:
        launcher = re.match(r"(.*?exited -?\d+:)(.*)", header)
        evidence = [launcher.group(1) if launcher else header]
        if launcher and re.match(r"\s*(?:\S+\s+)?(?:error|fatal)\b", launcher.group(2), re.I):
            evidence.append(launcher.group(2))          # the CLI's own error on the header line
        for value in fields.values():
            evidence += [line for line in value.splitlines()
                         if re.match(r"\s*(?:\S+\s+)?(?:error|fatal)\b", line, re.I)]
    else:
        evidence = list(fields.values())
    text = "\n".join(evidence)
    text = (text + "\n" + "\n".join(map(str, states))).lower().replace("’", "'")
    now = now.replace(tzinfo=host_tz) if now.tzinfo is None else now.astimezone(host_tz)
    retry = now + timedelta(minutes=15)
    attempt_only = False
    # A long markerless transcript tail never sets auth_failed from its prose; the launcher header and stderr
    # still can (a genuine 401 reaches the CLI's stderr), so a real auth failure keeps its timed retry.
    launcher_header = (re.match(r"(.*?exited -?\d+:)", header) or re.match(r"(.*)", header))[1]
    auth_text = text if not transcript_tail else " ".join([launcher_header, fields["stderr"]]).lower()
    if (glm_code == "quota_exhausted" or
            glm_code is None and re.search(r"usage limit|quota (?:exhausted|exceeded)|insufficient_quota", text)):
        reason = "provider usage limit; retry_after_assumed"
        if glm_code == "quota_exhausted" and _GLM_RESET_PASSED in text:
            retry = now + _GLM_STALE_RESET_WAIT        # the provider's stamp is stale; this wait is ours, not stated
        reset = text.partition("try again at")[2]
        clock = re.search(r"(?<!\d)(\d{1,2}:\d{2})\s*(am|pm)?\b", reset)
        if clock:
            try:
                stamp = datetime.strptime("".join(clock.groups(default="")),
                                          "%I:%M%p" if clock[2] else "%H:%M")
                cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", reset).replace(",", "")
                date = re.search(r"\d{4}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}(?: \d{4})?", cleaned)
                day = now
                if " on " in cleaned and date is None:
                    raise ValueError("unparseable reset date")
                if date:
                    for fmt in ("%Y-%m-%d", "%b %d %Y", "%B %d %Y", "%b %d", "%B %d"):
                        try:
                            day = datetime.strptime(date[0], fmt)
                            if "%Y" not in fmt:
                                day = day.replace(year=now.year)
                            break
                        except ValueError:
                            continue
                    else:
                        raise ValueError("unparseable reset date")
                retry = now.replace(year=day.year, month=day.month, day=day.day,
                                    hour=stamp.hour, minute=stamp.minute, second=0, microsecond=0)
                if retry <= now:
                    retry = now.replace(hour=stamp.hour, minute=stamp.minute, second=0,
                                        microsecond=0) + timedelta(days=1)
                reason = "provider usage limit; host wall-clock reset"
            except ValueError:
                pass
        state = "quota_exhausted"
    elif (glm_code == "auth_failed" or glm_code is None and
            re.search(r"unauthorized|authentication|invalid.api.key|not logged in|login required|\b401\b", auth_text)):
        state, reason = "auth_failed", "provider authentication failed"
    elif result.get("provider") in {"glm", "claude"} and (glm_code == "rate_limited" or glm_code is None and
            (re.search(r"rate.limit|too many requests", text)
             or _glm_contextual_429(str(result.get("stderr") or "")))):
        state, reason = "rate_limited", "provider rate limited"
    elif _codex_deadline_after_model_response(result):
        # The CLI reached the model and the model was answering when OUR deadline expired: that proves the transport,
        # login and quota worked, so it must not start a 15-minute `unreachable` cooldown. It is a failed attempt only.
        state, reason, retry, attempt_only = ("unknown", "Codex deadline exceeded after a verified model response; "
                                              "attempt only", None, True)
    elif result.get("provider") in {"glm", "claude"} and result.get("error_code") in {"launcher_missing", "timeout"}:
        state, reason = "unreachable", "GLM launcher unavailable or timed out"
    elif re.search(r"unreachable|connection|timed out|timeout|dns|network", text):
        state, reason = "unreachable", "provider transport unavailable"
    else:
        state, reason, retry = "unknown", "unclassified provider outcome", None
    health = {"state": state, "retry_after": min(retry, now + timedelta(days=7)).astimezone(timezone.utc).isoformat() if retry else None,
              "reason": reason, "retry_after_assumed": "retry_after_assumed" in reason}
    if attempt_only:
        health["attempt_only"] = True
    return health


def _codex_deadline_after_model_response(result: dict) -> bool:
    """True only for a Codex call OUR deadline ended after the launcher verified a model response (structural flag
    set by `_execute_codex_with_sandbox`; transcript prose never decides it)."""
    header = str(result.get("error") or "").partition("\n")[0]
    return (result.get("provider") == "codex" and result.get("ok") is not True
            and result.get("model_response_verified") is True
            and header.startswith("codex exec timed out after") and len(header) < 200)


def _glm_contextual_429(stderr: str) -> bool:
    return any(re.search(r"\b429\b", line) and
               re.search(r"rate.limit|too many requests|usage limit|quota", line, re.I)
               for line in stderr.splitlines())


# Anchored at the start of the result (after a prefix of at most 80 characters containing no "["), so text
# echoed after a "[" cannot match; this narrows the pattern but cannot prove who wrote the text.
_GLM_ACCOUNT_LIMIT = re.compile(
    r"\A[^\[]{0,80}\[1310\]\[[^\]]*?limit exhausted[^\]]*?reset at (\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}(?::\d{2})?)\]", re.I)
# The provider's zone for the stamp is INFERRED, not stated: the request id in the same message embeds the server
# clock, and two captures on 2026-12-15 were within a second of exactly eight hours ahead of UTC.
_GLM_SERVER_ZONE = timezone(timedelta(hours=8))
# A reset that is already past while the provider still reports the limit means the inference is wrong (or the
# clocks differ). The helper then returns this marker instead of a stamp, and the outcome classifier waits an
# hour (`_GLM_STALE_RESET_WAIT`, marked as an assumed retry, not as a provider-stated reset) instead of
# re-probing at the 15-minute rate-limit cadence.
_GLM_RESET_PASSED = "reset already passed"
_GLM_STALE_RESET_WAIT = timedelta(hours=1)


def _glm_account_limit_reset(text, now: Optional[datetime] = None) -> Optional[str]:
    """When z.ai's account-level (weekly or monthly) limit resets, as a host wall-clock stamp, else None;
    `_GLM_RESET_PASSED` when the message is the provider's limit message but its stamp is not in the future.

    Only a launcher result that reports `is_error` with an integer `api_error_status` of 429 reaches this, and
    only a result that starts, after a prefix of at most 80 characters containing no `[`, with the `[1310]`
    error code and wording counts: any other 429 text keeps the short rate-limit retry. Nothing here proves
    who wrote the text. The stamp is read in the provider's zone (an inference, see above) and rounded up to
    the next whole minute (the shared parser drops seconds, and a probe a few seconds early would meet the
    same message and re-park). A stamp that is not in the future (judged before rounding) cannot be believed, because the
    provider has just reported the limit: that is returned as `_GLM_RESET_PASSED`, which the caller turns into an
    assumed wait of `_GLM_STALE_RESET_WAIT`, so when the real reset is later than the inferred one, probes after
    the inferred time are an hour apart until it, not 15 minutes apart. If the real reset is earlier, the pool
    reopens late. A future stamp feeds the same "try again at" parser as Codex's usage limit, which caps
    the wait at seven days."""
    match = _GLM_ACCOUNT_LIMIT.search(text[:1000]) if isinstance(text, str) else None
    if not match:
        return None
    try:
        reset = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S" if match[1].count(":") == 2 else "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    try:
        reset = reset.replace(tzinfo=_GLM_SERVER_ZONE).astimezone(timezone.utc)
        if reset <= (now or datetime.now(timezone.utc)).astimezone(timezone.utc):
            return _GLM_RESET_PASSED
        if reset.second or reset.microsecond:
            reset = reset.replace(second=0, microsecond=0) + timedelta(minutes=1)
        # The shared parser reads the stamp with the host offset in force when it runs, so write it with the
        # offset in force now (not the one at the reset time). A clock change between this call and the parser's
        # own read could still shift the wait by an hour; the two reads are microseconds apart.
        return reset.astimezone(datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d %H:%M")
    except OverflowError:
        return None     # a stamp at the edge of the calendar is not a usable reset: keep the short retry


def provider_allows_dispatch(provider: str, *, now: Optional[datetime] = None,
                             launch_timeout: Optional[float] = None) -> dict:
    """Read health; launch admission atomically reserves one provider attempt."""
    # Flash is a distinct execution route sharing the GLM account/quota.
    # Use the existing reservation for both; independent keys would allow
    # overlapping launches and bypass the other route's quota cooldown.
    provider = "glm" if provider == "glm-flash" else provider
    from core.database import RoutingDecision, get_db_session
    from sqlalchemy import text
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    health = {"state": "unknown", "retry_after": None, "reason": "no recorded outcome; initial attempt permitted"}
    outcome_id = None
    try:
        with get_db_session() as db:
            if launch_timeout is not None:
                # Serialize even an empty history, before reading admission.
                if db.get_bind().dialect.name == "sqlite":
                    db.execute(text("BEGIN IMMEDIATE"))
                elif db.get_bind().dialect.name == "postgresql":
                    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:scope))"),
                               {"scope": "provider_outcome:" + provider})
                else:
                    raise ValueError("unsupported admission database")
            row = db.query(RoutingDecision).filter_by(
                executor=provider, task_class="provider_outcome",
            ).order_by(RoutingDecision.created_at.desc(), RoutingDecision.id.desc()).first()
            allowed = row is None
            if row is not None:
                health = json.loads(row.escalation_reason)["provider_health"]
                state, retry = health["state"], health["retry_after"]
                if not isinstance(health["reason"], str) or type(health["retry_after_assumed"]) is not bool:
                    raise ValueError("incomplete stored provider health")
                reset = datetime.fromisoformat(retry) if retry else None
                if (state not in {"launching", "ok", "unknown", "quota_exhausted", "auth_failed", "rate_limited", "unreachable"}
                        or (reset is not None and reset.tzinfo is None)):
                    raise ValueError("invalid stored provider health")
                allowed = state == "ok" or (state != "unknown" and reset is not None and now >= reset)
                if state == "launching":
                    launched_at = datetime.fromisoformat(health["launched_at"])
                    if launched_at.tzinfo is None or reset is None or reset <= launched_at:
                        raise ValueError("invalid launch marker")
                    health = {**health, "state": "unknown", "reason": "launch outcome not recorded"}
            if allowed and launch_timeout is not None:
                outcome_id = str(uuid.uuid4())
                launch_health = {"state": "launching", "launched_at": now.isoformat(),
                    "retry_after": (now + timedelta(seconds=launch_timeout, minutes=15)).isoformat(),
                    "reason": "launch outcome not recorded", "retry_after_assumed": False}
                # Preserve latest-row ordering even within one clock tick.
                created_at = max(now.replace(tzinfo=None), row.created_at + timedelta(microseconds=1)) if row else now.replace(tzinfo=None)
                db.add(RoutingDecision(id=outcome_id, task_class="provider_outcome",
                    host_id=socket.gethostname(), executor=provider, status="launching",
                    created_at=created_at, escalation_reason=json.dumps({"provider_health": launch_health})))
    except Exception:
        health = {"state": "unknown", "retry_after": None,
                  "reason": "latest outcome unreadable or unparseable; launch intent not committed"}
        allowed = False
    return {**health, "provider": provider, "allowed": allowed,
            **({"outcome_id": outcome_id} if allowed and outcome_id else {}),
            "reason": f"provider {provider}: {health['state']}: {health['reason']}"}


def record_operator_provider_override(provider: str, reason: str, *, requested_by: str,
                                      token_id: Optional[str] = None) -> dict:
    """Record operator-observed evidence, never a synthetic capacity probe.

    Serialize with admission so this append has an unambiguous position in
    provider history. Existing in-flight launch outcomes retain their rows.
    """
    from core.database import RoutingDecision, get_db_session
    from sqlalchemy import text
    if not _resolve_paid_provider(None, explicit_provider=provider).get("provider"):
        raise ValueError("unknown provider")
    provider = "glm" if provider == "glm-flash" else provider
    if not reason.strip() or not requested_by.strip():
        raise ValueError("reason and requesting identity are required")
    health = {"state": "ok", "retry_after": None, "retry_after_assumed": False,
              "reason": "operator-authorized override: " + reason.strip()}
    decision_id = str(uuid.uuid4())
    with get_db_session() as db:
        dialect = db.get_bind().dialect.name
        if dialect == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        elif dialect == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:scope))"),
                       {"scope": "provider_outcome:" + provider})
        else:
            raise ValueError("unsupported admission database")
        previous = db.query(RoutingDecision).filter_by(executor=provider, task_class="provider_outcome").order_by(
            RoutingDecision.created_at.desc(), RoutingDecision.id.desc()).first()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        stamp = max(now, previous.created_at + timedelta(microseconds=1)) if previous else now
        db.add(RoutingDecision(id=decision_id, task_class="provider_outcome", executor=provider,
            host_id=socket.gethostname(), status="complete", created_at=stamp,
            escalation_reason=json.dumps({"provider_health": health, "requested_by": requested_by,
                                          "api_token_id": token_id, "action": "operator_override"})))
    return {**health, "provider": provider, "allowed": True, "decision_id": decision_id,
            "requested_by": requested_by}


def _record_provider_outcome(result: dict, outcome_id: str) -> Optional[str]:
    """Finalize the launch marker; GLM host-local failures remain attempt-only."""
    from core.database import RoutingDecision, get_db_session
    health = _provider_outcome(result)
    attempt_only = health.pop("attempt_only", False)
    try:
        with get_db_session() as db:
            row = db.query(RoutingDecision).filter_by(id=outcome_id, task_class="provider_outcome").one()
            health["launched_at"] = json.loads(row.escalation_reason)["provider_health"]["launched_at"]
            row.status = "complete" if health["state"] == "ok" else "failed"
            if attempt_only or result.get("provider") in {"glm", "claude"} and health["state"] not in {
                    "ok", "quota_exhausted", "rate_limited", "auth_failed"}:
                health["retry_after"] = None
                row.task_class = "provider_attempt"
                row.escalation_reason = json.dumps({"attempt_outcome": health,
                                                    "error_code": result.get("error_code")})
            else:
                row.escalation_reason = json.dumps({"provider_health": health})
        return outcome_id
    except Exception:
        import logging
        logging.getLogger(__name__).exception("provider outcome update failed; launch marker retained: %s", outcome_id)


class RoutingConfigError(RuntimeError):
    """A registry file the router depends on is missing/malformed. Raised
    deliberately (P9 fault test: "stale inventory") rather than letting a
    raw YAML parser exception surface as an unhandled 500 — a config
    problem should fail as a clear, catchable error, not a stack trace."""


def _load_yaml(name: str) -> dict:
    path = _CONFIG_DIR / f"{name}.yaml"
    if not path.exists():
        return {}
    try:
        with path.open() as f:
            return yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        raise RoutingConfigError(f"config/{name}.yaml is malformed: {e}") from e


def host_static_state(host: dict) -> dict:
    """Return the governed, non-live worker state for one host.

    `verified` is a compatibility input through Stage 8 only. It represents
    identity, never worker enablement, and a host with neither identity key
    fails closed.
    """
    worker = host.get("worker") or {}
    identity_verified = host.get("identity_verified")
    if identity_verified is None and "identity_verified" not in host:
        identity_verified = host.get("verified", False)
    return {
        "identity_verified": bool(identity_verified),
        "worker_enabled": bool(worker.get("enabled")),
        "transport": worker.get("transport"),
        "qualified_executors": worker.get("qualified_executors") or [],
    }


def host_reachable(host: dict, live_hostname: str) -> tuple[bool, str]:
    """Shared with `scripts/agent`, which imports this function directly
    rather than maintaining its own copy — a second, slightly-different
    reachability rule would itself be the kind of duplicate authority the
    routing contract forbids.

    Identity confirmation and worker qualification are independent hard
    gates checked before live reachability. Legacy `verified` is accepted as
    identity evidence only; it never enables a worker.

    Stage 5: this is now only the *static* half of reachability — no TCP
    probe. Live liveness comes from `eligible_hosts()` actually calling
    `estate_worker_client.worker_health()`, which proves a real attested
    worker answered, not just that port 22 accepted a connection (a signal
    that never told this module anything about the worker itself, only
    that sshd was up). Kept as a plain function (not folded into
    `eligible_hosts`) because `scripts/agent` imports it directly for its
    own static-gate display."""
    state = host_static_state(host)
    if not state["identity_verified"]:
        return False, f"{host['id']} identity not verified"
    if not state["worker_enabled"]:
        return False, f"{host['id']} identity verified; worker not enabled (worker qualification pending)"
    if host.get("hostname") == live_hostname:
        return True, "this host"
    if not host.get("tailscale"):
        return False, f"{host['id']!r} is not a tailnet member"
    return True, "tailnet member; live health checked separately"


_HOST_LOCAL_ROOT_VAR_RE = re.compile(r"\$\{(\w+)\}")


def resolve_repo_path(repo_id: str) -> Optional[str]:
    """Resolve a repo id on THIS host, refusing a path outside the deployment when isolation is required."""
    from src import deployment_isolation
    path = _resolve_repo_path_unconfined(repo_id)
    if path is not None and not deployment_isolation.path_allowed(path):
        import logging
        logging.getLogger(__name__).warning("Isolation refused repo %r: resolves outside this deployment", repo_id)
        return None
    return path


def _resolve_repo_path_unconfined(repo_id: str) -> Optional[str]:
    """Resolve a `config/repositories.yaml` repo id to a real, existing
    filesystem path on THIS host, using the same `${ROOT_VAR}/...`
    template + `~/.aoteru/config.local.json` root-var convention
    `scripts/agent`'s `_resolve_repos`/`_resolve_path` already use —
    reused here (not re-derived) so a paid-escalation task grounded in a
    specific repo (docs/aoteru-final-convergence-activation.agent-
    task.md item 4: 'a task that cannot read its repo is a failed
    qualification') actually gets pointed at that repo's real directory
    instead of an empty scratch dir. Returns None if the repo id is
    unknown, its root var isn't set on this host, or the resolved path
    doesn't exist — never guesses."""
    registry = _load_yaml("repositories")
    entry = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if entry is None:
        return None
    template = entry.get("path")
    if not template:
        return None
    match = _HOST_LOCAL_ROOT_VAR_RE.search(template)
    if not match:
        return template if Path(template).exists() else None
    var = match.group(1)
    host_local_path = Path.home() / ".aoteru" / "config.local.json"
    try:
        host_local = json.loads(host_local_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    root = host_local.get(var)
    if not root:
        return None
    suffix = template[match.end():].lstrip("/\\")
    resolved = str(Path(root) / Path(suffix))
    return resolved if Path(resolved).exists() else None


def current_host_id() -> Optional[str]:
    """The `config/estate.yaml` host id matching the hostname this process
    is actually running on, or None if this host isn't registered at all.
    Shared identity lookup (Workstream B: the HTTP park/heartbeat/release
    surface needs the same "which host is this" resolution `scripts/agent`
    already does for its CLI subcommands, via a different code path since
    that script isn't an importable module) — kept here rather than
    duplicated at the route, for the same reason `host_reachable` already
    is."""
    estate = _load_yaml("estate")
    live_hostname = socket.gethostname()
    for host in estate.get("hosts", []):
        if host.get("hostname") == live_hostname:
            return host["id"]
    return None


def eligible_hosts(repo_id: Optional[str] = None) -> list[dict]:
    """Hard host-eligibility filter (contract's "Eligibility and scoring").
    The interface role is never a candidate (invariant 9: "The
    laptop/interface is the human control surface, not a normal execution
    worker"). If `repo_id` is given, a host also becomes ineligible when a
    *different* host already holds an active ParkLease for that repo —
    routing never widens write authority (invariant 10).

    Stage 5: a host that passes the static gates still isn't eligible
    unless a real worker actually answers `health` right now — the TCP-22
    probe `host_reachable` used to do told this module nothing about the
    worker itself, only that sshd was up. `worker_health` is TTL-cached
    (`estate_worker_client`), so calling this repeatedly in one request
    doesn't re-dispatch a subprocess/SSH round trip every time."""
    estate = _load_yaml("estate")
    live_hostname = socket.gethostname()
    out = []
    for host in estate.get("hosts", []):
        if host.get("role") not in ("lab", "home"):
            continue
        state = host_static_state(host)
        reachable, reason = host_reachable(host, live_hostname)
        healthy = None
        if reachable:
            from src.estate_worker_client import WorkerTransportError, worker_health
            try:
                worker_health(host["id"])
                healthy = True
            except WorkerTransportError as exc:
                healthy = False
                reachable = False
                reason = f"worker unreachable: {exc.code}: {exc}"
        entry = {
            "host_id": host["id"],
            "role": host.get("role"),
            "identity_verified": state["identity_verified"],
            "worker_enabled": state["worker_enabled"],
            "qualified_executors": state["qualified_executors"],
            "reachable": reachable,
            "healthy": healthy,
            "eligible": reachable,
            "reason": reason,
        }
        if reachable and repo_id:
            from src.estate_worker_client import WorkerTransportError, worker_repo_probe
            # A host that is healthy and model-capable is still not a
            # repo-aware candidate unless the repo actually resolves
            # *there* -- a config binding or the control-plane's own
            # checkout having the repo is not evidence that this
            # particular worker host does (Stage 5 review finding: repo
            # locality was missing from host selection entirely).
            try:
                probe = worker_repo_probe(host["id"], repo_id)
            except WorkerTransportError as exc:
                entry["eligible"] = False
                entry["reason"] = f"repo {repo_id!r} probe failed on {host['id']!r}: {exc.code}: {exc}"
            else:
                if not probe.get("resolved"):
                    entry["eligible"] = False
                    entry["reason"] = f"repo {repo_id!r} does not resolve on {host['id']!r}"

        if entry["eligible"] and reachable and repo_id:
            from core.database import ParkLease, get_db_session
            from src.park_lease_ops import lease_authority_state
            with get_db_session() as db:
                conflicting = db.query(ParkLease).filter(
                    ParkLease.repo_id == repo_id,
                    ParkLease.status.in_(("active", "preparing")),
                    ParkLease.host_id != host["id"],
                ).first()
                # S6.4: only `lease_authority_state` decides whether another
                # host's lease (or `preparing` reservation) may be ignored.
                # Heartbeat age alone never does: a stale lease protected by
                # an unresolved execution still blocks, and a reservation is
                # never reclaimable by age (S6.9). Read-only; reclaiming the
                # row still happens only through the explicit park path.
                if conflicting is not None and lease_authority_state(db, conflicting)["reclaimable"]:
                    conflicting = None
                conflicting_host = conflicting.host_id if conflicting is not None else None
            if conflicting_host is not None:
                entry["eligible"] = False
                entry["reason"] = f"repo {repo_id!r} is parked on {conflicting_host!r}, not here"
        out.append(entry)
    return out


_STALE_ACTIVE_SESSION_SECONDS = 300


def reconcile_stale_sessions(db, LogicalSession) -> int:
    """Sweep any `logical_sessions` row still `active` with no
    `claude_session_id` recorded past a bounded staleness window to
    `failed` (P5, Laptop Claude routing skill's session-mapping rule;
    core.database.LogicalSession's docstring covers the write-time half
    of this invariant). Centralized here — same reason `host_reachable`
    lives in this module rather than in `scripts/agent` — so `agent claude
    where` (local CLI) and `/api/estate/sessions` (HTTP, this module) read
    one reconciliation rule, not two that could drift apart."""
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=_STALE_ACTIVE_SESSION_SECONDS)
    stale = db.query(LogicalSession).filter(
        LogicalSession.status == "active",
        LogicalSession.claude_session_id.is_(None),
        LogicalSession.created_at < cutoff,
    ).all()
    for row in stale:
        row.status = "failed"
        row.last_result = json.dumps({
            "reconciled": True,
            "reason": "stale active session with no claude_session_id recorded within "
                      f"{_STALE_ACTIVE_SESSION_SECONDS}s — launch never confirmed",
        })
    return len(stale)


def active_logical_sessions() -> list[dict]:
    """Estate-wide active `LogicalSession` view — the laptop `where` mode
    (execution contract's "Laptop Claude routing skill — required UX").
    The checkout-free laptop client (companion/laptop_client/aoteru.py)
    has no local `core.database` to query directly, so this is also the
    body of `GET /api/estate/sessions` (routes/estate_routing_routes.py);
    `scripts/agent`'s `agent claude where` reads the same rows locally."""
    from core.database import LogicalSession, get_db_session
    with get_db_session() as db:
        reconcile_stale_sessions(db, LogicalSession)
        rows = db.query(LogicalSession).filter(LogicalSession.status == "active").all()
        return [{
            "id": r.id, "host_id": r.host_id, "repo_id": r.repo_id, "engine": r.engine,
            "claude_session_id": r.claude_session_id, "last_result": r.last_result,
        } for r in rows]


_OLLAMA_BASE = "http://127.0.0.1:11434"


def _ollama_model_live(model: str, timeout: float = 3.0) -> tuple[bool, str]:
    """Bounded live check against the local Ollama registry (P9 fault
    test: "model/runtime failure"). A static `binding` in
    config/models.yaml is evidence the model was benchmarked once, not
    evidence it is loadable right now — Ollama could be stopped, or the
    model could have been removed since. Only applies to local/Ollama-
    style bindings; a future paid-provider binding would need its own
    liveness check rather than reusing this one blindly."""
    import httpx
    try:
        resp = httpx.get(f"{_OLLAMA_BASE}/api/tags", timeout=timeout)
        resp.raise_for_status()
    except (httpx.HTTPError, OSError) as e:
        return False, f"Ollama unreachable at {_OLLAMA_BASE}: {e}"
    names = {m.get("name") for m in resp.json().get("models", [])}
    if model in names:
        return True, "live"
    return False, f"configured as {model!r} in config/models.yaml but not currently listed by Ollama"


_EXPERIMENT_RESERVATION_PATH = Path.home() / ".aoteru" / "experiment_reservation.json"


def experiment_priority_active() -> tuple[bool, str]:
    """P12.4: robotics experiments outrank background Aoteru model use
    (boundary 5). Two independent signals, either is sufficient — an
    explicit host-local reservation file the operator/experiment tooling
    sets (`~/.aoteru/experiment_reservation.json`, never committed, same
    host-local convention as `~/.aoteru/config.local.json`), or live
    measured evidence: a non-Ollama process already holding significant
    GPU memory on this shared RTX 3080. Prefers this simple signal pair
    over a scheduler redesign — no existing host-load/reservation
    mechanism was found in a targeted search of src/ and core/ before
    this was added."""
    if _EXPERIMENT_RESERVATION_PATH.exists():
        try:
            import json
            data = json.loads(_EXPERIMENT_RESERVATION_PATH.read_text())
        except Exception:
            data = {}
        if data.get("active"):
            return True, data.get("reason") or "experiment_reservation.json: active"

    import subprocess
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception:
        return False, "no reservation; nvidia-smi unavailable for live GPU load check"
    if proc.returncode == 0:
        for line in proc.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 3:
                continue
            pid, name, mem = parts[0], parts[1], parts[2]
            if "ollama" in name.lower():
                continue
            try:
                mem_mib = float(mem)
            except ValueError:
                continue
            if mem_mib >= 500:
                return True, f"live GPU load: non-ollama process {name!r} (pid {pid}) using {mem_mib:.0f}MiB"
    return False, "no reservation; no significant non-ollama GPU load"


def host_gpu_admission_config(host_id: Optional[str]) -> Optional[dict]:
    """``worker.gpu_admission`` for ``host_id`` in config/estate.yaml, or None when the host has none
    (a host without the block is never subject to GPU admission; see src/gpu_admission.py)."""
    if not host_id:
        return None
    for host in _load_yaml("estate").get("hosts", []):
        if host.get("id") == host_id:
            cfg = (host.get("worker") or {}).get("gpu_admission")
            return cfg if isinstance(cfg, dict) else None
    return None


def gpu_admission_for_host(host_id: str) -> dict:
    """Classify household GPU contention on ``host_id`` from its (TTL-cached) worker health. Never raises for a
    transport problem: an unreadable host is ``unknown``, which does not withhold work."""
    from src import gpu_admission
    from src.estate_worker_client import WorkerTransportError, worker_health

    cfg = host_gpu_admission_config(host_id)
    if cfg is None or cfg.get("enabled") is False:
        return {"state": "disabled", "reason": "GPU admission is not configured for this host"}
    try:
        health = worker_health(host_id)
    except WorkerTransportError as exc:
        return {"state": "unknown", "reason": f"worker unreachable: {exc.code}: {exc}"}
    return gpu_admission.classify_gpu_load(
        health.get("gpu_load"), in_flight=health.get("in_flight"), config=cfg,
    )


def resolve_alias(alias: str, host_id: Optional[str] = None) -> dict:
    """WHAT half: resolve a capability alias to a concrete model from
    config/models.yaml's evidence-backed bindings. Never a hardcoded brand
    in this function — an unbound alias fails truthfully rather than
    guessing a model.

    `host_id=None` keeps the pre-Stage-5 legacy behaviour (liveness
    checked against this backend's own Ollama via `_ollama_model_live`) —
    used only by callers not yet migrated to per-host resolution
    (Stage 9 removes this mode once none remain). `host_id` given: a bound
    alias is checked live against *that host's* worker inventory instead —
    a config binding is not proof the model is actually loadable on the
    host a route actually selected, and lab's own Ollama liveness says
    nothing true about a different host (D5 in the implementation plan).

    P12.4: an alias tagged `gpu_priority: yield_to_experiment` in
    config/models.yaml fails truthfully (not silently) while an
    experiment is reserved/active on the checked host — heavy background
    inference must not contend with a live robotics experiment for a
    shared GPU. Aliases without that tag are unaffected either way."""
    models = _load_yaml("models")
    entry = next((c for c in models.get("capabilities", []) if c["alias"] == alias), None)
    if entry is None:
        return {"alias": alias, "resolved": False, "reason": f"unknown alias {alias!r}"}
    binding = entry.get("binding")
    if host_id is not None:
        # Stage 7: qualification is checked FIRST (so an unqualified host
        # always reports "not qualified on"), then the EFFECTIVE binding --
        # the per-host override, else the default -- before the unbound
        # check, so a host override can qualify a null-default alias.
        host_entry = (entry.get("qualified_hosts") or {}).get(host_id)
        if not isinstance(host_entry, dict) or not str(host_entry.get("evidence") or "").strip():
            return {"alias": alias, "resolved": False, "reason": f"alias {alias} not qualified on {host_id}"}
        if host_entry.get("binding"):
            binding = host_entry["binding"]
    if binding is None:
        return {
            "alias": alias, "resolved": False,
            "reason": "no evidence-backed binding yet — see config/models.yaml",
        }

    if host_id is None:
        if entry.get("gpu_priority") == "yield_to_experiment":
            active, reason = experiment_priority_active()
            if active:
                return {
                    "alias": alias, "resolved": False, "concrete_model": binding,
                    "reason": f"withheld — experiment priority active ({reason})",
                }
        live, live_reason = _ollama_model_live(binding)
        if not live:
            return {
                "alias": alias, "resolved": False, "concrete_model": binding,
                "reason": f"bound but not currently live: {live_reason}",
            }
        return {"alias": alias, "resolved": True, "concrete_model": binding, "evidence": entry.get("evidence")}

    # Stage 7: per-host qualification. A host absent from qualified_hosts
    # (or no qualified_hosts at all) is qualified nowhere -- fail closed,
    # even if the model happens to be present in that host's inventory.
    qualified = entry.get("qualified_hosts") or {}
    host_entry = qualified.get(host_id)
    if not isinstance(host_entry, dict) or not str(host_entry.get("evidence") or "").strip():
        # Stage 7: qualification IS host evidence -- a host entry without
        # its own non-empty evidence qualifies nothing (Stage 7 finding 1).
        return {"alias": alias, "resolved": False, "reason": f"alias {alias} not qualified on {host_id}"}
    binding = host_entry.get("binding") or binding

    from src.estate_worker_client import WorkerTransportError, worker_health, worker_inventory
    try:
        inventory = worker_inventory(host_id, [binding])
    except WorkerTransportError as exc:
        return {
            "alias": alias, "resolved": False, "concrete_model": binding,
            "reason": f"worker unreachable: {exc.code}: {exc}",
        }
    live_models = {m.get("name") for m in inventory.get("models") or []}
    if binding not in live_models:
        return {
            "alias": alias, "resolved": False, "concrete_model": binding,
            "reason": f"bound but not currently live on {host_id!r}: not listed by that host's Ollama",
        }
    # Household GPU contention is an admission refusal, decided up front and named as such. It is never a
    # model verdict, and it never moves the work to another host: that stays the placement rules' decision.
    admission = gpu_admission_for_host(host_id)
    if admission["state"] == "busy":
        return {
            "alias": alias, "resolved": False, "concrete_model": binding,
            "reason": f"withheld \u2014 {admission['reason']}", "gpu_admission": admission,
        }
    if entry.get("gpu_priority") == "yield_to_experiment":
        try:
            health = worker_health(host_id)
        except WorkerTransportError as exc:
            return {
                "alias": alias, "resolved": False, "concrete_model": binding,
                "reason": f"worker unreachable: {exc.code}: {exc}",
            }
        gpu_yield = health.get("gpu_yield") or {}
        if gpu_yield.get("active"):
            return {
                "alias": alias, "resolved": False, "concrete_model": binding,
                "reason": f"withheld — experiment priority active ({gpu_yield.get('reason')})",
            }
    resolved = {"alias": alias, "resolved": True, "concrete_model": binding, "evidence": host_entry["evidence"]}
    if admission["state"] != "disabled":
        resolved["gpu_admission"] = admission  # "free" or "unknown": reported, never silently assumed
    return resolved


RESERVED_TASK_CLASSES = frozenset({"owner_decision", "checklist_tick", "lazyusage_learning", "lazyusage_advisor_review"})


def _record_decision(task: dict, *, host_id, executor, model_alias, concrete_model, status) -> str:
    """Telemetry is a side effect of routing, not the routing decision
    itself (P9 fault test: "partial result handling") — a caller who
    successfully got a route back must not lose that answer just because
    the telemetry write failed (DB unavailable, disk full, a threading/
    pooling quirk under a test's in-memory SQLite). Logged, not silently
    swallowed: a caller that actually needs to know telemetry didn't
    persist can check for the `decision-unrecorded-` id prefix.

    `nondelegation_reason` is re-validated here, not trusted from the
    caller — `delegation_preflight`'s own validation only guards its own
    `/api/estate/preflight` entry point; a caller reaching this function
    through `resolve_route`/`run_task` (`/api/estate/route`,
    `/api/estate/run`) directly must not be able to stamp an unvalidated
    or junk reason onto telemetry and have it read as a legitimate
    controller retention (task's completion gate #5: the reason must be
    genuine, not merely present)."""
    from core.database import RoutingDecision, get_db_session
    from src.delegation_preflight import _valid_nondelegation_reason
    raw_reason = task.get("nondelegation_reason")
    nondelegation_reason = raw_reason.strip() if _valid_nondelegation_reason(raw_reason) else None
    decision_id = str(uuid.uuid4())
    task_class = task.get("task_class") or "unclassified"
    if task_class in RESERVED_TASK_CLASSES:
        task_class = "unclassified"          # owner-scoped records are written only by their own modules
    try:
        with get_db_session() as db:
            db.add(RoutingDecision(
                id=decision_id,
                task_class=task_class,
                complexity=task.get("complexity"),
                consequence=task.get("consequence"),
                host_id=host_id or "none",
                executor=executor,
                model_alias=model_alias,
                concrete_model=concrete_model,
                nondelegation_reason=nondelegation_reason,
                recommended_route=task.get("recommended_route"),
                actual_route=task.get("actual_route"),
                status=status,
            ))
    except Exception:
        import logging
        logging.getLogger(__name__).exception("routing_decisions write failed; route result is unaffected")
        return f"decision-unrecorded-{decision_id}"
    return decision_id


_UNVERIFIABLE_BUDGET_FIELDS = (
    "max_worker_calls", "max_paid_calls", "max_frontier_calls",
    "max_context_tokens", "latency_priority",
)


def _select_host(eligible: list[dict], capabilities: list[str], *, paid_provider: Optional[str] = None) -> tuple[Optional[dict], list[dict], str]:
    """Stage 5's host+model selection (plan §E, Stage 5, replacing the old
    `host = eligible[0]`). `eligible` is already in `config/estate.yaml`
    order (`eligible_hosts()` preserves file order), so "first host that
    qualifies" here is a real, auditable priority, not an accident of
    dict iteration.

    No capabilities requested: the first eligible host, `deterministic`
    (nothing executes, so no per-host alias resolution is meaningful).

    Otherwise, in order:
    1. the first host with `local` in its qualified executors where every
       requested alias actually resolves *on that host* (model present,
       gpu_yield clear) — real per-host truth, not lab's own Ollama used
       as a proxy for every host (D5);
    2. the first host with the requested paid provider qualified and a live,
       worker-attested provider readiness result — a paid-escalation candidate, decided by
       the caller opting in later, not automatic;
    3. failing both, the first eligible host with `needs_escalation` — the
       paid lane then fails `executor_unavailable` truthfully rather than
       this function inventing a placement.

    Returns `(host, capability_resolutions, executor)`. With no host for an
    explicit GLM request, the third value is the readiness error code instead.
    `resolve_route` decides the final recorded status (a `local` candidate can still be downgraded to
    `needs_escalation` by a quality-floor/context failure `resolve_alias`
    itself can't see)."""
    if not capabilities:
        return eligible[0], [], "deterministic"

    for host in eligible:
        if "local" not in (host.get("qualified_executors") or []):
            continue
        resolutions = [resolve_alias(alias, host["host_id"]) for alias in capabilities]
        if all(r.get("resolved") for r in resolutions):
            return host, resolutions, "local"

    # No host resolved every alias locally — capability_resolutions for
    # the response/telemetry come from the first eligible host, matching
    # the single-host messaging this replaced (still real evidence, just
    # not necessarily every candidate's).
    from src.estate_worker_client import WorkerTransportError, worker_health
    provider_qualified = False
    worker_reached = False
    worker_error = None
    for host in eligible:
        provider = paid_provider or "codex"
        if provider not in (host.get("qualified_executors") or []):
            continue
        provider_qualified = True
        try:
            health = worker_health(host["host_id"])
        except WorkerTransportError as exc:
            worker_error = worker_error or exc.code
            continue
        worker_reached = True
        if (health.get(provider) or {}).get("available"):
            # capability_resolutions must describe *this* host, not
            # whichever host happened to be eligible[0] -- a route whose
            # route.host is this host must never carry alias/capability
            # evidence evaluated against a different one (Stage 5 review
            # finding).
            resolutions = [resolve_alias(alias, host["host_id"]) for alias in capabilities]
            return host, resolutions, "none"

    if paid_provider in {"glm", "glm-flash"} and provider_qualified:
        return None, [], "provider_unavailable" if worker_reached else (worker_error or "worker_unreachable")

    # No host resolved every alias locally and no codex-qualified host is
    # healthy either -- capability_resolutions for the response/telemetry
    # come from the first eligible host, matching the single-host
    # messaging this replaced (still real evidence, just not necessarily
    # every candidate's, and consistent with the eligible[0] this function
    # is about to return).
    fallback_resolutions = [resolve_alias(alias, eligible[0]["host_id"]) for alias in capabilities]
    return eligible[0], fallback_resolutions, "none"


def resolve_route(task: dict, *, record_decision: bool = True) -> dict:
    """The routing API: canonical task envelope in, route out (docs/
    aoteru-model-host-routing-contract.md's "Canonical task envelope" /
    acceptance criterion #1). Resolves host before model (invariant 2).
    Records the decision to `routing_decisions` regardless of outcome —
    even a failed/blocked resolution is telemetry.

    `record_decision=False` is reserved for delegation preflight, which
    inspects a prospective route without creating a duplicate unit row;
    the later `run_task` dispatch records the actual recommendation and
    outcome. Controller-retained preflight units are recorded directly by
    the preflight module because no worker dispatch follows them.

    Recognizes, beyond `task_class`/`repo`/`requirements.capabilities`:

    - `placement.requested_host`: an explicit non-"auto" value narrows
      eligibility to that host and fails truthfully (not a silent
      fallback to whatever else is eligible) if it isn't eligible —
      silently substituting a different host would violate the caller's
      explicit constraint.
    - `requirements.capabilities` (plural): *every* requested alias must
      resolve, not just the first — a task needing two capabilities where
      only one is bound is not actually routable.
    - `requirements.context_tokens`: checked against the resolved model's
      *known* context window (`src.model_context.get_context_length_known`
      — same "known vs fallback" distinction that module already draws)
      when a local alias is resolved; an unknown window is reported as
      unverified, never silently assumed adequate.
    - `routing.quality_floor`: config/models.yaml carries no numeric
      quality score (P7's evidence is single-prompt prose, not a
      benchmarked floor) — an explicit floor request always fails
      truthfully as unverifiable rather than fabricating a pass.
    - `budget.*`: no call/quota accounting exists yet in this lab-first
      slice; any budget field present is reported back under
      `unverified_constraints` rather than silently ignored, so a caller
      can see plainly that it wasn't actually enforced.

    Everything else in the contract's full envelope schema is accepted
    and ignored rather than rejected, so callers can send the real
    envelope now without this module needing to understand every field.
    """
    explicit_provider = (task.get("routing") or {}).get("paid_provider")
    if explicit_provider is not None:
        choice = _resolve_paid_provider(None, explicit_provider=explicit_provider)
        if choice.get("provider") is None:
            return {"ok": False, "executed": False, "error_code": "unknown_provider",
                    "error": choice["reason"], "reason": choice["reason"], "decision_id": None}
    repo_id = task.get("repo")
    hosts = eligible_hosts(repo_id)
    eligible = [h for h in hosts if h["eligible"]]

    requested_host = (task.get("placement") or {}).get("requested_host")
    if requested_host and requested_host != "auto":
        narrowed = [h for h in eligible if h["host_id"] == requested_host or h["role"] == requested_host]
        if not narrowed:
            decision_id = _record_decision(
                task, host_id=None, executor="none", model_alias=None,
                concrete_model=None, status="blocked",
            ) if record_decision else None
            return {
                "ok": False,
                "error": f"requested host {requested_host!r} is not eligible",
                "reason": f"requested host {requested_host!r} failed live eligibility checks",
                "verification_outcome": None,
                "escalation_reason": "worker_failed",
                "hosts_checked": hosts,
                "decision_id": decision_id,
            }
        eligible = narrowed

    if not eligible:
        decision_id = _record_decision(
            task, host_id=None, executor="none", model_alias=None,
            concrete_model=None, status="blocked",
        ) if record_decision else None
        return {
            "ok": False,
            "error": "no eligible host",
            "reason": "no lab/home worker passed the live host eligibility checks",
            "verification_outcome": None,
            "escalation_reason": "worker_failed",
            "hosts_checked": hosts,
            "decision_id": decision_id,
        }

    capabilities = (task.get("requirements") or {}).get("capabilities") or []
    host, capability_resolutions, candidate_executor = (
        _select_host(eligible, capabilities) if explicit_provider is None else
        _select_host(eligible, capabilities, paid_provider=explicit_provider))
    if host is None:
        reason = (
            f"{explicit_provider!r} launcher is unavailable on the reachable qualified workers"
            if candidate_executor == "provider_unavailable" else
            f"no qualified worker could attest {explicit_provider!r} launcher readiness: {candidate_executor}"
        )
        decision_id = _record_decision(
            task, host_id=None, executor="none", model_alias=None,
            concrete_model=None, status="blocked",
        ) if record_decision else None
        return {"ok": False, "executed": False, "error_code": candidate_executor,
                "error": reason, "reason": reason, "hosts_checked": hosts,
                "decision_id": decision_id}
    alias = capabilities[0] if capabilities else None
    alias_result = capability_resolutions[0] if capability_resolutions else {
        "resolved": False, "reason": "no capability requested",
    }
    all_resolved = bool(capability_resolutions) and all(r.get("resolved") for r in capability_resolutions)

    unverified_constraints = [
        f"budget.{field}" for field in _UNVERIFIABLE_BUDGET_FIELDS
        if (task.get("budget") or {}).get(field) is not None
    ]

    quality_floor = (task.get("routing") or {}).get("quality_floor")
    quality_floor_error = None
    if quality_floor:
        # Never fabricate a quality floor pass: config/models.yaml has no
        # benchmarked numeric quality score to check it against.
        quality_floor_error = (
            f"quality_floor {quality_floor!r} requested but no benchmarked quality "
            f"score exists in config/models.yaml to verify it against"
        )

    context_tokens = (task.get("requirements") or {}).get("context_tokens")
    context_error = None
    context_note = None
    if context_tokens and alias and alias_result.get("resolved"):
        from src.estate_worker_client import WorkerTransportError, worker_inventory
        concrete_model = alias_result["concrete_model"]
        try:
            inventory = worker_inventory(host["host_id"], [concrete_model])
            ctx = (inventory.get("context") or {}).get(concrete_model) or {}
            window, known = ctx.get("length", 0), bool(ctx.get("known"))
        except WorkerTransportError:
            window, known = 0, False
        if known and context_tokens > window:
            context_error = (
                f"requirements.context_tokens={context_tokens} exceeds "
                f"{concrete_model!r}'s known context window of {window} on {host['host_id']!r}"
            )
        elif not known:
            context_note = f"requested context_tokens={context_tokens} could not be verified (unknown context window)"

    if not capabilities:
        executor, status = "deterministic", "complete"
    elif quality_floor_error or context_error:
        executor, status = "none", "needs_escalation"
    elif candidate_executor == "local" and all_resolved:
        executor, status = "local", "complete"
    else:
        executor, status = "none", "needs_escalation"

    if executor == "none" and explicit_provider is not None and explicit_provider not in (host.get("qualified_executors") or []):
        reason = f"paid provider {explicit_provider!r} is not qualified on {host['host_id']!r}"
        decision_id = _record_decision(
            task, host_id=host["host_id"], executor="none", model_alias=None,
            concrete_model=None, status="blocked",
        ) if record_decision else None
        return {"ok": False, "executed": False, "error_code": "provider_unqualified",
                "error": reason, "reason": reason, "hosts_checked": hosts,
                "decision_id": decision_id}

    decision_id = _record_decision(
        task, host_id=host["host_id"], executor=executor, model_alias=alias,
        concrete_model=alias_result.get("concrete_model"), status=status,
    ) if record_decision else None

    if executor == "deterministic":
        route_reason = f"{host['host_id']} is eligible; no model capability was requested"
    elif executor == "local":
        route_reason = f"{host['host_id']} is eligible; all requested aliases resolve to live local models"
    else:
        unresolved = next((r.get("reason") for r in capability_resolutions if not r.get("resolved")), None)
        route_reason = f"{host['host_id']} is eligible; local capability needs escalation: {unresolved or 'constraint failed'}"

    result = {
        "ok": status != "needs_escalation",
        "route": {
            "host": host["host_id"],
            "executor": executor,
            "model_alias": alias,
            "concrete_model": alias_result.get("concrete_model"),
            "reason": route_reason,
        },
        "reason": route_reason,
        "verification_outcome": None,
        "escalation_reason": (
            "quality_floor_not_met" if quality_floor_error else
            "context_limit" if context_error else
            "insufficient_capability" if status == "needs_escalation" else None
        ),
        "hosts_checked": hosts,
        "alias_resolution": alias_result,
        "capability_resolutions": capability_resolutions,
        "decision_id": decision_id,
    }
    if quality_floor_error:
        result["quality_floor_error"] = quality_floor_error
    if context_error:
        result["context_error"] = context_error
    if context_note:
        result["context_note"] = context_note
    if executor == "none":
        choice = (_resolve_paid_provider(alias) if explicit_provider is None else
                  _resolve_paid_provider(alias, explicit_provider=explicit_provider))
        result["provider_health"] = provider_allows_dispatch(choice.get("provider"))
        result["reason"] += "; " + result["provider_health"]["reason"]
    if unverified_constraints:
        result["unverified_constraints"] = unverified_constraints
    return result


def _merge_decision_reason(previous: str, current: str) -> str:
    """Keep namespaced suffixes; incoming values win, and call is always last."""
    suffixes = {}
    pattern = r"\s*\|\s*[a-z_]+="
    for reason in (previous or "", current or ""):
        pos = 0
        while match := re.search(pattern, reason[pos:]):
            start, value_start = pos + match.start(), pos + match.end()
            try:
                _, end = json.JSONDecoder().raw_decode(reason, value_start)
            except ValueError:
                end = value_start
            following = re.search(pattern, reason[end:])
            pos = end + following.start() if following else len(reason)
            key = reason[start:value_start].strip().lstrip("|").strip()
            suffixes[key] = reason[start:pos]
    call = suffixes.pop("call=", "")
    return re.split(pattern, current or "", maxsplit=1)[0] + "".join(suffixes.values()) + call


def _call_suffix(task: dict, call: dict) -> Optional[str]:
    """Validate caller metadata and format the bounded final call namespace."""
    subject, head = task.get("subject"), task.get("head_sha")
    # Registry repo slugs and dated agent-task IDs; kinds are explicitly bounded.
    shape = r"[a-z0-9][a-z0-9._-]*:(?:pr|issue|task|work-item|decision|packet|review|commit):[A-Za-z0-9][A-Za-z0-9_-]*"
    subject = subject if type(subject) is str and len(subject) <= 160 and re.fullmatch(shape, subject, re.ASCII) else None
    head = head if type(head) is str and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", head) else None
    function = task.get("function")
    shape = r"(?:feat|fix|docs|test|ci|refactor|chore|research|ops)(?:\([a-z0-9][a-z0-9._-]{0,31}\))?"
    function = function if type(function) is str and len(function) <= 48 and re.fullmatch(shape, function, re.ASCII) else None
    call = {**call, "subject": subject, "head_sha": head, "function": function}
    suffix = " |call=" + json.dumps(call, separators=(",", ":"), ensure_ascii=True)
    return suffix if len(suffix.encode("utf-8")) <= 512 else None


def _attach_call_suffix(db, decision_id: str, suffix: str) -> None:
    """Write the call namespace last; a decision that already holds one is cloned so every call keeps its own row."""
    from core.database import RoutingDecision
    row = db.get(RoutingDecision, decision_id)
    if row is None:
        return
    if " |call=" in (row.escalation_reason or ""):
        row = RoutingDecision(**{c.name: getattr(row, c.name) for c in row.__table__.columns
                                 if c.name not in {"id", "created_at", "updated_at"}})
        row.id = str(uuid.uuid4())
        db.add(row)
    row.escalation_reason = _merge_decision_reason(row.escalation_reason, (row.escalation_reason or "").partition(" |call=")[0] + suffix)


def _record_advisory_call(decision_id: str, task: dict, result: dict) -> None:
    """Best-effort per-launch telemetry in existing rows, never launch authority."""
    from core.database import RoutingDecision, get_db_session
    launch = result.get("_advisory_launch") or {}
    call = {"v": 1,
            "started_at": launch.get("started_at"), "launched": bool(launch), "launch_id": launch.get("id")}
    with get_db_session() as db:
        if call["launch_id"] and db.query(RoutingDecision).filter(
                RoutingDecision.escalation_reason.contains('"launch_id":"' + call["launch_id"] + '"')).first():
            call.update(launched=False, started_at=None, launch_id=None)  # reused result is not another call
        suffix = _call_suffix(task, call)
        if suffix is None:
            return
        _attach_call_suffix(db, decision_id, suffix)


# Interactive advisories keep the historical 180 s bound. A lazyUsage advisory
# carries `_activation_deadline` (its activation wall-clock budget), which
# `_dispatch_read_only` already uses to clamp the call; reconnaissance cards
# that fetch many pull requests through the GitHub connector (observed
# 2026-12-12 and 2026-12-14: three cards timed out at 180 s mid-fetch) need
# longer, so those calls get a larger ceiling that the activation deadline
# still bounds. 600 s is a first estimate, to be tuned from the next run's
# evidence.
ADVISORY_TIMEOUT_SECONDS = 180.0
ACTIVATION_ADVISORY_TIMEOUT_SECONDS = 600.0


def _dispatch_advisory_call(task: dict, route: dict, provider: str = "codex") -> dict:
    timeout = (ACTIVATION_ADVISORY_TIMEOUT_SECONDS if task.get("_activation_deadline") is not None
               else ADVISORY_TIMEOUT_SECONDS)
    result = _dispatch_read_only(route["route"]["host"], provider, task, timeout=timeout)
    try:
        _record_advisory_call(route["decision_id"], task, result)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("advisory call telemetry failed; dispatch result is unaffected")
    return {key: value for key, value in result.items() if key != "_advisory_launch"}


def _update_decision_outcome(decision_id: str, *, status: str, deterministic_gate: str,
                             latency_ms: Optional[int] = None, escalation_reason: Optional[str] = None,
                             executor: Optional[str] = None, escalated: Optional[bool] = None,
                             actual_route: Optional[str] = None,
                             verification_outcome: Optional[str] = None,
                             executed_host_id: Optional[str] = None,
                             concrete_model: Optional[str] = None) -> bool:
    """Execution happens after `resolve_route()` already wrote its
    decision row — update that same row with the real outcome rather than
    writing a second telemetry row for one routed task (`RoutingDecision`
    is 'one row per routed task', not one row per stage). Same
    swallow-and-log discipline as `_record_decision`: a telemetry update
    failing must not turn an actually-successful execution into a
    reported failure. Returns True only after the row update commits; packet
    admission requires that confirmation before spending a call."""
    if decision_id.startswith("decision-unrecorded-"):
        return False  # the routing write itself already failed; nothing to update
    from core.database import RoutingDecision, get_db_session
    try:
        with get_db_session() as db:
            row = db.query(RoutingDecision).filter(RoutingDecision.id == decision_id).first()
            if row is not None:
                row.status = status
                row.deterministic_gate = deterministic_gate
                if latency_ms is not None:
                    row.latency_ms = latency_ms
                if escalation_reason is not None:
                    row.escalation_reason = _merge_decision_reason(row.escalation_reason, escalation_reason)
                if executor is not None:
                    row.executor = executor
                if escalated is not None:
                    row.escalated = escalated
                if actual_route is not None:
                    row.actual_route = actual_route
                if verification_outcome is not None:
                    row.verification_outcome = verification_outcome
                if executed_host_id is not None:
                    row.executed_host_id = executed_host_id
                if concrete_model is not None:
                    row.concrete_model = concrete_model
            else:
                return False
        return True
    except Exception:
        import logging
        logging.getLogger(__name__).exception("routing_decisions outcome update failed; execution result is unaffected")
        return False


def _retryable_local_error(exc: Exception) -> bool:
    """Classify a local-execution failure as retryable. Only transient
    transport failures (connection refused/reset, DNS hiccup, upstream
    timeout) qualify — a bad request, an auth failure, or any other
    deterministic upstream rejection would fail identically on a second
    attempt and just doubles latency for no benefit."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    text = str(exc).lower()
    return any(marker in text for marker in (
        "connection refused", "connection reset", "connection aborted",
        "timed out", "timeout", "temporarily unavailable",
    ))


def execute_local(concrete_model: str, objective: "str | list[dict]", *, timeout: float = 60.0,
                   max_retries: int = 1, think: Optional[bool] = None) -> dict:
    """WHAT actually happens once WHERE+WHAT have been resolved: the one
    provider-neutral bounded execution/result path this lab-first slice
    can run for real right now (no claude/codex binary or paid
    ModelEndpoint available — see scripts/agent's cmd_claude). Reuses
    `src.llm_core.llm_call` — the actual provider-call layer — rather than
    a second HTTP client living in this module; "provider-neutral" because
    `llm_call` already dispatches on URL shape, so a future non-Ollama
    local runtime needs no new code here. Bounded by `timeout` (llm_call's
    own `timeout` kwarg) so a hung/slow local model can't hang the caller
    indefinitely; every failure mode (timeout, connection refused,
    malformed upstream response) is caught and returned as a clean
    `{"ok": False, "error": ...}` rather than a raised exception, matching
    every other truthful-failure surface in this module.

    `objective` also accepts the OpenAI-style multimodal content list
    `llm_call`/`estimate_tokens` already understand (P12.2, docs/aoteru-
    p12-active-estate-convergence.md): `[{"type": "text", ...},
    {"type": "image_url", "image_url": {"url": "data:..."}}, ...]`. This
    was already structurally true before P12.2 — `objective` was always
    passed straight into `messages[0]["content"]` unmodified, and both
    `estimate_tokens` (src/model_context.py) and `llm_call`'s multimodal
    conversion already branch on `isinstance(content, list)` — P12.2's
    contribution is verifying and documenting that fact so callers stop
    bypassing this function for vision (see
    scripts/run_lm4_production_canary.py's `run_vision_task`, written
    before this was confirmed). Plain-string callers are unaffected.

    `max_retries` (default 1) bounds retry of transient transport
    failures only (`_retryable_local_error`: connection refused/reset,
    timeout) — free local calls, so retrying costs latency, not money.
    A deterministic upstream rejection (`HTTPException`, e.g. bad
    request/model-not-found) never retries. The paid path
    (`execute_codex`) intentionally has no retry logic at all — never
    blindly repeat a paid prompt (Workstream C invariant)."""
    from fastapi import HTTPException

    from src.llm_core import llm_call
    from src.model_context import select_bounded_context

    import time
    messages = [{"role": "user", "content": objective}]
    started = time.monotonic()
    # Bound the context request to what this actual objective needs (see
    # select_bounded_context) rather than the model's full advertised window —
    # requesting the full window regardless of prompt size is real, measured
    # LM1 evidence of production overhead/timeouts, not a hypothetical.
    num_ctx = select_bounded_context(_OLLAMA_BASE, concrete_model, messages)
    attempts = 0
    last_error: Optional[dict] = None
    while attempts <= max_retries:
        attempts += 1
        try:
            output = llm_call(_OLLAMA_BASE, concrete_model, messages, timeout=int(timeout), num_ctx=num_ctx, think=think)
        except HTTPException as e:
            # A deterministic upstream rejection (bad request, model not
            # found, etc.) — retrying would not change it.
            return {"ok": False, "error": f"{e.status_code}: {e.detail}", "retries": attempts - 1,
                    "latency_ms": int((time.monotonic() - started) * 1000)}
        except Exception as e:
            last_error = {"ok": False, "error": str(e), "retries": attempts - 1,
                           "latency_ms": int((time.monotonic() - started) * 1000)}
            if attempts <= max_retries and _retryable_local_error(e):
                continue
            return last_error
        return {"ok": True, "output": output, "retries": attempts - 1,
                "latency_ms": int((time.monotonic() - started) * 1000)}
    return last_error  # pragma: no cover — loop always returns above


def _resolve_codex_binary() -> tuple[Optional[str], str]:
    """Which `codex` binary to actually invoke (docs/aoteru-final-
    convergence-activation.agent-task.md item 4: "prefer fixing/updating
    tooling over disabling the sandbox"). The system PATH copy on this
    host (apt bubblewrap 0.6.1 + an old global npm codex-cli 0.116.0) was
    confirmed broken — `bwrap: Unknown option --argv0` — because the
    installed codex-cli predates upstream's current bubblewrap-
    compatibility path, NOT because sandboxing itself is unsafe here.
    Global npm upgrade requires root (EACCES, confirmed) and was not
    attempted with sudo/bypass. A user-local install
    (`npm install --prefix ~/.local/codex-cli @openai/codex@latest`, no
    root needed) fixed it — confirmed live: codex-cli 0.149.0 read this
    repo's real files under the exact same `--sandbox read-only`
    invocation with no bwrap error. Prefer that local install if present;
    fall back to the system PATH copy otherwise (still `--sandbox
    read-only` either way — this only changes which binary answers the
    same call, never the flags/isolation)."""
    local_candidate = Path.home() / ".local" / "codex-cli" / "node_modules" / ".bin" / "codex"
    import shutil
    candidates = []
    if local_candidate.exists():
        candidates.append((str(local_candidate), "user-local (~/.local/codex-cli, no sudo/global-policy change)"))
    standalone_candidate = Path.home() / ".local" / "bin" / "codex"
    if standalone_candidate.exists():
        candidates.append((str(standalone_candidate), "standalone (~/.local/bin/codex)"))
    system_candidate = shutil.which("codex")
    if system_candidate:
        candidates.append((system_candidate, "system PATH"))
    if not candidates:
        return None, "not found (checked user-local, standalone and system PATH)"
    # The "latest model" the write lane selects is the newest entry of the CHOSEN binary's
    # authenticated catalogue, so a stale install silently pins an old model (live 2026-11-20: the
    # user-local npm install sat on 0.163.0 / gpt-6.1-sol while 0.171.0 offered gpt-6.2-sol). Keep
    # the documented preference order, but prefer a strictly newer installed release. A preferred
    # install whose version cannot be read is kept: never replace it on a guess.
    preferred = candidates[0]
    preferred_version = _codex_version(preferred[0])
    if preferred_version is None:
        return preferred
    best, best_version = preferred, preferred_version
    for candidate in candidates[1:]:
        version = _codex_version(candidate[0])
        if version is not None and version > best_version:
            best, best_version = candidate, version
    if best is preferred:
        return preferred
    return best[0], (f"newest installed ({best[1]} {'.'.join(map(str, best_version))} over "
                     f"{preferred[1]} {'.'.join(map(str, preferred_version))})")


_CODEX_VERSION_CACHE: dict = {}


def _codex_version(binary: str) -> Optional[tuple]:
    """(major, minor, patch) from `codex --version`, cached per binary file identity; None if unreadable."""
    import subprocess
    try:
        stat = Path(binary).stat()
    except OSError:
        return None
    key = (binary, stat.st_mtime_ns, stat.st_size)
    if key in _CODEX_VERSION_CACHE:
        return _CODEX_VERSION_CACHE[key]
    version = None
    try:
        done = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5, check=False)
        match = re.search(r"(\d+)\.(\d+)\.(\d+)", done.stdout or "") if done.returncode == 0 else None
        version = tuple(int(part) for part in match.groups()) if match else None
    except (OSError, subprocess.SubprocessError):
        version = None
    _CODEX_VERSION_CACHE[key] = version
    return version


def _codex_available() -> tuple[bool, str]:
    """Host-local credential/runtime check for the `codex` CLI paid
    worker (P12.3, docs/aoteru-p12-active-estate-convergence.md). Never
    prints/reads the credential contents — only that a `codex` binary
    resolves (see `_resolve_codex_binary`) and `~/.codex/auth.json`
    exists, the same "host-local auth, no secrets moved between hosts"
    discipline as every other credential check in this codebase."""
    binary, _source = _resolve_codex_binary()
    if not binary:
        return False, "codex binary not found (checked user-local install and system PATH)"
    auth_path = Path.home() / ".codex" / "auth.json"
    if not auth_path.exists():
        return False, "no ~/.codex/auth.json on this host — codex is not logged in"
    return True, binary


def _kill_process_tree(root_pid: int, process_group_id: int, *, reap_timeout: float = 5.0) -> dict:
    """Compatibility re-export preserving existing router monkeypatch seams."""
    original_stat = _estate_worker_procs._proc_stat_fields
    original_tree = _estate_worker_procs._process_tree_pids
    try:
        _estate_worker_procs._proc_stat_fields = _proc_stat_fields
        _estate_worker_procs._process_tree_pids = _process_tree_pids
        return _worker_kill_process_tree(root_pid, process_group_id, reap_timeout=reap_timeout)
    finally:
        _estate_worker_procs._proc_stat_fields = original_stat
        _estate_worker_procs._process_tree_pids = original_tree


_CODEX_TURN_MARKER = re.compile(r"^(?:codex|exec|thinking)[ \t]*$", re.M)
# The CLI's OWN error lines only: an uppercase ERROR/FATAL at column 0 (`ERROR: ...`, or a tracing line
# `<timestamp>  ERROR module::path: ...`). The transcript also carries the output of the tools Codex ran, so a
# lowercase `error:`, an indented line, or a grep/sed line such as `421:    error = parse(x)` is source code or a tool's
# message, never the CLI failing: treating those as vetoes made every long source-reading run look "unverified".
_ANSI = r"(?:\x1b\[[0-9;]*m)*"
_CODEX_CLI_ERROR = re.compile(
    _ANSI + r"\[?(?:\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:?\d{2})?\]?[ \t]+)?" + _ANSI +
    r"(?:ERROR|FATAL)" + _ANSI + r"(?:\][ \t]|[ \t]*:[ \t]|[ \t]+[A-Za-z_][\w:]*:[ \t])")


def _leader_exited(proc) -> bool:
    """Has the launched CLI already exited? Never reaps it: the zombie keeps its pid (and process group id)
    reserved until `_kill_process_tree` has finished, so cleanup can never signal a recycled group."""
    import os
    try:
        return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except (AttributeError, ChildProcessError, OSError):
        return getattr(proc, "returncode", None) is not None   # not our child / no waitid: only an already-reaped state


def _as_text(value) -> str:
    """`TimeoutExpired.stdout/.stderr` are bytes even for text-mode pipes; normalise before any text use."""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    return value or ""


def _codex_model_response_verified(stdout, stderr, *, model: str, objective: str = "") -> bool:
    """Evidence that Codex reached the REQUESTED model and the model was already answering: the CLI banner, a
    `session id:`, a `model:` line equal to the model we passed, and a turn marker (`codex`, `exec` or `thinking`)
    after it, with no CLI error line. The echoed prompt is removed first so a card that quotes those words cannot
    fake it. A banner alone proves only a launch."""
    prompt = (objective or "").replace("\r\n", "\n")
    if not prompt:
        return False
    # The CLI writes its transcript to stderr; stdout only carries the final message. Position decides, not content.
    raw = (_as_text(stderr) + "\n" + _as_text(stdout)).replace("\r\n", "\n")
    banner = re.search(r"^OpenAI Codex v\d", raw, re.M)
    if not banner:
        return False
    declared = re.compile(r"^model:\s*(\S+)\s*$", re.M).search(raw, banner.start())
    session = re.compile(r"^session id:\s*\S+", re.M).search(raw, banner.start())
    user = re.compile(r"^user\n", re.M).search(raw, declared.end()) if declared else None
    if not (declared and session and user and declared[1] == model and session.start() < user.start()):
        return False
    if not raw.startswith(prompt, user.end()):
        return False                     # the echo is not exactly the prompt we sent: fail closed
    # Only the echoed prompt span is excluded; an error line anywhere else vetoes, even one the prompt also quotes.
    before, after = raw[:user.end()], raw[user.end() + len(prompt):]
    if after.lstrip("\n").startswith("<stdin>"):
        return False                     # Codex appended piped input to the echo: the span is not just our prompt
    if any(_CODEX_CLI_ERROR.match(line[:300]) for line in (before + "\n" + after).splitlines()):
        return False
    return _CODEX_TURN_MARKER.search(after) is not None


def _execute_codex_with_sandbox(objective: str, *, sandbox: str, provider: str,
                                timeout: float = 180.0, cwd: Optional[str] = None,
                                on_started: Optional[Callable[[int], None]] = None) -> dict:
    """The sole paid launch point; workers must use the authoritative DATABASE_URL."""
    import os
    import signal
    import subprocess
    import tempfile
    import time

    health = provider_allows_dispatch("codex", launch_timeout=timeout) if os.getenv("DATABASE_URL") else {
        "allowed": False, "state": "unknown", "retry_after": None,
        "reason": "provider codex: unknown: authoritative DATABASE_URL required"}
    if not health["allowed"]:
        return {"ok": False, "provider": provider, "error": health["reason"],
                "executed": False}
    available, detail = _codex_available()
    if not available:
        return {"ok": False, "error": f"codex unavailable: {detail}", "provider": provider}
    codex_binary = detail  # _codex_available() returns the resolved binary path on success
    # Resolve afresh from the authenticated Codex subscription catalogue.
    # Omitting --model inherits potentially stale host configuration.
    try:
        subscription_model = resolve_latest_codex_model(codex_binary)
        reasoning_effort = subscription_effort()
    except SubscriptionModelError as exc:
        return {"ok": False, "provider": provider, "model_policy": "fail_closed",
                "error": str(exc)}

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="p12-codex-") as scratch:
        out_path = str(Path(scratch) / "codex-last-message.txt")
        proc, result, stdout, stderr = None, {}, "", ""
        call_started_at = None
        try:
            proc = _spawn_advisory_backend(
                [
                    codex_binary, "exec",
                    "--model", subscription_model,
                    "-c", f"model_reasoning_effort={reasoning_effort}",
                    "--sandbox", sandbox,
                    "--ephemeral",
                    "--skip-git-repo-check",
                    "-C", cwd or scratch,
                    "-o", out_path,
                    objective,
                ],
                stdin=subprocess.DEVNULL,     # an inherited stdin would be appended to the prompt by Codex
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            if sandbox == "read-only":
                try:
                    call_started_at = datetime.now(timezone.utc).isoformat()
                except Exception:
                    pass  # optional telemetry cannot interrupt a started process
            # start_new_session=True makes the new process group's id equal
            # to the leader's pid at the moment of creation. Capture it now
            # rather than rediscovering it via os.getpgid(proc.pid) after a
            # timeout: if the leader (e.g. a wrapper that forks a detached
            # child and exits itself) has already exited by then, its pid no
            # longer resolves to a live process and getpgid raises
            # ProcessLookupError - silently leaving any surviving descendant
            # (which inherited the same pgid, independent of the leader
            # continuing to exist) unkilled.
            process_group_id = proc.pid
            if on_started is not None:
                on_started(process_group_id)
            stdout, stderr = proc.communicate(timeout=timeout)
            latency_ms = int((time.monotonic() - started) * 1000)
            if proc.returncode != 0:
                result = {
                    "ok": False, "exit_code": proc.returncode, "provider": provider, "latency_ms": latency_ms,
                    "error": f"codex exec exited {proc.returncode}: {(stdout or '')[-1000:]}\n{(stderr or '')[-1000:]}",
                    "codex_binary": codex_binary,
                }
                return result
            output = Path(out_path).read_text().strip() if Path(out_path).exists() else ""
            result = {"ok": True, "exit_code": 0, "stdout": stdout, "stderr": stderr,
                    "provider": provider, "output": output, "latency_ms": latency_ms,
                    "codex_binary": codex_binary, "concrete_model": subscription_model,
                    "reasoning_effort": reasoning_effort,
                    "model_catalogue": "authenticated-codex-debug-models"}
            return result
        except subprocess.TimeoutExpired as exc:
            # Tree-aware cleanup: killpg alone is insufficient when a
            # descendant (observed live: the MCP server codex spawns)
            # has moved into its own process group while staying in the
            # same session -- walk real /proc parent-child links so
            # cleanup reaches it too, then re-scan to prove the tree is
            # actually gone rather than assuming the kill worked.
            leader_exited_first = _leader_exited(proc)       # then only a descendant held the pipes open
            cleanup = _kill_process_tree(process_group_id, process_group_id)
            cleanup_incomplete = not cleanup["ok"]
            try:
                stdout, stderr = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired as drained:
                # the drain's snapshot is cumulative and newer than the first deadline's; never discard it
                stdout, stderr = drained.stdout or exc.stdout, drained.stderr or exc.stderr
                # Bounded reap so a cleanup call itself can never hang
                # indefinitely - but if it still hasn't drained by then,
                # something is holding the output pipes open past a
                # reasonable window and that must be visible, not treated
                # as a definite success.
                cleanup_incomplete = True
            stdout, stderr = _as_text(stdout), _as_text(stderr)
            result = {
                "ok": False, "provider": provider,
                "error": f"codex exec timed out after {timeout}s",
                "latency_ms": int((time.monotonic() - started) * 1000),
            }
            if (not cleanup_incomplete and not leader_exited_first
                    and getattr(proc, "returncode", None) in (None, -signal.SIGKILL)
                    and _codex_model_response_verified(stdout, stderr, model=subscription_model, objective=objective)):
                # Not when a process outlived cleanup (admission must stay closed), the CLI had already exited, or it
                # exited by itself between that check and our SIGKILL: only OUR kill may end a verified attempt.
                result["model_response_verified"] = True
            for key, value in (("stdout_tail", stdout), ("stderr_tail", stderr)):
                if value:
                    result[key] = value[-1000:]
            if cleanup_incomplete:
                result["cleanup_incomplete"] = True
                result["cleanup_still_alive_pids"] = cleanup["still_alive_pids"]
            return result
        except Exception as e:
            result = {"ok": False, "provider": provider, "error": str(e),
                      "latency_ms": int((time.monotonic() - started) * 1000)}
            return result
        finally:
            if call_started_at is not None:
                result["_advisory_launch"] = {"started_at": call_started_at, "id": health["outcome_id"]}
            _record_provider_outcome({"stdout": stdout, "stderr": stderr,
                "exit_code": proc.returncode if proc else None,
                "state": "completed" if proc and proc.returncode == 0 else "failed", **result}, health["outcome_id"])


def execute_codex(objective: str, *, timeout: float = 180.0, cwd: Optional[str] = None) -> dict:
    """Run the existing paid Codex lane as bounded, read-only advice.

    This remains the default escalation contract: bounded, ephemeral, and
    `--sandbox read-only`, so existing callers receive advisory output and
    cannot mutate a repo. It does not rely on a ParkLease; implementation
    authority is isolated in `execute_codex_write`.
    """
    return _execute_codex_with_sandbox(
        objective, sandbox="read-only", provider="codex", timeout=timeout, cwd=cwd,
    )


def _glm_launcher_path() -> Path:
    return Path.home() / ".local" / "bin" / "claude-glm"


def _glm_variant_launcher_path(variant: str) -> Optional[Path]:
    """Configured launcher for a non-standard GLM variant (e.g. the
    economical flash coordinator lane). The operator-owned launcher,
    not this module, selects the concrete model; an unconfigured
    variant fails closed as launcher_missing."""
    entry = next((p for p in _load_yaml("models").get("paid_providers", [])
                  if p.get("name") == "glm"), {})
    name = (entry.get("launchers") or {}).get(variant)
    return Path.home() / ".local" / "bin" / name if isinstance(name, str) and name else None


def execute_glm(objective: str, *, timeout: float = 180.0, cwd: Optional[str] = None,
                variant: str = "standard") -> dict:
    """Run the host-local GLM launcher as bounded read-only advice."""
    import os
    import subprocess
    import time

    base = {"provider": "glm", "host_id": current_host_id(), "variant": variant,
            "concrete_model": None, "model_unverified": True,
            "model_currency_attested": False, "exit_code": None}
    if variant not in {"standard", "flash"}:
        return {**base, "ok": False, "executed": False, "error_code": "bad_request",
                "error": "GLM variant must be standard or flash"}
    if not isinstance(objective, str) or not objective.strip():
        return {**base, "ok": False, "executed": False, "error_code": "nonzero_exit",
                "error": "GLM objective must be a non-empty string"}
    health = provider_allows_dispatch("glm", launch_timeout=timeout) if os.getenv("DATABASE_URL") else {
        "allowed": False, "reason": "provider glm: authoritative DATABASE_URL required", "state": "unknown"}
    if not health["allowed"]:
        state = health.get("state")
        code = state if state in {"auth_failed", "quota_exhausted", "rate_limited"} else "provider_unavailable"
        return {**base, "ok": False, "executed": False, "error_code": code, "error": health["reason"]}

    launcher = _glm_launcher_path() if variant == "standard" else _glm_variant_launcher_path(variant)
    if launcher is None:
        typed = {"ok": False, "provider": "glm", "state": "failed", "exit_code": None,
                 "stderr": "", "error_code": "launcher_missing"}
        if health.get("outcome_id"):
            _record_provider_outcome(typed, health["outcome_id"])
        return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                "error": f"GLM launcher for variant {variant!r} is not configured"}
    proc = None
    stderr = ""
    outcome = {"ok": False, "provider": "glm", "state": "failed", "exit_code": None, "stderr": ""}
    started = time.monotonic()
    try:
        if not launcher.is_file() or not os.access(launcher, os.X_OK):
            outcome["error_code"] = "launcher_missing"
            return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                    "error": "GLM launcher is missing or not executable"}
        proc = _spawn_advisory_backend(
            [str(launcher), "--print", "--output-format", "json", "--tools", "Read,Grep,Glob",
             "--disallowedTools", "Bash,Write,Edit,NotebookEdit,WebFetch,WebSearch,Task,Skill",
             # --bare skips hooks (repository and user), project settings, plugins and CLAUDE.md discovery; MCP is excluded by
             # --strict-mcp-config. Verified live with a hook that writes a file: it runs without --bare and not with it.
             "--strict-mcp-config", "--bare",
             "--disable-slash-commands", "--no-session-persistence"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True, cwd=cwd,
        )
        stdout, stderr = proc.communicate(input=objective, timeout=timeout)
        # A non-word sentinel prevents removed tokens joining adjacent words
        # into a false provider-limit marker.
        for token in objective.split():
            stderr = re.sub(re.escape(token), "\ue000", stderr, flags=re.I)
        stderr = stderr[:2000]
        outcome = {"ok": proc.returncode == 0, "provider": "glm", "state": "completed" if proc.returncode == 0 else "failed",
                   "exit_code": proc.returncode, "stderr": stderr}
        common = {**base, "executed": True, "exit_code": proc.returncode,
                  "latency_ms": int((time.monotonic() - started) * 1000)}
        if proc.returncode != 0:
            if re.search(r"usage limit|quota (?:exhausted|exceeded)|insufficient_quota", stderr, re.I):
                code = "quota_exhausted"
            elif re.search(r"unauthorized|authentication|invalid.api.key|not logged in|login required|\b401\b", stderr, re.I):
                code = "auth_failed"
            elif re.search(r"rate.limit|too many requests", stderr, re.I) or _glm_contextual_429(stderr):
                code = "rate_limited"
            else:
                code = None
            if code:
                outcome.update(ok=False, state="failed", error_code=code)
                return {**common, "ok": False, "error_code": code,
                        "error": f"GLM launcher exited {proc.returncode}"}
        try:
            response = json.loads(stdout)
        except (TypeError, ValueError):
            response = None
        if (not isinstance(response, dict) or response.get("type") != "result"
                or type(response.get("is_error")) is not bool):
            outcome.update(ok=False, state="failed", error_code="bad_output")
            return {**common, "ok": False, "error_code": "bad_output",
                    "error": "GLM launcher returned an invalid result object"}
        if response["is_error"]:
            status = response.get("api_error_status")
            code = ("rate_limited" if type(status) is int and status == 429 else
                    "auth_failed" if type(status) is int and status in {401, 403} else "nonzero_exit")
            error = "GLM launcher returned an error result" if proc.returncode == 0 else f"GLM launcher exited {proc.returncode}"
            reset = _glm_account_limit_reset(response.get("result")) if type(status) is int and status == 429 else None
            if reset:
                # An account-level limit states its own reset (live 2026-12-15: a weekly or monthly limit, reset
                # about four and a half days out); a 15-minute rate-limit retry would re-probe a dead pool, and
                # each probe waited out the CLI's retries (about 180 s) and counted against the lazyUsage
                # paid-call budget. A stamp that has already passed is not believed: an assumed one-hour wait.
                code = "quota_exhausted"
                error = ("GLM account limit exhausted; its " + _GLM_RESET_PASSED if reset == _GLM_RESET_PASSED
                         else f"GLM account limit exhausted; try again at {reset}")
            # The recorded provider health is classified from `outcome`, not from the returned dict, so the
            # stated reset has to be in it or the classifier would fall back to the 15-minute retry.
            outcome.update(ok=False, state="failed", error_code=code, **({"error": error} if reset else {}))
            return {**common, "ok": False, "error_code": code, "error": error}
        if not isinstance(response.get("result"), str) or not response["result"].strip():
            outcome.update(ok=False, state="failed", error_code="bad_output")
            return {**common, "ok": False, "error_code": "bad_output",
                    "error": "GLM launcher returned an invalid result object"}
        if proc.returncode == 0:
            usage = response.get("modelUsage")
            models = list(usage) if isinstance(usage, dict) else []
            # Verify the requested family independently of the launcher.
            # This checks identity, not currency: no version is pinned and
            # unknown suffixes (including FlashX) fail closed.
            pattern = r"glm-\d+(?:\.\d+)*" + ("-flash" if variant == "flash" else "")
            if (len(models) != 1 or not isinstance(models[0], str)
                    or re.fullmatch(pattern, models[0]) is None):
                outcome.update(ok=False, state="failed", error_code="model_mismatch")
                return {**common, "ok": False, "error_code": "model_mismatch",
                        "error": f"GLM result has no single {variant} model attestation",
                        "observed_models": [str(model)[:80] for model in models[:5]]}
            model_usage = usage[models[0]]
            # Keep only provider-stated token counts; never copy arbitrary
            # launcher fields or invent usage when the provider omits it.
            provider_usage = {key: model_usage[key] for key in (
                "inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"
            ) if isinstance(model_usage, dict) and type(model_usage.get(key)) is int and model_usage[key] >= 0}
            return {**common, "ok": True, "output": response["result"],
                    "concrete_model": models[0], "model_unverified": False,
                    "model_attestation": "provider-usage-response",
                    **({"provider_usage": provider_usage} if provider_usage else {})}
        outcome.update(ok=False, state="failed", error_code="nonzero_exit")
        return {**common, "ok": False, "error_code": "nonzero_exit",
                "error": f"GLM launcher exited {proc.returncode}"}
    except subprocess.TimeoutExpired:
        cleanup = _kill_process_tree(proc.pid, proc.pid)
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        outcome = {"ok": False, "provider": "glm", "state": "failed", "exit_code": proc.returncode,
                   "stderr": "", "error_code": "timeout"}
        return {**base, "ok": False, "executed": True, "exit_code": proc.returncode,
                "error_code": "timeout", "error": f"GLM launcher timed out after {timeout}s",
                "cleanup_incomplete": not cleanup["ok"],
                "latency_ms": int((time.monotonic() - started) * 1000)}
    except OSError:
        outcome["error_code"] = "launcher_missing"
        return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                "error": "GLM launcher could not be started"}
    finally:
        if health.get("outcome_id"):
            _record_provider_outcome(outcome, health["outcome_id"])


def execute_glm_flash(objective: str, *, timeout: float = 180.0, cwd: Optional[str] = None) -> dict:
    """Explicit Flash advisory adapter; host qualification is separate."""
    return execute_glm(objective, timeout=timeout, cwd=cwd, variant="flash")


def _claude_launcher_path() -> Path:
    return Path.home() / ".local" / "bin" / "claude"


def _claude_model_alias() -> str:
    """Rolling subscription alias from config; never a pinned concrete
    version (docs/subscription-model-currency-policy.md). The unmodified
    official CLI resolves the newest eligible Sonnet at dispatch; the
    concrete model is attested from the provider usage response below."""
    entry = next((p for p in _load_yaml("models").get("paid_providers", [])
                  if p.get("name") == "claude"), {})
    alias = entry.get("model_alias")
    return alias if isinstance(alias, str) and alias.strip() else "sonnet"


def execute_claude(objective: str, *, timeout: float = 120.0, role: str = "sonnet") -> dict:
    """One bounded planning/advisory call through the unmodified official
    Claude Code CLI under the host's existing subscription login. No tools,
    no repository access: text-in/text-out for the cognitive-coordinator
    role. Credential handling stays entirely inside the CLI; this function
    never reads tokens or profile files. Fail-closed typed outcomes mirror
    execute_glm, including provider-health recording.

    Unlike the GLM lane (env-var auth), subscription OAuth needs the CLI's
    normal config context: --bare skips it and reliably fails "Not logged
    in" (verified live 2026-11-18). Isolation is therefore by construction:
    an Odysseus-owned CLAUDE_CONFIG_DIR stub (empty settings with
    disableAllHooks, no plugins/skills/user CLAUDE.md, and only a SYMLINK to
    the operator's credential store - the CLI, never this code, reads it)
    plus an owned empty working directory. Verified live 2026-11-18:
    authenticated claude-sonnet-5 with a project-hook canary NOT firing.

    `role` selects the model class: "sonnet" (the coordinator, the default) or "opus" (the advisor checkpoint).
    Either way the CLI resolves the rolling alias and the concrete model is attested from the provider's response;
    a response from any other class fails as `model_mismatch`."""
    import os
    import subprocess
    import time
    if role not in {"sonnet", "opus"}:
        raise ValueError("unknown claude role")

    base = {"provider": "claude", "host_id": current_host_id(),
            "concrete_model": None, "model_unverified": True,
            "model_currency_attested": False, "exit_code": None}
    if not isinstance(objective, str) or not objective.strip():
        return {**base, "ok": False, "executed": False, "error_code": "nonzero_exit",
                "error": "claude objective must be a non-empty string"}
    base_url = os.getenv("ANTHROPIC_BASE_URL", "").rstrip("/")
    if base_url and base_url != "https://api.anthropic.com":
        return {**base, "ok": False, "executed": False, "error_code": "auth_failed",
                "error": "Claude subscription lane requires the first-party Anthropic endpoint"}
    health = provider_allows_dispatch("claude", launch_timeout=timeout) if os.getenv("DATABASE_URL") else {
        "allowed": False, "reason": "provider claude: authoritative DATABASE_URL required", "state": "unknown"}
    if not health["allowed"]:
        state = health.get("state")
        code = state if state in {"auth_failed", "quota_exhausted"} else "rate_limited" if state == "rate_limited" else "nonzero_exit"
        return {**base, "ok": False, "executed": False, "error_code": code, "error": health["reason"]}

    launcher = _claude_launcher_path()
    proc = None
    stderr = ""
    outcome = {"ok": False, "provider": "claude", "state": "failed", "exit_code": None, "stderr": ""}
    started = time.monotonic()
    try:
        if not launcher.is_file() or not os.access(launcher, os.X_OK):
            outcome["error_code"] = "launcher_missing"
            return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                    "error": "claude CLI is missing or not executable"}
        lane_home = Path.home() / ".cache" / "aoteru" / "claude-lane"
        config_dir = lane_home / "config"
        lane_cwd = lane_home / "cwd"
        config_dir.mkdir(parents=True, exist_ok=True)
        lane_cwd.mkdir(parents=True, exist_ok=True)
        try:
            (config_dir / "settings.json").write_text('{"disableAllHooks": true}\n')
        except OSError:
            return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                    "error": "claude lane config directory is not writable"}
        link = config_dir / ".credentials.json"
        if not link.exists():
            try:
                link.symlink_to(Path.home() / ".claude" / ".credentials.json")
            except OSError:
                pass  # typed auth_failed below if the login is unreachable
        lane_env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config_dir)}
        try:
            auth = subprocess.run(
                [str(launcher), "auth", "status"], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                timeout=min(5.0, timeout), cwd=lane_cwd, env=lane_env,
            )
            status = json.loads(auth.stdout) if auth.returncode == 0 else None
        except (ValueError, subprocess.TimeoutExpired):
            status = None
        if (not isinstance(status, dict) or status.get("loggedIn") is not True
                or status.get("authMethod") != "claude.ai" or status.get("apiProvider") != "firstParty"
                or not isinstance(status.get("subscriptionType"), str)
                or not status["subscriptionType"].strip() or status.get("apiKeySource")):
            outcome["error_code"] = "auth_failed"
            return {**base, "ok": False, "executed": False, "error_code": "auth_failed",
                    "error": "Claude Code did not attest a first-party Claude subscription login"}
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            outcome["error_code"] = "timeout"
            return {**base, "ok": False, "executed": False, "error_code": "timeout",
                    "error": "Claude Code deadline elapsed before inference"}
        proc = _spawn_advisory_backend(
            [str(launcher), "--print", "--output-format", "json", "--model", _claude_model_alias() if role == "sonnet" else role,
             "--max-turns", "1",
             "--tools", "", "--disallowedTools", "*",
             "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True, cwd=lane_cwd, env=lane_env,
        )
        stdout, stderr = proc.communicate(input=objective, timeout=remaining)
        for token in objective.split():
            stderr = re.sub(re.escape(token), "\ue000", stderr, flags=re.I)
        stderr = stderr[:2000]
        outcome = {"ok": proc.returncode == 0, "provider": "claude",
                   "state": "completed" if proc.returncode == 0 else "failed",
                   "exit_code": proc.returncode, "stderr": stderr}
        common = {**base, "executed": True, "exit_code": proc.returncode,
                  "latency_ms": int((time.monotonic() - started) * 1000)}
        if proc.returncode != 0:
            if re.search(r"usage limit|quota (?:exhausted|exceeded)|insufficient_quota", stderr, re.I):
                code = "quota_exhausted"
            elif re.search(r"oauth|authenticate|unauthorized|not logged in|login required|\b40[13]\b", stderr, re.I):
                code = "auth_failed"
            elif re.search(r"rate.limit|too many requests", stderr, re.I):
                code = "rate_limited"
            else:
                code = None
            if code:
                outcome.update(ok=False, state="failed", error_code=code)
                return {**common, "ok": False, "error_code": code,
                        "error": f"claude CLI exited {proc.returncode}"}
        try:
            response = json.loads(stdout)
        except (TypeError, ValueError):
            response = None
        if (not isinstance(response, dict) or response.get("type") != "result"
                or type(response.get("is_error")) is not bool):
            outcome.update(ok=False, state="failed", error_code="bad_output")
            return {**common, "ok": False, "error_code": "bad_output",
                    "error": "claude CLI returned an invalid result object"}
        result_text = str(response.get("result") or "")
        if response["is_error"]:
            status = response.get("api_error_status")
            text = result_text + "\n" + stderr
            if re.search(r"oauth|failed to authenticate|not logged in|login required|unauthorized", text, re.I):
                code = "auth_failed"
            elif re.search(r"usage limit|quota (?:exhausted|exceeded)", text, re.I):
                code = "quota_exhausted"
            elif (type(status) is int and status == 429) or "rate limit" in text.lower():
                code = "rate_limited"
            elif type(status) is int and status in {401, 403}:
                code = "auth_failed"
            else:
                code = "nonzero_exit"
            outcome.update(ok=False, state="failed", error_code=code)
            error = "claude CLI returned an error result" if proc.returncode == 0 else f"claude CLI exited {proc.returncode}"
            return {**common, "ok": False, "error_code": code, "error": error}
        if not isinstance(response.get("result"), str) or not result_text.strip():
            outcome.update(ok=False, state="failed", error_code="bad_output")
            return {**common, "ok": False, "error_code": "bad_output",
                    "error": "claude CLI returned an invalid result object"}
        if proc.returncode == 0:
            usage = response.get("modelUsage")
            models = list(usage) if isinstance(usage, dict) else []
            if (len(models) != 1 or not isinstance(models[0], str) or role not in models[0].lower()
                    or (role == "opus" and not re.fullmatch(r"claude-opus-[0-9][0-9a-z._-]{0,40}", models[0].lower()))):
                outcome.update(ok=False, state="failed", error_code="model_mismatch")
                return {**common, "ok": False, "error_code": "model_mismatch",
                        "error": f"claude result has no single {role.capitalize()}-class model attestation",
                        "observed_models": [str(model)[:80] for model in models[:5]]}
            tokens = usage[models[0]]
            provider_usage = {k: tokens[k] for k in ("inputTokens", "outputTokens", "cacheReadInputTokens",
                                                     "cacheCreationInputTokens")
                              if isinstance(tokens, dict) and type(tokens.get(k)) is int and tokens[k] >= 0}
            return {**base, "executed": True, "ok": True, "output": result_text,
                    "exit_code": proc.returncode, "concrete_model": models[0],
                    "model_unverified": False, "model_attestation": "provider-usage-response",
                    "provider_usage": provider_usage,
                    "latency_ms": int((time.monotonic() - started) * 1000)}
        outcome.update(ok=False, state="failed", error_code="nonzero_exit")
        return {**common, "ok": False, "error_code": "nonzero_exit",
                "error": f"claude CLI exited {proc.returncode}"}
    except subprocess.TimeoutExpired:
        cleanup = _kill_process_tree(proc.pid, proc.pid)
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        outcome = {"ok": False, "provider": "claude", "state": "failed", "exit_code": proc.returncode,
                   "stderr": "", "error_code": "timeout"}
        return {**base, "ok": False, "executed": True, "exit_code": proc.returncode,
                "error_code": "timeout", "error": f"claude CLI timed out after {timeout}s",
                "cleanup_incomplete": not cleanup["ok"],
                "latency_ms": int((time.monotonic() - started) * 1000)}
    except OSError:
        outcome["error_code"] = "launcher_missing"
        return {**base, "ok": False, "executed": False, "error_code": "launcher_missing",
                "error": "claude CLI could not be started"}
    finally:
        if health.get("outcome_id"):
            _record_provider_outcome(outcome, health["outcome_id"])


def _codex_write_authority(repo_id: str, host_id: str) -> dict:
    """Resolve the repo and prove its existing lease without acquiring one."""
    if resolve_repo_path(repo_id) is None:
        return {"ok": False, "error": f"implementation mode cannot resolve registered repo {repo_id!r} on this host"}
    lease = active_lease_for_repo(repo_id, host_id)
    if lease is None:
        return {
            "ok": False,
            "error": f"implementation mode requires an active non-stale lease for {repo_id!r} held by {host_id!r}",
        }
    if lease.get("allowed_write_scope") != "repo":
        return {"ok": False, "error": f"active lease for {repo_id!r} does not grant repo write scope"}
    branch = lease.get("branch")
    if not branch:
        return {"ok": False, "error": f"active lease for {repo_id!r} is missing an enforced branch"}
    lease_path = lease.get("worktree_path")
    if not lease_path:
        return {"ok": False, "error": f"active lease for {repo_id!r} has no worktree_path"}
    if worktree_ops.is_live_checkout_path(repo_id, lease_path):
        return {"ok": False, "error": f"refusing implementation mode in live registered checkout for {repo_id!r}"}
    verification = worktree_ops.verify_worktree(repo_id, lease_path, branch)
    if not verification["ok"]:
        return {
            "ok": False,
            "error": f"active lease worktree for {repo_id!r} failed verification: {verification['reason']}",
        }
    return {"ok": True, "cwd": verification["path"], "lease_id": lease["lease_id"]}


def execute_codex_write(objective: str, *, repo_id: str, host_id: str,
                        timeout: float = 180.0) -> dict:
    """Run Codex workspace-write inside a previously validated lease.

    This function independently proves the active lease and resolved
    worktree so direct Python callers cannot bypass `run_task`'s gate. It
    deliberately cannot acquire or broaden write authority.
    """
    # Stage 6 (gate round 6 finding 2): the direct, untracked in-process
    # write lane is closed. A workspace-write run must go through
    # execute_write_via_worker -- an EstateExecution row, a decide_once run
    # decision and a tracked runner unit. Removed entirely in Stage 9; the
    # signature stays for callers that introspect the timeout bound.
    return {
        "ok": False, "provider": "codex-write", "authority_denied": True,
        "error": "execute_codex_write is closed in Stage 6; use execute_write_via_worker",
    }


_STALE_EXECUTION_ACCEPT_GRACE_SECONDS = 120
# A worker's process can legitimately exit an instant before _run()
# finishes writing its terminal state to the row -- a poll landing in
# that narrow window must not have reconciliation relabel a row that is
# genuinely about to succeed as "interrupted". Require the row to also
# not have been touched recently before trusting an os.kill(pid, 0)
# not-found result.
_STALE_EXECUTION_PID_GRACE_SECONDS = 5


def _estate_execution_provenance(execution) -> dict:
    """Shared field projection for `EstateExecution` rows so the poll
    route and any future caller see the same shape."""
    return {
        "execution_id": execution.id,
        "decision_id": execution.decision_id,
        "objective": execution.objective,
        "executor": execution.executor,
        "provider": execution.provider,
        "host_id": execution.host_id,
        "repo_id": execution.repo_id,
        "lease_id": execution.lease_id,
        "worktree_path": execution.worktree_path,
        "branch": execution.branch,
        "worker_pid": execution.worker_pid,
        "process_group_id": execution.process_group_id,
        "lifecycle_state": execution.lifecycle_state,
        "submitted_at": execution.submitted_at.isoformat() if execution.submitted_at else None,
        "started_at": execution.started_at.isoformat() if execution.started_at else None,
        "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
        "exit_status": execution.exit_status,
        "result": json.loads(execution.result_json) if execution.result_json else None,
        "error": execution.error,
        "finalization": json.loads(execution.finalization_json) if execution.finalization_json else None,
    }


class _ConcurrentExecutionExists(Exception):
    """Raised by _create_estate_execution when the database-level
    admission-control constraint (ix_estate_executions_active_lease)
    rejects a second non-terminal row for a lease that already has
    one -- the safety net under _in_flight_execution_for_lease's own
    check-then-act read, which two truly concurrent callers can both
    pass before either has inserted."""


def _create_estate_execution(*, decision_id, objective, executor, provider,
                              host_id, repo_id, lease_id, worktree_path, branch) -> str:
    """Create the accepted-state durable execution record before the
    worker starts. Committed synchronously so a promptly-returned
    execution_id is guaranteed to already be queryable -- a caller that
    polls immediately after submission must never see a 404 for a
    request the server just accepted.

    Raises _ConcurrentExecutionExists if the database's own partial
    unique index (not just the earlier in-Python check, which is a
    read that cannot be atomic with this write) rejects the insert
    because another non-terminal execution already holds this lease --
    closes the TOCTOU window between _in_flight_execution_for_lease's
    read and this write.
    """
    from sqlalchemy.exc import IntegrityError
    from core.database import SessionLocal, EstateExecution
    execution_id = str(uuid.uuid4())
    db = SessionLocal()
    try:
        db.add(EstateExecution(
            id=execution_id, decision_id=decision_id, objective=objective,
            executor=executor, provider=provider, host_id=host_id, repo_id=repo_id,
            lease_id=lease_id, worktree_path=worktree_path, branch=branch,
            lifecycle_state="accepted",
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise _ConcurrentExecutionExists(lease_id)
    finally:
        db.close()
    return execution_id


def _update_estate_execution(execution_id: str, **fields) -> None:
    """Single write path for every EstateExecution transition (accepted
    -> running -> terminal). Callers pass only the columns that changed
    so an earlier update (e.g. `on_started` recording the pid) is never
    clobbered by a later one that doesn't know about it."""
    from core.database import SessionLocal, EstateExecution
    db = SessionLocal()
    try:
        row = db.query(EstateExecution).filter(EstateExecution.id == execution_id).one_or_none()
        if row is None:
            return
        for key, value in fields.items():
            setattr(row, key, value)
        db.commit()
    finally:
        db.close()


def _in_flight_execution_for_lease(lease_id: str) -> Optional[dict]:
    """Admission-control read: is there already a non-terminal
    (accepted/running) EstateExecution under this exact lease? Grounded
    in ParkLease's own single-active-lease-per-repo invariant
    (ix_park_leases_active_repo_unique) -- at most one lease can be
    active for a repo at a time, so at most one implementation
    execution should legitimately be in flight against it at a time
    either. The 2026-09-01 incident was not many repos under load, it
    was the *same* lease receiving a new dispatch on top of one already
    running, repeatedly, with no check that one was already in flight.

    Reconciles stale rows first (same call get_estate_execution makes)
    -- without this, a row whose worker crashed and that nobody has
    happened to poll yet would read as "in flight" forever, permanently
    blocking every future dispatch against that lease even though
    nothing is actually running."""
    from core.database import SessionLocal, EstateExecution
    db = SessionLocal()
    try:
        reconcile_stale_estate_executions(db, EstateExecution)
        row = db.query(EstateExecution).filter(
            EstateExecution.lease_id == lease_id,
            EstateExecution.lifecycle_state.in_(("accepted", "running")),
        ).order_by(EstateExecution.submitted_at.desc()).first()
        if row is None:
            return None
        return _estate_execution_provenance(row)
    finally:
        db.close()


def execute_codex_write_durable(objective: str, *, repo_id: str, host_id: str,
                                decision_id: Optional[str] = None,
                                wait_timeout: float = 30.0,
                                timeout: float = 1800.0) -> dict:
    """Stage 6 (gate round 7 finding 1): the legacy in-process durable lane
    is closed -- it validated the lease outside any serialized transaction
    and ran workspace-write in-process with no run decision or tracked unit.
    Every call is delegated to the Stage 6 worker lane, which re-validates
    the exact lease inside `lease_serialized_transaction`. Deleted in Stage 9."""
    return execute_write_via_worker(objective, repo_id=repo_id, host_id=host_id, decision_id=decision_id,
                                    wait_timeout=wait_timeout, timeout=timeout)


# Provider dispatch table (Workstream C: "cheap/strong paid capability
# aliases via config, not hardcoded names"). The *selection* of which
# provider backs a given alias, and what name gets recorded as
# executor/concrete_model, comes from config/models.yaml
# (paid_providers/default_paid_provider/per-alias paid_provider) via
# `_resolve_paid_provider` below — this dict is only the unavoidable code
# side (an actual callable can't live in YAML). Each provider needs a real
# `execute_<provider>` function and an entry here, not just a config line.
#
# Maps provider name -> this module's own function *name* rather than the
# function object directly, resolved via globals() at call time — tests
# (and any future caller) monkeypatch `estate_router.execute_codex` the
# same way they already monkeypatch `execute_local`; binding the object
# here at import time would silently stop honouring that patch.
_PAID_PROVIDER_FUNCTION_NAMES = {"codex": "execute_codex", "glm": "execute_glm",
                                 "glm-flash": "execute_glm_flash",
                                 "claude": "execute_claude"}
# Stage 6: the write lane dispatches through the worker on route.host.
_PAID_PROVIDER_WRITE_FUNCTION_NAMES = {"codex": "execute_write_via_worker"}


def _resolve_paid_provider(alias: Optional[str], *, explicit_provider: Optional[str] = None) -> dict:
    """Which paid provider backs `alias`'s escalation, read from
    config/models.yaml rather than hardcoded. Resolution order: explicit
    request -> alias's own `paid_provider` -> `default_paid_provider` ->
    unresolved (a caller with no paid
    provider configured at all gets a truthful failure, not a silent
    guess). Returns `{"provider": name, "concrete_model_label": label}`
    or `{"provider": None, "reason": ...}`."""
    models = _load_yaml("models")
    entry = next((c for c in models.get("capabilities", []) if c.get("alias") == alias), None) if alias else None
    provider_name = explicit_provider if explicit_provider is not None else (entry or {}).get("paid_provider") or models.get("default_paid_provider")
    if not provider_name:
        return {"provider": None, "reason": "no paid_provider configured for this alias and no default_paid_provider set"}
    registry = {p["name"]: p for p in models.get("paid_providers", []) if p.get("name")}
    if provider_name not in registry:
        return {"provider": None, "reason": f"unknown paid provider {provider_name!r}", "error_code": "unknown_provider"}
    provider_entry = registry[provider_name]
    return {
        "provider": provider_name,
        "concrete_model_label": provider_entry.get("concrete_model_label", provider_name),
    }


ADVISORY_OWNERSHIP_PENDING = '{"state":"pending"}'
_ADVISORY_TRANSPORT_MARGIN_SECONDS = 15.0
_advisory_backend_claim: Optional[tuple[str, str]] = None


class _AdvisoryClaimRefused(RuntimeError):
    pass


def owns_advisory_on_lab(host_id: str) -> bool:
    return sys.platform == "linux" and host_id == current_host_id() and any(
        host.get("id") == host_id and host.get("role") == "lab"
        for host in _load_yaml("estate").get("hosts", [])
    )


def _advisory_host_identity() -> dict:
    host_id = current_host_id()
    machine = uuid.UUID(Path("/etc/machine-id").read_text().strip())
    boot = uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip())
    # Reject a procfs mount belonging to an outer PID namespace. The numbers
    # read from procfs must be the same numbers used by the kernel probes.
    if not host_id or not machine.int or not boot.int:
        raise ValueError("advisory host identity unavailable")
    status = Path("/proc/self/status").read_text().splitlines()
    if [line.split()[1:] for line in status if line.startswith("NSpid:")] != [[str(os.getpid())]]:
        raise ValueError("advisory procfs does not match the PID namespace")
    machine_id = hashlib.sha256(b"odysseus-advisory-ownership\0" + machine.bytes).hexdigest()
    return {"host_id": host_id, "machine_id": machine_id, "boot_id": boot.hex,
            "pid_namespace": os.readlink("/proc/self/ns/pid")}


def _advisory_proc_identity(proc_fd: int) -> dict:
    with os.fdopen(os.open("stat", os.O_RDONLY, dir_fd=proc_fd)) as stat:
        fields = stat.read().rsplit(")", 1)[1].split()
    return {"state": fields[0], "ppid": int(fields[1]), "pgid": int(fields[2]),
            "sid": int(fields[3]), "threads": int(fields[17]), "start_ticks": int(fields[19]),
            "proc_inode": os.fstat(proc_fd).st_ino}


def _advisory_process(pid: int) -> dict:
    fd = os.open(f"/proc/{pid}", os.O_RDONLY | os.O_DIRECTORY)
    try:
        return _advisory_proc_identity(fd)
    finally:
        os.close(fd)


def _advisory_update(db, execution_id: str, expected: str, **fields) -> bool:
    from core.database import EstateExecution

    return bool(db.query(EstateExecution).filter_by(
        id=execution_id, executor="lazyusage-advisory", lifecycle_state="running",
        worker_handle_json=None, advisory_ownership_json=expected,
    ).update(fields, synchronize_session=False))


def _advance_advisory_ownership(execution_id: str, expected: str, ownership: dict, **fields) -> str:
    from core.database import get_db_session

    encoded = json.dumps(ownership, separators=(",", ":"))
    with get_db_session() as db:
        if not _advisory_update(db, execution_id, expected, advisory_ownership_json=encoded, error=None, **fields):
            raise _AdvisoryClaimRefused("advisory execution id already used or not admitted")
    return encoded


class AdvisoryDispatch:
    """One synchronous activation dispatch using a durable advisory row."""

    def __init__(self, execution_id: str):
        self.execution_id = execution_id
        self.started = False
        self.acknowledged = False

    def start(self, host_id: str, *, deadline_at: Optional[datetime] = None) -> str:
        identity = _advisory_host_identity()
        if identity["host_id"] != host_id:
            raise ValueError("advisory route does not match its controller host")
        controller = _advisory_process(os.getpid())
        token = _advance_advisory_ownership(self.execution_id, ADVISORY_OWNERSHIP_PENDING, {
            **identity, "state": "starting", "controller_pid": os.getpid(),
            "controller_start_ticks": controller["start_ticks"],
        }, execution_deadline_at=deadline_at)
        self.started = True
        return token


# The gate fd is distinct from provider stdin. An EOF (including controller
# death or failed persistence) exits without ever executing the provider.
_ADVISORY_EXEC_GATE = """
import os, sys
gate = int(sys.argv[1])
allowed = os.read(gate, 1) == b'1'
os.close(gate)
if not allowed:
    sys.exit(125)
os.execvpe(sys.argv[2], sys.argv[2:], os.environ)
"""


def _spawn_advisory_backend(argv: list, *, claim=None, **kwargs):
    claim = claim if claim is not None else _advisory_backend_claim
    if claim is None:
        return subprocess.Popen(argv, **kwargs)

    execution_id, starting = claim
    ownership = json.loads(starting)
    launching = _advance_advisory_ownership(execution_id, starting, {**ownership, "state": "launching"})
    reader = writer = proc = None
    recorded = False
    try:
        reader, writer = os.pipe()
        proc = subprocess.Popen([sys.executable, "-I", "-S", "-c", _ADVISORY_EXEC_GATE, str(reader), *argv],
                                pass_fds=(reader,), **kwargs)
        os.close(reader)
        reader = None
        backend = _advisory_process(proc.pid)
        if (backend["state"] in {"Z", "X"} or backend["ppid"] != os.getpid()
                or backend["pgid"] != proc.pid or backend["sid"] != proc.pid):
            raise RuntimeError("advisory backend launch identity could not be verified")
        _advance_advisory_ownership(execution_id, launching, {
            **ownership, "state": "recorded", "pid": proc.pid, "pgid": backend["pgid"],
            "start_ticks": backend["start_ticks"], "proc_inode": backend["proc_inode"],
        })
        recorded = True
        os.write(writer, b"1")
        return proc
    except BaseException:
        if proc is not None:
            # Close the gate before waiting. No signal by numeric PID is
            # needed to clean up a child which never passed the gate.
            os.close(writer)
            writer = None
            with proc:
                proc.wait()
        if not recorded:  # gate never opened; conditional update refuses if "recorded" landed
            try:
                _advance_advisory_ownership(execution_id, launching, {**ownership, "state": "not_launched"})
            except Exception:
                pass
        raise
    finally:
        if reader is not None:
            os.close(reader)
        if writer is not None:
            os.close(writer)


def _run_owned_advisory_worker(execution_id: Optional[str] = None, starting: Optional[str] = None) -> int:
    """Local worker entry using its standard request and attestation path."""
    from src.estate_worker import main

    global _advisory_backend_claim
    if execution_id is not None:
        _advisory_backend_claim = (execution_id, starting)
    return main([])


# Arm the existing transport deadline in the worker before it imports the
# application. The timer is local to the worker and does not follow a paid
# provider it forks, whose recorded session is reconciled separately.
_ADVISORY_WORKER_ENTRY = """
import signal, sys, time
signal.signal(signal.SIGALRM, signal.SIG_DFL)
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})
signal.setitimer(signal.ITIMER_REAL, max(0.001, float(sys.argv[1]) - time.monotonic()))
from src.estate_router import _run_owned_advisory_worker
sys.exit(_run_owned_advisory_worker(*sys.argv[2:]))
"""


def _call_owned_advisory(host_id: str, payload: dict, dispatch: AdvisoryDispatch, *, deadline_s: float) -> dict:
    from core.database import utcnow_naive
    from src.estate_worker_client import LocalTransport, WorkerTransportError, _host_config, transport_for_host
    from src.estate_worker_client import verify_attestation
    from src.estate_worker_protocol import build_request, validate_response

    if not isinstance(transport_for_host(host_id), LocalTransport) or not owns_advisory_on_lab(host_id):
        raise WorkerTransportError("placement_mismatch", "advisory ownership requires the local Linux lab worker")
    host_config = _host_config(host_id)
    request = build_request("execute", host_id, payload, deadline_s)
    timeout = deadline_s + _ADVISORY_TRANSPORT_MARGIN_SECONDS
    deadline = time.monotonic() + timeout
    try:
        starting = dispatch.start(host_id, deadline_at=utcnow_naive() + timedelta(seconds=timeout))
        argv = [sys.executable, "-c", _ADVISORY_WORKER_ENTRY, str(deadline)]
        local_inference = payload["kind"] == "local-inference"
        if not local_inference:
            argv.extend((dispatch.execution_id, starting))
        proc = _spawn_advisory_backend(
            argv, claim=(dispatch.execution_id, starting) if local_inference else None,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            cwd=str(Path(get_app_root()).resolve()), start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(json.dumps(request), timeout=max(0, deadline - time.monotonic()))
            if proc.returncode == -signal.SIGALRM:
                raise subprocess.TimeoutExpired(argv, timeout)
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            if proc.poll() is None:
                # The worker can hit its alarm just after communicate expires.
                # Reap it without extending the caller's deadline or signalling.
                threading.Thread(target=proc.wait, name="advisory-worker-reap", daemon=True).start()
    except _AdvisoryClaimRefused as exc:
        raise WorkerTransportError("authority_denied", str(exc)) from exc
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise WorkerTransportError("worker_unreachable", f"owned lab worker did not complete: {type(exc).__name__}") from exc
    if proc.returncode != 0:
        raise WorkerTransportError("worker_protocol_error", stderr.strip() or f"local worker exited {proc.returncode}")
    try:
        response = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise WorkerTransportError("worker_protocol_error", "local worker returned invalid JSON") from exc
    valid, error = validate_response(response, request)
    if not valid:
        raise WorkerTransportError(error["code"], error["message"])
    verify_attestation(response, request, host_config)
    dispatch.acknowledged = True
    if not response.get("ok"):
        error = response.get("error") or {}
        raise WorkerTransportError(error.get("code", "execution_failed"), error.get("message"))
    return response


def _dispatch_read_only(host_id: str, executor: str, task: dict, *, concrete_model: Optional[str] = None,
                        timeout: Optional[float] = None) -> dict:
    """Dispatch one read-only execution (`local` inference or advisory
    `codex` or `glm`) to the worker on `host_id`, replacing the historical
    in-process `execute_local`/`execute_codex` calls from `run_task`
    (Stage 3, D1/D2: host selection was metadata because nothing between
    selection and execution actually read `route.host`). Every call —
    even one routed to this same host — crosses `estate_worker_client`, so
    `placement.attested` in the result is always backed by a real
    attestation, not an assumption that "local" means "here".

    Never raises: a transport, protocol or attestation failure comes back
    as `{"ok": False, "error": ..., "error_code": ...}` with `placement`
    still populated (`attested: False`), matching every other truthful-
    failure shape in this module. There is no retry on another host and
    no in-process fallback — the whole point of this seam is that a
    worker failure is reported as a worker failure, not silently absorbed
    by executing here instead.

    `placement.observed_host` (pre-Stage-6 review finding) carries the
    attested host id a `placement_mismatch` failure actually observed,
    when one was observed, distinct from `placement.executed_host` (which
    a mismatch always leaves `None` -- an observed-but-wrong host must
    never be treated as having executed anything)."""
    from src.estate_worker_client import WorkerTransportError, call_worker

    objective = task.get("objective")
    placement = {
        "routed_host": host_id, "executed_host": None, "attested": False, "transport": None,
        "observed_host": None,
    }
    activation_deadline = task.get("_activation_deadline")
    if activation_deadline is not None:
        # Internal bounded-continuation metadata, never an HTTP envelope
        # option. Clamp the existing worker timeout, including local retry.
        remaining = (datetime.fromisoformat(activation_deadline) - datetime.now(timezone.utc)).total_seconds()
        if remaining <= 1:
            return {"ok": False, "executed": False, "error_code": "activation_deadline_exhausted",
                    "error": "activation wall-clock budget exhausted", "placement": placement}
        available = (remaining - 1) / 2 if executor == "local" else remaining
        timeout = min(float(timeout or (60 if executor == "local" else 180)), available)
    try:
        host_cfg = _load_yaml("estate")
        host_entry = next((h for h in host_cfg.get("hosts", []) if h.get("id") == host_id), None)
        placement["transport"] = (host_entry.get("worker") or {}).get("transport") if host_entry else None
    except RoutingConfigError:
        pass

    if executor == "local":
        payload = {
            "kind": "local-inference",
            "model": concrete_model,
            "objective": objective,
            "timeout_s": float(timeout or 60.0),
        }
    elif executor in {"codex", "glm", "glm-flash", "claude"}:
        payload = {
            "kind": f"{executor}-readonly",
            "objective": objective if isinstance(objective, str) else str(objective),
            "timeout_s": float(timeout or 180.0),
        }
        repo_id = task.get("repo")
        if repo_id:
            payload["repo_id"] = repo_id
    else:
        return {
            "ok": False, "error": f"_dispatch_read_only does not support executor {executor!r}",
            "error_code": "bad_request", "placement": placement,
        }

    try:
        dispatch = task.get("_advisory_dispatch")
        deadline_s = payload["timeout_s"] + 15
        if dispatch is None:
            response = call_worker(host_id, "execute", payload, deadline_s=deadline_s)
        else:
            response = _call_owned_advisory(host_id, payload, dispatch, deadline_s=deadline_s)
    except WorkerTransportError as exc:
        placement["observed_host"] = exc.observed_host_id
        return {"ok": False, "error": str(exc), "error_code": exc.code, "placement": placement}

    result = dict(response["result"])
    attested_host = response["attestation"]["host_id"]
    placement["executed_host"] = None if result.get("executed") is False else attested_host
    placement["attested"] = attested_host == host_id
    result["placement"] = placement
    return result


def _dispatch_failure_actual_route(result: dict) -> Optional[str]:
    """`actual_route` telemetry for a failed `_dispatch_read_only()`
    result (pre-Stage-6 review finding). A placement mismatch — the
    worker attested as a different (or differently-fingerprinted) host
    than routed — carries that observed host id, so telemetry can
    distinguish "no worker answered at all" from "the wrong worker
    answered"; every other dispatch failure leaves this `None`, same as
    before this function existed."""
    if result.get("error_code") != "placement_mismatch":
        return None
    observed_host = (result.get("placement") or {}).get("observed_host")
    if not observed_host:
        return None
    return f"placement_mismatch:{observed_host}"


def _run_prepared_items(task: dict, route: dict, authority: Optional[dict]) -> dict:
    """One request, repo, parent scope and selected route. Authority is server-side only:
    exact preparation snapshots, context, calibrated Policy and evidenced certificate pairs.
    Request dictionaries can strengthen requirements, but cannot certify compatibility.
    """
    authority = authority or {}
    policy = authority.get("policy", _packets.Policy())
    raw, items, certified = task["prepared_items"], [], True
    verification = task.get("verification") or {}
    requirements = task.get("requirements") or {}
    try:
        if (type(raw) is not list or not 1 <= len(raw) <= 32 or not task.get("repo")
                or len(json.dumps(raw).encode("utf-8")) > 8 * 1024 * 1024):
            raise ValueError("invalid collection")
        names = ("independence_required", "fresh_context_required", "separate_adjudication_required")
        for controls in (requirements, verification):
            if any(name in controls and type(controls[name]) is not bool for name in (*names, "independent_model_required")):
                raise ValueError("unknown parent requirement")
        for data in raw:
            item = _packets.Item(**{"independence_required": None, **data})  # unknown fields refuse
            if _packets.validate_item(item):
                items.append(item)
                certified = False
                continue
            prepared = (authority.get("items") or {}).get(item.decision_id)
            trusted = (type(prepared) is _packets.Item and authority.get("repo") == task["repo"]
                       and authority.get("shared_context") == task.get("objective")
                       and json.dumps(asdict(prepared), sort_keys=True) == json.dumps(asdict(item), sort_keys=True))
            certified = certified and trusted
            flags = {}
            for name in names:
                required = (getattr(item, name) is True or requirements.get(name) is True
                            or verification.get(name) is True or getattr(prepared, name, None) is True)
                flags[name] = True if required else getattr(item, name)
                if name == "independence_required" and not trusted and not required:
                    flags[name] = None
            if verification.get("independent_model_required") is True or requirements.get("independent_model_required") is True:
                flags["independence_required"] = True
            items.append(replace(item, **flags))
        if len({i.parent_task for i in items}) != 1:
            raise ValueError("mixed scopes")
        groups = _packets.plan(items, policy, authority.get("certificates", ()) if certified else (),
                               datetime.now(timezone.utc), wait_seconds=0)
    except (TypeError, ValueError, AttributeError):
        groups = [_packets.Group((), _packets.Decision(_packets.NEEDS_PREPARATION, "invalid_prepared_items"))]
    submitted_ids = [d["decision_id"] for d in raw[:32] if type(d) is dict and type(d.get("decision_id")) is str] if type(raw) is list else []
    records = []
    for group in groups:
        item_ids = [i.decision_id for i in group.items] or submitted_ids
        records.append({
            "packet_id": str(uuid.uuid4()), "item_ids": item_ids, "item_count": len(item_ids),
            "outcome": group.decision.outcome, "reason": group.decision.reason, "detail": group.decision.detail,
            "estimated_net_reuse_tokens": group.decision.estimated_net_reuse_tokens,
            "policy_evidence_version": getattr(policy, "evidence_version", None),
        })
    code = route.get("escalation_reason") or "insufficient_capability"
    def reason():
        # "|" is escaped so no item text can contain the " |call=" delimiter that readers split on
        return code + " | sol_packet=" + json.dumps({"groups": records}, sort_keys=True).replace("|", "\\u007c")
    saved = _update_decision_outcome(route["decision_id"], status="needs_escalation", deterministic_gate="pending",
                                     escalation_reason=reason(), verification_outcome="pending")
    results, executions = {}, []
    if saved is not True:
        for record in records:
            record["persistence"] = "unconfirmed"
    else:
        for group, record in zip(groups, records):
            if group.decision.outcome not in (_packets.BATCH, _packets.SINGLE):
                continue
            try:
                prompt = _packets.compile_packet(group.items, record["packet_id"], task.get("objective") or "", ())
            except (TypeError, ValueError):
                record["result"] = "compilation_refused"
                continue
            result = _dispatch_advisory_call({**task, "objective": prompt}, route)
            executions.append(result)
            valid = result.get("ok") and (result.get("placement") or {}).get("executed_host") == route["route"]["host"]
            parsed = _packets.parse_results(group.items, result.get("output"))
            for ident, value in parsed.items():
                value = asdict(value) if type(value) is _packets.ItemResult else value
                results[ident] = {"result": value if valid else "dispatch_failed",
                                  "verification_outcome": "pending", "acceptance": "blocked"}
            record["results"] = {ident: "parsed" if valid and type(value) is _packets.ItemResult else value if valid else "dispatch_failed"
                                 for ident, value in parsed.items()}
    complete = len(results) == len(items) and bool(items) and all(type(r["result"]) is dict for r in results.values())
    if saved is True and _update_decision_outcome(route["decision_id"], status="needs_escalation" if complete else "blocked",
            deterministic_gate="pass" if complete else "fail", escalation_reason=reason(), verification_outcome="pending") is not True:
        for record in records:
            record["persistence"] = "unconfirmed"
    return {**route, "ok": False, "executed": bool(any((e.get("placement") or {}).get("executed_host") for e in executions)),
            "reason": reason(), "escalation_reason": reason(), "packet_results": results, "executions": executions,
            "deterministic_gate": "pass" if complete else "fail", "verification_outcome": "pending", "acceptance": "blocked"}


def run_task(task: dict, *, packet_authority: Optional[dict] = None) -> dict:
    """Closes the execution gap: `resolve_route()` alone only answers
    WHERE+WHAT, it never calls a model. `run_task()` routes first (same
    `resolve_route()`, unchanged — deterministic-first and parking/domain
    gates are untouched), then actually executes when the resolved
    executor is `local`. A `deterministic` route has no model to call and
    is returned as `executed: False` (there was nothing to execute — the
    route itself already is the answer, same as before this function
    existed).

    P12.3: a `needs_escalation` route (typically an unbound/unavailable
    local capability, e.g. `code-strong`) is executed against the
    provider-neutral paid worker (`execute_codex`, currently the only
    paid mechanism with a live host-local credential — see
    `_codex_available`) only when the caller opts in via
    `task["routing"]["allow_paid_escalation"]: true`. This is
    evidence-triggered escalation, not automatic paid fallback for every
    routine task (invariant 11, escalation_triggers in
    config/routing.yaml) — a caller that does not ask for paid escalation
    still gets the prior honest `executed: False` result. Preserves the
    economic ladder (deterministic -> qualified local -> paid): this
    branch is only reached once the local route has already failed.

    The deterministic gate applied to a local execution result is
    intentionally minimal and does not fabricate a quality floor (that
    would need real benchmark evidence, per config/models.yaml's own
    convention) — it only checks the model actually returned a non-empty
    response, the cheapest real signal available before any task-specific
    verification exists.

    `task["objective"]` accepts a plain string (unchanged) or an
    OpenAI-style multimodal content list (P12.2) — see `execute_local`'s
    docstring. All current capability aliases, including `vision`, now
    traverse this one route/job/telemetry path; a caller no longer needs
    to bypass to `resolve_route()` + `llm_call` directly for image input.

    `routing.mode: implementation` selects the separate Codex workspace-
    write lane only after this host proves it already holds a live repo
    lease. Missing repo, path, host identity, or lease fails closed; the
    advisory paid lane above remains unchanged when mode is absent.
    """
    task = dict(task)
    if not task.get("recommended_route"):
        from src.delegation_preflight import recommended_lane_for_task
        task["recommended_route"] = recommended_lane_for_task(task)
    route = resolve_route(task)
    executor = (route.get("route") or {}).get("executor")
    if task.get("prepared_items") is not None and not (
            executor == "none" and route.get("decision_id") and task.get("objective") is not None
            and (task.get("routing") or {}).get("allow_paid_escalation")):
        return {**route, "ok": False, "executed": False,
                "execution_error": "prepared items require the read-only advisory lane"}
    if executor != "local":
        routing = task.get("routing") or {}
        allow_paid = routing.get("allow_paid_escalation")
        implementation_mode = routing.get("mode") == "implementation"
        if route.get("route", {}).get("executor") == "none" and route.get("decision_id") \
                and allow_paid and (task.get("objective") is not None):
            explicit_provider = routing.get("paid_provider")
            provider_choice = (
                _resolve_paid_provider(route["route"].get("model_alias")) if explicit_provider is None else
                _resolve_paid_provider(route["route"].get("model_alias"), explicit_provider=explicit_provider))
            provider_name = provider_choice.get("provider")
            provider_functions = (
                _PAID_PROVIDER_WRITE_FUNCTION_NAMES if implementation_mode
                else _PAID_PROVIDER_FUNCTION_NAMES
            )
            provider_fn_name = provider_functions.get(provider_name)
            provider_fn = globals().get(provider_fn_name) if provider_fn_name else None
            if implementation_mode and provider_name in {"glm", "glm-flash"}:
                return {**route, "ok": False, "executed": False,
                        "error_code": "provider_unqualified",
                        "execution_error": f"provider {provider_name!r} has no qualified write route"}
            if provider_name is None or provider_fn is None:
                return {**route, "executed": False, "execution_error": provider_choice.get(
                    "reason", f"paid provider {provider_name!r} has no "
                    f"{'write ' if implementation_mode else ''}implementation",
                )}
            objective = task.get("objective")
            paid_objective = objective if isinstance(objective, str) else str(objective)
            executor_name = provider_name
            paid_error = provider_failure = None
            paid_host = route["route"].get("host")
            paid_entry = next((h for h in (route.get("hosts_checked") or []) if h.get("host_id") == paid_host), None) or {}
            if not implementation_mode and provider_name not in (paid_entry.get("qualified_executors") or []):
                # Stage 5 rule, enforced for the paid lane too (Stage 7
                # finding 2): never dispatch an executor not qualified on
                # route.host.
                _update_decision_outcome(
                    route["decision_id"], status="blocked", deterministic_gate="fail",
                    escalation_reason="worker_failed", verification_outcome="fail",
                )
                return {**route, "ok": False, "executed": False,
                        "execution_error": f"executor {provider_name!r} not qualified on {paid_host!r}",
                        "error_code": "provider_unqualified", "escalation_reason": "worker_failed"}
            if not implementation_mode and provider_name in {"glm", "glm-flash"}:
                from src.estate_worker_client import WorkerTransportError, worker_health
                readiness_error = None
                try:
                    if not (worker_health(paid_host).get(provider_name) or {}).get("available"):
                        readiness_error = "provider_unavailable"
                except WorkerTransportError as exc:
                    readiness_error = exc.code
                if readiness_error:
                    _update_decision_outcome(
                        route["decision_id"], status="blocked", deterministic_gate="fail",
                        escalation_reason="worker_failed", verification_outcome="fail",
                    )
                    return {**route, "ok": False, "executed": False,
                            "execution_error": f"{provider_name!r} readiness on {paid_host!r}: {readiness_error}",
                            "error_code": readiness_error, "escalation_reason": "worker_failed"}
            if implementation_mode:
                if task.get("prepared_items") is not None:
                    return {**route, "ok": False, "executed": False,
                            "execution_error": "prepared items require the read-only advisory lane"}
                executor_name = f"{provider_name}-write"
                error = None
                repo_id = task.get("repo")
                # Stage 6: the write executes on route.host through its
                # worker. The lease holder must BE route.host (D4 restated),
                # and codex-write must be qualified there -- never a
                # fallback to this backend host.
                host_id = route["route"].get("host")
                host_entry = next((h for h in (route.get("hosts_checked") or [])
                                   if h.get("host_id") == host_id), None) or {}
                if not repo_id:
                    error = "implementation mode requires task.repo and an existing active write lease"
                elif host_id is None:
                    error = "implementation route has no host"
                elif "codex-write" not in (host_entry.get("qualified_executors") or []):
                    error = f"executor 'codex-write' not qualified on {host_id!r}"
                else:
                    from src.estate_write_lane import _lease_authority
                    authority = _lease_authority(repo_id, host_id)
                    if not authority["ok"]:
                        error = authority["error"]
                if error:
                    _update_decision_outcome(
                        route["decision_id"], status="blocked", deterministic_gate="fail",
                        escalation_reason="write_lease_missing", escalated=True,
                        verification_outcome="fail",
                    )
                    return {
                        **route, "ok": False, "executed": False,
                        "execution_error": error,
                        "escalation_reason": "write_lease_missing",
                        "verification_outcome": "fail",
                    }
                result = provider_fn(paid_objective, repo_id=repo_id, host_id=host_id,
                                      decision_id=route["decision_id"],
                                      subject=task.get("subject"), head_sha=task.get("head_sha"), function=task.get("function"))
                if result.get("authority_denied"):
                    _update_decision_outcome(
                        route["decision_id"], status="blocked", deterministic_gate="fail",
                        escalation_reason="write_lease_missing", escalated=True,
                        verification_outcome="fail",
                    )
                    return {
                        **route, "ok": False, "executed": False,
                        "execution_error": result["error"],
                        "escalation_reason": "write_lease_missing",
                        "verification_outcome": "fail",
                    }
                if result.get("ok") is False and result.get("error_code"):
                    # Admission refusal under the S6.1 table (unresolved /
                    # unfinalized / lost execution, dirty worktree):
                    # truthful, with the blocking execution and next action.
                    _update_decision_outcome(
                        route["decision_id"], status="blocked", deterministic_gate="fail",
                        escalation_reason="write_lease_missing", escalated=True,
                        verification_outcome="fail",
                    )
                    return {
                        **route, "ok": False, "executed": False,
                        "execution_error": result.get("error"), "execution": result,
                        "escalation_reason": "write_lease_missing", "verification_outcome": "fail",
                    }
                if result.get("lifecycle_state") in ("accepted", "running"):
                    # Durable execution still in flight past
                    # execute_codex_write_durable's bounded wait -- the
                    # outcome is not decided yet, so no
                    # _update_decision_outcome call here:
                    # execute_codex_write_durable's own background
                    # thread records the final decision outcome once it
                    # actually finishes, the same code path a fast
                    # completion below already went through.
                    reason = (
                        f"implementation-mode Codex execution accepted on {route['route']['host']} "
                        "under the active repo lease -- poll GET /api/estate/run/{execution_id} "
                        "for the terminal result"
                    )
                    return {
                        **route, "ok": True, "executed": True, "execution": result,
                        "execution_id": result["execution_id"],
                        "dispatch": result.get("dispatch"), "next_action": result.get("next_action"),
                        "deterministic_gate": "pending", "verification_outcome": "pending",
                        "escalation_reason": None, "reason": reason,
                    }
            else:
                if task.get("prepared_items") is not None and provider_name in {"glm", "glm-flash"}:
                    return {**route, "ok": False, "executed": False, "error_code": "provider_unqualified",
                            "execution_error": "GLM prepared-item dispatch is not qualified"}
                if task.get("prepared_items") is not None:
                    return _run_prepared_items(task, route, packet_authority)
                # Dispatched to the worker on route['route']['host'] rather
                # than called in-process (Stage 3, D2): the worker resolves
                # `task['repo']` to a real path on *its own* host (see
                # `_verb_execute` -> `resolve_repo_path`), which is what
                # actually grounds a repo-aware task now that host
                # selection can name a host other than this backend.
                result = _dispatch_advisory_call(task, route, provider_name)
                paid_error = result.get("error_code") if provider_name in {"glm", "glm-flash"} else None
                provider_failure = paid_error if paid_error in {
                    "auth_failed", "quota_exhausted", "rate_limited", "provider_unavailable",
                } else None
                if (result.get("placement") or {}).get("executed_host") is None:
                    # Same truthful-failure requirement as the local
                    # branch below: a transport/protocol/pre-execution
                    # worker failure with no attested execution host must
                    # never be reported as executed (Stage 3 review
                    # finding). The implementation-mode (codex-write)
                    # branch above has its own terminal/durable result
                    # shapes and is not affected by this guard. This is a
                    # post-route dispatch failure, not a pre-execution
                    # admission/authority refusal, so the recorded status
                    # is `failed` (routing succeeded; dispatch did not),
                    # matching the write-lease/qualification checks
                    # elsewhere in this function that correctly stay
                    # `blocked` because they never reach dispatch at all.
                    actual_route = _dispatch_failure_actual_route(result)
                    _update_decision_outcome(
                        route["decision_id"], status="failed", deterministic_gate="fail",
                        escalation_reason=provider_failure or "worker_failed", verification_outcome="fail",
                        actual_route=actual_route,
                    )
                    return {
                        **route, "ok": False, "executed": False,
                        "execution": result,
                        "execution_error": result.get("error"),
                        **({"error_code": paid_error} if paid_error else {}),
                        "deterministic_gate": "fail",
                        "escalation_reason": provider_failure or "worker_failed",
                        "verification_outcome": "fail",
                        "placement": result.get("placement"),
                    }
            gate = "pass" if result.get("ok") and (result.get("output") or "").strip() else "fail"
            escalation = "insufficient_capability" if gate == "pass" else "worker_failed"
            if provider_failure:
                escalation = provider_failure
            if not implementation_mode:
                _update_decision_outcome(
                    route["decision_id"],
                    status="complete" if gate == "pass" else "failed",
                    deterministic_gate=gate,
                    latency_ms=result.get("latency_ms"),
                    escalation_reason=escalation,
                    executor=executor_name,
                    escalated=True,
                    actual_route=executor_name,
                    verification_outcome=gate,
                    executed_host_id=(result.get("placement") or {}).get("executed_host"),
                    concrete_model=result.get("concrete_model"),
                )
            # implementation_mode, terminal within execute_codex_write_durable's
            # wait_timeout: the decision outcome was already recorded by
            # its background thread (see above), so only the response is
            # built here -- recording it again would be a duplicate write.
            reason = (
                f"local capability was insufficient; {executor_name} executed on "
                f"{route['route']['host']}" + (" under the active repo lease" if implementation_mode else " read-only")
            )
            route = {
                **route, "ok": gate == "pass", "reason": reason,
                "route": {
                    **route["route"], "executor": executor_name,
                    "concrete_model": (result.get("concrete_model") or provider_choice["concrete_model_label"])
                    if provider_name == "codex" else result.get("concrete_model"),
                    "reason": reason,
                },
            }
            return {
                **route, "executed": True, "execution": result,
                **({"error_code": paid_error} if paid_error else {}),
                "execution_id": result.get("execution_id"),
                "deterministic_gate": gate, "verification_outcome": gate,
                "escalation_reason": escalation,
                "placement": result.get("placement"),
            }
        return {**route, "executed": False}

    concrete_model = route["route"]["concrete_model"]
    objective = task.get("objective")
    if not objective:
        return {**route, "executed": False, "execution_error": "no objective provided to execute"}

    host_entry = next(
        (h for h in (route.get("hosts_checked") or []) if h.get("host_id") == route["route"]["host"]), None,
    )
    if "local" not in ((host_entry or {}).get("qualified_executors") or []):
        # Defence in depth: _select_host already only returns "local" for a
        # host with "local" in its qualified_executors, so this only fires
        # if config changed between resolve_route() and here, or a caller
        # reached this point through some other path.
        _update_decision_outcome(
            route["decision_id"], status="blocked", deterministic_gate="fail",
            escalation_reason="worker_failed", verification_outcome="fail",
        )
        return {
            **route, "ok": False, "executed": False,
            "execution_error": f"executor 'local' not qualified on {route['route']['host']!r}",
            "escalation_reason": "worker_failed",
        }

    result = _dispatch_read_only(route["route"]["host"], "local", task, concrete_model=concrete_model, timeout=60.0)
    attested_host = (result.get("placement") or {}).get("executed_host")
    if attested_host is None:
        # Transport/protocol/pre-execution worker failure: no host ever
        # attested it actually ran this task, so `executed` must be
        # false, not a hollow true covering for a dispatch that never
        # happened (Stage 3 review finding). Routing itself succeeded --
        # this is a post-route dispatch failure -- so the recorded
        # status is `failed`, not `blocked` (which stays reserved for
        # pre-execution admission/authority refusals that never reach
        # dispatch, e.g. the qualified_executors check above).
        actual_route = _dispatch_failure_actual_route(result)
        _update_decision_outcome(
            route["decision_id"], status="failed", deterministic_gate="fail",
            escalation_reason="worker_failed", verification_outcome="fail",
            actual_route=actual_route,
        )
        return {
            **route, "ok": False, "executed": False,
            "execution": result,
            "execution_error": result.get("error"),
            "deterministic_gate": "fail",
            "escalation_reason": "worker_failed",
            "verification_outcome": "fail",
            "placement": result.get("placement"),
        }

    gate = "pass" if result.get("ok") and (result.get("output") or "").strip() else "fail"
    _update_decision_outcome(
        route["decision_id"],
        status="complete" if gate == "pass" else "failed",
        deterministic_gate=gate,
        latency_ms=result.get("latency_ms"),
        escalation_reason=None if gate == "pass" else "worker_failed",
        actual_route="local",
        verification_outcome=gate,
        executed_host_id=attested_host,
    )
    return {
        **route, "executed": True, "execution": result,
        "deterministic_gate": gate, "verification_outcome": gate,
        "escalation_reason": None if gate == "pass" else "worker_failed",
        "placement": result.get("placement"),
    }


# Stage 6 control-plane write lane (plan §6.0). Imported last: the module
# reads this one's helpers at call time.
from src.estate_write_lane import (  # noqa: E402
    execute_write_via_worker,
    finalize_execution,
    get_estate_execution,
    push_finalized_execution,
    reconcile_stale_estate_executions,
    recover_execution_lease,
)


# Research requests have an explicit finite response space. They do not enter
# run_task's generative fallback or acquire repository write authority.
_SYSTEM_ONE_TASKS = {
    "next-action": {"choice"},
    "information-gain": {"noul"},
    "escalation": {"noul"},
    "paper-triage": {"choice", "rank"},
    "closest-prior": {"choice", "rank"},
    "claim-ceiling-risk": {"score"},
    "attribution-risk": {"noul"},
    "stopping": {"noul"},
    "contract-adherence": {"choice", "score", "noul"},
    "best-of-n": {"choice", "rank"},
}
_RESEARCH_ACTIONS = frozenset({
    "counterexample-search", "closest-prior-search", "search", "comparator-check",
    "industrial-comparator-search", "extract", "attribution-check", "synthesise", "verify", "stop",
})


def research_decision_providers() -> dict:
    """Return configured native capabilities and switches without probing providers."""
    adapters = _load_yaml("models").get("system_one", {}).get("adapters", {})
    return {provider: {"enabled": entry.get("enabled") is True, "placement": entry["placement"],
                       "primitives": list(entry["primitives"])} for provider, entry in adapters.items()}


def research_decision(task_class, decision, *, parent_run_id, profile="contribution",
                      overrides=None, language="en", max_latency_ms=1000,
                      high_consequence=False, conflicting_evidence=False,
                      verification_required=False, max_brier=1.0, min_accuracy=0.0):
    """Request advisory prioritisation with held-out, host-scoped bindings.

    Trusted research callers construct the finite request and supply the
    consequence flags from their governed workflow. This entry point does
    not execute actions, record evidence decisions or invoke hosted Jev.
    """
    from src.system_one import CONTRACT, Decision, DecisionError, configured_adapter, derive_behaviour, tuner_vector

    if not isinstance(task_class, str) or task_class not in _SYSTEM_ONE_TASKS or not isinstance(decision, Decision):
        raise DecisionError("Expected a recognised research task class and a typed Decision")
    if decision.primitive not in _SYSTEM_ONE_TASKS[task_class]:
        raise DecisionError("Primitive is unsupported for this research task")
    if task_class == "next-action" and set(decision.keys) - _RESEARCH_ACTIONS:
        raise DecisionError("Next-action recommendations require recognised research workflow steps")
    if not isinstance(parent_run_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", parent_run_id):
        raise DecisionError("A bounded parent run identifier is required")
    if type(max_latency_ms) is not int or max_latency_ms <= 0:
        raise DecisionError("A positive millisecond budget is required")
    if not 0 <= max_brier <= 1 or not 0 <= min_accuracy <= 1:
        raise DecisionError("Expected quality constraints in [0, 1]")
    tuners = tuner_vector(_load_yaml("system-one-tuners"), profile, overrides)
    behaviour = derive_behaviour(tuners)
    spec = _load_yaml("models").get("system_one", {})
    answer = None
    route = None
    if high_consequence or conflicting_evidence or verification_required:
        reason = "governed_verification_required"
    else:
        reason = "no_adequate_system_one_route"
        bindings = [item for item in spec.get("bindings", ()) if item.get("task_class") == task_class]
        if bindings:
            host = current_host_id()
            hosts = {item["host_id"]: item for item in eligible_hosts() if item["eligible"]}
            eligible = []
            for item in bindings:
                adapter = spec.get("adapters", {}).get(item.get("provider"), {})
                if (host is None or host not in hosts or item.get("host") != host
                        or adapter.get("enabled") is not True or adapter.get("placement") != "local"
                        or item.get("primitive") != decision.primitive
                        or decision.primitive not in adapter.get("primitives", ())
                        or item.get("contract") != CONTRACT or language not in item.get("languages", ())
                        or decision.size_bytes > item.get("max_request_bytes", 0)
                        or not item.get("min_options", 256) <= len(decision.keys) <= item.get("max_options", 0)
                        or not 0 < item.get("p95_latency_ms", 0) <= max_latency_ms
                        or not 0 <= item.get("brier", -1) <= min(max_brier, item.get("brier_ceiling", -1))
                        or not max(min_accuracy, item.get("accuracy_floor", 2)) <= item.get("accuracy", -1) <= 1
                        or not 1 / len(decision.keys) <= item.get("min_confidence", 0) <= 1
                        or "local" not in hosts[host].get("qualified_executors", ())
                        or item.get("reviewed") is not True or not item.get("held_out_evidence")):
                    continue
                eligible.append((item, adapter))
            if eligible:
                route, adapter = min(eligible, key=lambda pair: (
                    pair[0]["p95_latency_ms"], pair[0]["brier"], -pair[0]["accuracy"], pair[0]["provider"],
                ))
                try:
                    native = configured_adapter(route["provider"], adapter["placement"], adapter["primitives"],
                                                route["model"], route["checkpoint"], route["endpoint"])
                    answer = native.decide(decision, timeout=max_latency_ms / 1000)
                    reason = answer.escalation_reason
                    if answer.latency_ms > max_latency_ms:
                        reason = "latency_budget_exceeded"
                except DecisionError as exc:
                    reason = str(exc)

    confidence_floor = route["min_confidence"] if route else None
    continuation = behaviour["continuation_threshold"]
    priorities = {}
    selected = None
    if answer and reason is None:
        if answer.confidence < confidence_floor or list(answer.probabilities.values()).count(answer.confidence) > 1:
            reason = "low_confidence"
        else:
            priorities = dict(answer.probabilities)
            if task_class == "next-action":
                for action, pressure in (
                    ("counterexample-search", behaviour["counterexample_pressure"]),
                    ("closest-prior-search", behaviour["closest_prior_pressure"]),
                    ("search", behaviour["search_breadth"]),
                    ("comparator-check", behaviour["comparator_scrutiny"]),
                    ("industrial-comparator-search", tuners["industrial_grounding"]),
                    ("verify", behaviour["claim_conservatism"]),
                ):
                    if action in priorities:
                        priorities[action] *= 0.75 + 0.5 * pressure
            selected = max(priorities, key=priorities.__getitem__)
            if answer.probabilities[selected] < confidence_floor:
                reason, selected = "low_confidence_after_prioritisation", None
            elif (task_class == "information-gain" and decision.primitive == "noul"
                  and answer.probabilities["true"] < continuation):
                reason, selected = "continuation_threshold_not_met", None

    decision_id = _record_decision({"task_class": f"research-system-one:{task_class}"},
                                   host_id=route["host"] if route else None,
                                   executor="system-one" if route else "none", model_alias=None,
                                   concrete_model=answer.model if answer else None,
                                   status="escalated" if reason else "advisory")
    trace = {
        "decision_id": decision_id, "parent_run_id": parent_run_id, "task_class": task_class,
        "profile": profile, "tuner_version": 1, "tuner_vector": tuners, "decision_contract": CONTRACT,
        "role": "verifier" if task_class in {"contract-adherence", "claim-ceiling-risk", "attribution-risk"} else "planner",
        "provider": route.get("provider") if route else None,
        "model": answer.model if answer else None, "checkpoint": answer.checkpoint if answer else None,
        "candidate_set_hash": decision.candidate_hash,
        "probabilities": [answer.probabilities[key] for key in decision.keys] if answer else None,
        "selected_action": decision.keys.index(selected) if selected is not None else None,
        "thresholds": {"confidence": confidence_floor, "continuation": continuation},
        "gate_flags": {"high_consequence": bool(high_consequence), "conflicting_evidence": bool(conflicting_evidence),
                       "verification_required": bool(verification_required)},
        "placement": answer.placement if answer else None,
        "latency_ms": answer.latency_ms if answer else None, "usage": answer.usage if answer else None,
        "estimated_cost_usd": answer.estimated_cost_usd if answer else None,
        "downstream_outcome": None, "verifier_agreement": None, "human_agreement": None,
    }
    stored = _update_decision_outcome(
        decision_id, status="escalated" if reason else "advisory", deterministic_gate="typed_decision",
        latency_ms=round(answer.latency_ms) if answer else None, escalated=reason is not None,
        escalation_reason=(reason or "advisory") + " |system_one=" + json.dumps(trace, separators=(",", ":")),
    )
    if selected is not None and not stored:
        reason, selected = "decision_telemetry_unavailable", None
        trace["selected_action"] = None
    ranked = sorted(priorities, key=priorities.__getitem__, reverse=True) if selected is not None else []
    return {"answer": answer, "selected": selected, "ranked": ranked, "advisory_only": True,
            "escalation_reason": reason, "telemetry": trace, "telemetry_persisted": stored}


def record_research_decision_outcome(decision_id: str, parent_run_id: str, *,
                                     downstream_outcome=None, verifier_agreement=None, human_agreement=None) -> bool:
    """Attach observed outcomes from trusted callers to the original advisory trace."""
    from core.database import RoutingDecision, get_db_session
    from src.system_one import CONTRACT, DecisionError

    if downstream_outcome not in (None, "used", "overridden", "rejected", "escalated"):
        raise DecisionError("Unknown downstream outcome")
    if any(value is not None and type(value) is not bool for value in (verifier_agreement, human_agreement)):
        raise DecisionError("Agreement must be observed as a boolean")
    observed = {"downstream_outcome": downstream_outcome, "verifier_agreement": verifier_agreement,
                "human_agreement": human_agreement}
    with get_db_session() as db:
        row = db.get(RoutingDecision, decision_id, with_for_update=True)
        if row is None or not row.task_class.startswith("research-system-one:"):
            return False
        prior = row.escalation_reason or ""
        prefix, separator, encoded = prior.partition(" |system_one=")
        if not separator:
            return False
        try:
            trace = json.loads(encoded)
        except ValueError:
            return False
        if not isinstance(trace, dict):
            return False
        if trace.get("parent_run_id") != parent_run_id or trace.get("decision_contract") != CONTRACT:
            return False
        if downstream_outcome == "used" and trace.get("selected_action") is None:
            return False
        for key, value in observed.items():
            if value is not None:
                if trace.get(key) is not None and trace[key] != value:
                    return False
                trace[key] = value
        updated = prefix + separator + json.dumps(trace, separators=(",", ":"))
        # Compare and swap covers SQLite, where SELECT FOR UPDATE is ignored.
        changed = db.query(RoutingDecision).filter(RoutingDecision.id == decision_id,
                                                   RoutingDecision.escalation_reason == prior).update(
            {RoutingDecision.escalation_reason: updated}, synchronize_session=False)
        return changed == 1
