import json
import os
import sys
from datetime import datetime, timezone

import pytest

from core import database as cdb
from src import estate_router
from tests.helpers.sqlite_db import make_temp_sqlite

# Verbatim from the GLM launcher on 2026-12-15 while the weekly limit was exhausted.
ACCOUNT_LIMIT = ("API Error: Request rejected (429) · [1310][Weekly/Monthly Limit Exhausted. "
                 "Your limit will reset at 2026-12-20 20:14:26][2026121607001]")
NOW = datetime(2026, 12, 15, 22, 11, 9, tzinfo=timezone.utc)


@pytest.fixture
def glm_health_db(monkeypatch):
    session, engine, handle = make_temp_sqlite(cdb.Base.metadata)
    monkeypatch.setattr(cdb, "SessionLocal", session)
    monkeypatch.setenv("DATABASE_URL", "test-only")
    yield
    engine.dispose()
    os.unlink(handle.name)


def _launcher(tmp_path, monkeypatch, response):
    launcher = tmp_path / "claude-glm"
    launcher.write_text(f"#!{sys.executable}\nimport sys\nprint({json.dumps(response)!r})\nsys.exit(1)\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(estate_router, "_glm_launcher_path", lambda: launcher)


def _error_result(result, status=429):
    return {"type": "result", "subtype": "success", "is_error": True, "api_error_status": status,
            "api_error_type": "rate_limit_error", "result": result}


def test_account_limit_is_quota_with_the_stated_reset(tmp_path, monkeypatch, glm_health_db):
    _launcher(tmp_path, monkeypatch, _error_result(ACCOUNT_LIMIT))

    result = estate_router.execute_glm("Review the patch", timeout=5)

    assert result["ok"] is False and result["error_code"] == "quota_exhausted"
    assert result["error"] == "GLM account limit exhausted; try again at 2026-12-20 20:14:26"
    health = estate_router.provider_allows_dispatch("glm")
    assert health["state"] == "quota_exhausted" and health["allowed"] is False


def test_stated_reset_replaces_the_fifteen_minute_retry():
    result = {"provider": "glm", "ok": False, "error_code": "quota_exhausted",
              "error": "GLM account limit exhausted; try again at 2026-12-20 20:14:26"}

    health = estate_router._provider_outcome(result, NOW, host_tz=timezone.utc)

    assert health["state"] == "quota_exhausted"
    assert health["retry_after"] == "2026-12-20T20:14:00+00:00"
    assert health["retry_after_assumed"] is False


def test_a_reset_beyond_seven_days_is_capped():
    result = {"provider": "glm", "ok": False, "error_code": "quota_exhausted",
              "error": "GLM account limit exhausted; try again at 2027-03-01 20:14:26"}

    health = estate_router._provider_outcome(result, NOW, host_tz=timezone.utc)

    assert health["retry_after"] == "2026-12-22T22:11:09+00:00"


@pytest.mark.parametrize("text,status", [
    ("API Error: Request rejected (429) · rate limited, retry later", 429),
    ("usage limit reached", 429),
    (ACCOUNT_LIMIT, 500),
    ("[1310][Weekly/Monthly Limit Exhausted. Your limit will reset at tomorrow]", 429),
])
def test_other_rejections_keep_their_classification(tmp_path, monkeypatch, glm_health_db, text, status):
    _launcher(tmp_path, monkeypatch, _error_result(text, status))

    result = estate_router.execute_glm("Review the patch", timeout=5)

    assert result["error_code"] == ("rate_limited" if status == 429 else "nonzero_exit")
    assert "try again at" not in result["error"]


@pytest.mark.parametrize("text", [None, 5, "", "[1310][Limit Exhausted reset at 2026-12-20 20:14:26", "[1311][Limit Exhausted. reset at 2026-12-20 20:14:26]"])
def test_helper_ignores_anything_but_the_providers_own_wording(text):
    assert estate_router._glm_account_limit_reset(text) is None


def test_helper_reads_the_stamp_from_the_verbatim_message():
    assert estate_router._glm_account_limit_reset(ACCOUNT_LIMIT) == "2026-12-20 20:14:26"
