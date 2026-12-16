import json
from datetime import datetime, timedelta, timezone

import pytest

from src import estate_router
from tests.test_glm_readonly_provider import _launcher, glm_health_db  # noqa: F401

# Verbatim from the GLM launcher on 2026-12-15 while the weekly or monthly limit was exhausted. The stamp's zone is
# not stated; it is read as UTC+8, inferred from the request id in the same message (the server clock).
ACCOUNT_LIMIT = ("API Error: Request rejected (429) · [1310][Weekly/Monthly Limit Exhausted. "
                 "Your limit will reset at 2026-12-20 20:14:26][202612160700133d3b456738104ad2]")
NOW = datetime(2026, 12, 15, 22, 11, 9, tzinfo=timezone.utc)
SERVER_ZONE = timezone(timedelta(hours=8))


def _body(result, status=429):
    response = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": status,
                "api_error_type": "rate_limit_error", "result": result}
    return f"import sys\nprint({json.dumps(response)!r})\nsys.exit(1)"


def _message(reset):
    return ("API Error: Request rejected (429) · [1310][Weekly/Monthly Limit Exhausted. "
            f"Your limit will reset at {reset.astimezone(SERVER_ZONE):%Y-%m-%d %H:%M:%S}][202612160700133d]")


def _as_utc(stamp):
    # Read the stamp with the host offset in force now, exactly as the shared parser does.
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(
        tzinfo=datetime.now().astimezone().tzinfo).astimezone(timezone.utc)


def test_account_limit_records_the_stated_reset_not_a_fifteen_minute_retry(tmp_path, monkeypatch, glm_health_db):
    reset = datetime.now(timezone.utc) + timedelta(days=3)
    _launcher(tmp_path, monkeypatch, _body(_message(reset)))

    result = estate_router.execute_glm("Review the patch", timeout=5)

    assert result["ok"] is False and result["error_code"] == "quota_exhausted"
    assert result["error"].startswith("GLM account limit exhausted; try again at ")
    health = estate_router.provider_allows_dispatch("glm")
    assert health["state"] == "quota_exhausted" and health["allowed"] is False
    assert health["retry_after_assumed"] is False
    retry = datetime.fromisoformat(health["retry_after"])
    # The message carries whole seconds, so compare at that resolution.
    assert reset.replace(microsecond=0) <= retry <= reset + timedelta(minutes=1, seconds=1)


def test_a_reset_already_past_waits_an_hour_not_fifteen_minutes(tmp_path, monkeypatch, glm_health_db):
    # The provider still reports the limit but names a reset that has passed (a wrong zone inference): probing
    # every 15 minutes until the real reset is what this change exists to stop.
    _launcher(tmp_path, monkeypatch, _body(_message(datetime.now(timezone.utc) - timedelta(hours=1))))
    before = datetime.now(timezone.utc)

    result = estate_router.execute_glm("Review the patch", timeout=5)

    assert result["ok"] is False and result["error_code"] == "quota_exhausted"
    assert "try again at" not in result["error"]
    health = estate_router.provider_allows_dispatch("glm")
    assert health["state"] == "quota_exhausted" and health["allowed"] is False
    # Our own wait, not a reset the provider stated, so it must not be reported as stated.
    assert health["retry_after_assumed"] is True
    retry = datetime.fromisoformat(health["retry_after"])
    assert before + timedelta(minutes=59) <= retry <= datetime.now(timezone.utc) + timedelta(hours=1, minutes=1)


def test_stamp_is_read_in_the_provider_zone_and_rounded_up_to_the_minute():
    stamp = estate_router._glm_account_limit_reset(ACCOUNT_LIMIT, now=NOW)

    assert _as_utc(stamp) == datetime(2026, 12, 20, 12, 15, tzinfo=timezone.utc)


def test_a_stamp_that_passed_seconds_ago_is_not_accepted_by_rounding():
    # 12:14:26 UTC has passed at 12:14:40, even though rounding it up would give a minute that has not.
    now = datetime(2026, 12, 20, 12, 14, 40, tzinfo=timezone.utc)

    assert estate_router._glm_account_limit_reset(ACCOUNT_LIMIT, now=now) == estate_router._GLM_RESET_PASSED


def test_a_passed_reset_is_an_assumed_one_hour_wait_in_the_outcome():
    result = {"provider": "glm", "ok": False, "error_code": "quota_exhausted",
              "error": "GLM account limit exhausted; its " + estate_router._GLM_RESET_PASSED}

    health = estate_router._provider_outcome(result, NOW, host_tz=timezone.utc)

    assert health["state"] == "quota_exhausted" and health["retry_after_assumed"] is True
    assert datetime.fromisoformat(health["retry_after"]) == NOW + timedelta(hours=1)


def test_a_stamp_without_seconds_is_not_rounded():
    text = ACCOUNT_LIMIT.replace("20:14:26", "20:14")

    assert _as_utc(estate_router._glm_account_limit_reset(text, now=NOW)) == datetime(2026, 12, 20, 12, 14, tzinfo=timezone.utc)


def test_stated_reset_replaces_the_fifteen_minute_retry():
    stamp = estate_router._glm_account_limit_reset(ACCOUNT_LIMIT, now=NOW)
    result = {"provider": "glm", "ok": False, "error_code": "quota_exhausted",
              "error": f"GLM account limit exhausted; try again at {stamp}"}

    health = estate_router._provider_outcome(result, NOW, host_tz=datetime.now().astimezone().tzinfo)

    assert health["state"] == "quota_exhausted" and health["retry_after_assumed"] is False
    assert datetime.fromisoformat(health["retry_after"]) == datetime(2026, 12, 20, 12, 15, tzinfo=timezone.utc)


def test_a_reset_beyond_seven_days_is_capped():
    result = {"provider": "glm", "ok": False, "error_code": "quota_exhausted",
              "error": "GLM account limit exhausted; try again at 2027-03-01 20:14"}

    health = estate_router._provider_outcome(result, NOW, host_tz=timezone.utc)

    assert health["retry_after"] == "2026-12-22T22:11:09+00:00"


@pytest.mark.parametrize("text,status", [
    ("API Error: Request rejected (429) · rate limited, retry later", 429),
    ("usage limit reached", 429),
    (ACCOUNT_LIMIT, 500),
    ("[1310][Weekly/Monthly Limit Exhausted. Your limit will reset at tomorrow]", 429),
])
def test_other_rejections_keep_their_classification(tmp_path, monkeypatch, glm_health_db, text, status):
    _launcher(tmp_path, monkeypatch, _body(text, status))

    result = estate_router.execute_glm("Review the patch", timeout=5)

    assert result["error_code"] == ("rate_limited" if status == 429 else "nonzero_exit")
    assert "try again at" not in result["error"]


@pytest.mark.parametrize("text", [
    None, 5, "", "[1310][Limit Exhausted reset at 2026-12-20 20:14:26", "[1311][Limit Exhausted. reset at 2026-12-20 20:14:26]",
    "[1310][Limit Exhausted. reset at 2026-13-45 20:14:26]",
    "[1310][Limit Exhausted. reset at 0001-01-01 00:00:00]",
    "[1310][Limit Exhausted. reset at 9999-12-31 23:59:59]",
    "echoed text [note] " + ACCOUNT_LIMIT.split("· ")[1],
    "x" * 100 + ACCOUNT_LIMIT.split("· ")[1],
])
def test_helper_only_accepts_the_expected_message_shape(text):
    assert estate_router._glm_account_limit_reset(text, now=NOW) is None
