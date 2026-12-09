"""Daily checklist requirements against synthetic vault and phone data."""
import hashlib
import json
import os
from datetime import date, datetime, timezone
from urllib.error import HTTPError

import pytest

from core.database import RoutingDecision
from src import owner_checklist as cl, owner_inbox as inbox, owner_ledger as ledger
from tests.test_lazy_usage_runtime import db  # noqa: F401


def stamp(day=26, hour=8, minute=45):
    return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc).timestamp()


BASE = "http://100.64.0.1:8091"
URL = f"{BASE}/checklist-test"
T0 = stamp()
NEXT_DAY = stamp(day=27)


class World:
    def __init__(self, tmp_path, db):
        self.sent, self.messages, self.parsed, self.answers, self.deleted = [], [], [], [], []
        self.state = tmp_path / "checklist_state.json"
        self.reports = tmp_path / "reports"
        self.items = [{"key": k, "text": label} for k, label in (
            ("a", "Draft figures"), ("b", "Book seminar"), ("c", "Prepare slides"))]
        self.db = db
        self.send_count = 0

    def send(self, channel, title, body, priority):
        self.send_count += 1
        self.sent.append((title, body, channel["url"]))
        channel["_published"].append(f"pub{self.send_count}")
        return True

    def fetch(self, channel, url):
        assert url == URL
        return list(self.messages)

    def parse(self, text, ids):
        self.parsed.append((text, ids))
        return self.answers.pop(0) if self.answers else (None, None)

    def ticks(self, mid, changes=None, model=None):
        return ledger.checklist_ticks(self.db, "operator", mid, changes, model)

    def source(self, exclude):
        return [item for item in self.items if item["key"] not in exclude]

    def run(self, at=T0):
        return cl.step("operator", {}, URL, self.state, lambda: at, self.send, self.fetch, self.parse,
                       self.source, self.ticks, lambda ch, url, msg: self.deleted.append(msg) or True, self.reports)

    def say(self, text, at=T0 + 30, mid=None, tags=()):
        self.messages.append({"id": mid or f"m{len(self.messages)}", "time": at, "text": text, "tags": tags})

    def saved(self):
        return cl._read(self.state)

    def ready(self):
        assert self.run() == "daily"
        self.sent.clear()


@pytest.fixture
def w(tmp_path, db):
    return World(tmp_path, db)


@pytest.mark.parametrize("hour,minute", [(7, 0), (8, 30), (8, 44), (21, 0), (23, 59)])
def test_no_daily_post_outside_window(w, hour, minute):
    assert w.run(stamp(hour=hour, minute=minute)) == "first_run"
    assert w.sent == []


def test_posts_at_0845_and_only_once(w):
    assert w.run() == "daily"
    assert w.sent == [("PhD today, Thu 26 Nov",
                       "[ ] 1 Draft figures\n[ ] 2 Book seminar\n[ ] 3 Prepare slides\nSource: PhD work items.", URL)]
    assert w.run(T0 + 120) == "idle"
    assert len(w.sent) == 1


def test_london_summer_time(w):
    utc = datetime(2026, 7, 15, 7, 45, tzinfo=timezone.utc).timestamp()
    assert w.run(utc - 60) == "first_run"
    assert w.run(utc) == "daily"
    assert w.sent[0][0] == "PhD today, Wed 15 Jul"


def test_cap_counts_carried_and_bounds_each_line(w):
    w.items = [{"key": str(n), "text": "Read a chapter " * 10} for n in range(9)]
    for when in (T0, NEXT_DAY):
        assert w.run(when) == "daily"
        lines = w.sent[-1][1].splitlines()
        assert len(lines) == 6 and all(len(line) <= 120 for line in lines)


def test_empty_day_posts_once_on_transition(w):
    w.items.clear()
    assert w.run() == "daily"
    assert w.run(NEXT_DAY) == "idle"
    assert w.sent[0][1] == "Nothing is waiting today."


def test_carried_items_are_refreshed_and_stale_items_appear_once(w):
    w.items[0]["stale"] = True
    w.items[0]["text"] += " (42 days overdue, still live?)"
    w.ready()
    w.items[1]["text"] = "Book Thursday seminar"
    w.items[2]["stale"] = True
    w.items[2]["text"] += " (31 days overdue, still live?)"
    assert w.run(NEXT_DAY) == "daily"
    body = w.sent[-1][1]
    assert "Draft figures" not in body
    assert "[ ] 1 Book Thursday seminar" in body
    assert "31 days overdue, still live?" in body
    assert w.run(stamp(day=28)) == "daily"
    assert "Prepare slides" not in w.sent[-1][1]


def test_done_dropped_and_later_are_not_reselected(w):
    w.items.append({"key": "d", "text": "Review protocol"})
    w.ready()
    for n, action in enumerate(("done", "drop", "later"), 1):
        w.say(f"{action} {n}")
    assert w.run(T0 + 60) == "tick,tick,tick"
    assert w.run(NEXT_DAY) == "daily"
    assert "[ ] 1 Review protocol" in w.sent[-1][1]
    assert len(w.saved()["items"]) == 1
    report = (w.reports / "phd-checklist-week-2026-11-23.md").read_text()
    assert "## Ticked\n\n- 2026-11-26: Draft figures" in report
    assert "## Dropped\n\n- 2026-11-26: Book seminar" in report
    assert "## Carried\n\n- 2026-11-27: Review protocol" in report
    assert "## Deferred\n\n- 2026-11-26: Prepare slides" in report


def test_transport_ignores_agent_posts_and_acks_are_capped(w):
    w.items.extend([{"key": "d", "text": "Review protocol"}, {"key": "e", "text": "Read paper"}])
    w.ready()
    w.say("done 1", tags=[inbox.AGENT_TAG])
    for n in (2, 3, 4, 5):
        w.say(f"done {n}")
    assert w.run(T0 + 60) == "tick,tick,tick,tick"
    assert [title for title, _, _ in w.sent] == ["PhD checklist reply"] * 3
    assert w.saved()["items"][0]["state"] == "open"
    assert len(w.ticks("m4")) == 1


def test_quiet_hours_accept_tick_without_push(w):
    w.ready()
    w.say("done 1")
    assert w.run(stamp(hour=21, minute=1)) == "tick"
    assert not w.sent


def test_a_poll_that_crosses_into_quiet_hours_sends_nothing(w):
    moments = iter((stamp(hour=20, minute=59), stamp(hour=21, minute=0)))
    assert cl.step("operator", {}, URL, w.state, lambda: next(moments), w.send, w.fetch,
                   w.parse, w.source, w.ticks) == "first_run"
    assert w.sent == [] and w.saved()["day"] is None


def test_plain_words_are_local_matched_then_model_parsed_and_ledger_is_isolated(w):
    from src.routing_evaluator import get_decision_by_id, load_and_aggregate

    approval = ledger.record(w.db, owner="operator", kind="approval", task_ref="odysseus:ready/a.md",
                             task_id="a", scope_sha256="a" * 64, actor="owner", via="test")
    original = ledger.listing(w.db, "operator")
    w.ready()
    w.say("I've finished drafting the figures", mid="plain")
    w.answers = [('{"ops":[{"op":"done","ids":[1]}]}', "claude-sonnet-5-5")]
    assert w.run(T0 + 60) == "tick"
    assert w.parsed == [("I've finished drafting the figures", {1})]
    assert w.run(T0 + 120) == "idle"
    row = w.db.query(RoutingDecision).filter_by(task_class=ledger.CHECKLIST_TICK_CLASS).one()
    assert row.concrete_model == "claude-sonnet-5-5"
    assert json.loads(row.escalation_reason) == {
        "day": "2026-11-26", "number": 1, "item": hashlib.sha256(b"a").hexdigest(), "kind": "done",
    }
    assert ledger.listing(w.db, "operator") == original and original[0]["id"] == approval
    assert ledger.revoke(w.db, row.id, "operator") is False
    assert get_decision_by_id(row.id) is None
    assert all(group.task_class != ledger.CHECKLIST_TICK_CLASS for group in load_and_aggregate())


def test_replays_durable_ticks_after_state_write_failure_without_reparsing(w):
    w.ready()
    w.say("I've finished the first one", mid="crash")
    first = {"day": "2026-11-26", "number": 1, "item": hashlib.sha256(b"a").hexdigest(), "kind": "done"}
    assert w.ticks("crash", [first], "claude-sonnet-5-5") == [first]
    assert w.ticks("crash", [dict(first, number=2, item="b")]) == [first]
    assert w.run(T0 + 60) == "tick"
    assert w.parsed == []
    assert [item["state"] for item in w.saved()["items"]] == ["done", "open", "open"]
    assert ledger.checklist_ticks(w.db, "another-owner", "crash") == []


@pytest.mark.parametrize("reply, model", [
    ('{"ops":[]}', "claude-sonnet-5-5"),
    ('{"ops":[{"op":"done","ids":[1]},{"op":"approve","ids":[1]}]}', "claude-sonnet-5-5"),
    ('{"ops":[{"op":"done","ids":[2]}]}', "claude-sonnet-5-5"),
    ('{"ops":[{"op":"done","ids":[1]}]}', None),
    ("invalid json", "claude-sonnet-5-5"),
])
def test_ambiguous_or_untrusted_model_result_leaves_state_and_asks_once(w, reply, model):
    w.ready()
    w.say("Maybe I finished number one", mid="unclear")
    w.answers = [(reply, model)]
    assert w.run(T0 + 60) == "help"
    assert w.run(T0 + 120) == "idle"
    assert w.sent == [("PhD checklist reply", cl._HELP, URL)]
    assert w.ticks("unclear") == []
    assert all(item["state"] == "open" for item in w.saved()["items"])


def test_no_vault_list_supplied_to_model_and_ties_fail_closed(w):
    w.ready()
    assert cl._references("I finished it", w.saved()["items"]) == set()
    assert "Draft figures" not in cl.parse_prompt("I finished the first item", {1})
    w.say("done 1 2")
    assert w.run(T0 + 60) == "tick" and len(w.ticks("m0")) == 2
    assert not w.parsed


def test_a_reply_from_before_today_cannot_tick_todays_number(w):
    w.ready()
    assert w.run(NEXT_DAY) == "daily"
    w.say("done 1", NEXT_DAY - 60)
    assert w.run(NEXT_DAY + 60) == "stale"
    assert w.ticks("m0") == []


def test_refusal_retries_and_ambiguous_sending_does_not(w):
    send = w.send
    w.send = lambda *a: False
    assert w.run() == "first_run" and w.saved()["day"] is None
    w.send = send
    assert w.run(T0 + 30) == "daily"

    def timeout(*args):
        raise TimeoutError

    w.send = timeout
    assert w.run(NEXT_DAY) == "daily"
    assert w.run(NEXT_DAY + 120) == "idle"


def test_failed_authenticated_poll_reports_exact_status_and_sends_nothing(w, caplog):
    def fail(*args):
        raise HTTPError(URL, 403, "Forbidden", {}, None)

    w.fetch = fail
    assert w.run() == "protected_handoff"
    assert "authenticated poll failed: HTTP 403" in caplog.text
    assert "http" not in caplog.text and w.sent == []


def test_vault_rank_status_next_format_and_staleness(tmp_path):
    vault = tmp_path / "vault" / "10-inbox"
    vault.mkdir(parents=True)

    def write(name, due="", activation="high", status="active", next_action="**Next:**\n- Draft a figure."):
        (vault / f"{name}.md").write_text(
            f"---\r\nartifact_type: work-item\r\nstatus: {status} # comment\r\nactivation: {activation}\r\n"
            f"due: {due} # soft\r\n---\r\n# {name}\r\n{next_action}\r\n")

    write("stale", "2026-09-15")
    write("boundary", "2026-10-27")
    write("a", "2026-11-29", status="waiting", next_action="**Next:** Confirm the time.")
    write("b", "2026-12-01", status="open", next_action="- [x] Finished\n- [ ] Read the draft.")
    write("c", "2026-01-01", activation="low", next_action="**Immediate next:**\nCheck the table.")
    write("closed", status="paused")
    write("unknown", status="pending")
    write("no-action", next_action="**State:**\nNot an action")
    os.mkfifo(vault / "pipe.md")
    (vault / "link.md").symlink_to(vault / "a.md")
    source = cl.vault_source(str(vault.parent), today=date(2026, 11, 26))
    entries = source(set())
    assert [item["key"].split("-")[0] for item in entries] == ["stale", "boundary", "a", "b", "c"]
    assert "72 days overdue, still live?" in entries[0]["text"]
    assert not entries[1]["stale"]
    assert [entry["text"].split(": ")[1].split(" (")[0] for entry in entries[2:]] == [
        "Confirm the time.", "Read the draft.", "Check the table."]
    assert source({entries[0]["key"]}) == entries[1:]


def test_migration_discards_owner_authored_carry_and_suppresses_legacy_later(w):
    w.ready()
    old = w.saved()
    old["items"][0]["origin"] = "owner"
    old["items"][1]["state"] = "later"
    cl._write(w.state, old)
    w.items = w.items[1:]
    w.run(NEXT_DAY)
    assert w.sent[-1][1].splitlines()[0] == "[ ] 1 Prepare slides"


def test_configuration_rejects_symlinks_unsafe_mode_and_approval_topic(tmp_path, monkeypatch):
    path = tmp_path / cl.TOPIC_FILE
    path.write_text("checklist-test\n")
    path.chmod(0o666)
    assert cl.load_topic(tmp_path) is None
    path.chmod(0o600)
    assert cl.load_topic(tmp_path) == "checklist-test"
    channel = {"owner": "someone-else", "base": BASE, "url": URL, "reply_url": f"{BASE}/reply", "routes": {}}
    monkeypatch.setattr(inbox, "load_channel", lambda *args: ("ok", channel))
    assert cl.run("operator", parse=None, home=tmp_path) == "owner_changed"
    channel["owner"] = "operator"
    assert cl.run("operator", parse=None, home=tmp_path) == "topic_clash"
    monkeypatch.setenv(cl.KILL_SWITCH, "0")
    assert cl.run("operator", parse=None, home=tmp_path) == "off"
    renamed = path.with_suffix(".bak")
    path.rename(renamed)
    path.symlink_to(renamed)
    assert cl.load_topic(tmp_path) is None


def test_damaged_state_and_retire_url_are_safe(w):
    w.state.write_text("not json")
    assert w.saved() == cl._empty()
    w.ready()
    state = w.saved()
    state["retire"] = [{"url": BASE + "/approval", "msg": "approvalid", "due": 0.0}]
    cl._write(w.state, state)
    w.run(T0 + 60)
    assert not w.deleted


def test_runtime_path_posts_and_ticks_with_attested_parser(w, tmp_path, monkeypatch):
    from src import estate_router, owner_inbox_runtime

    now = [T0]
    home = tmp_path
    topic = home / cl.TOPIC_FILE
    topic.write_text("checklist-test\n")
    topic.chmod(0o600)
    channel = {"owner": "operator", "base": BASE, "url": BASE + "/approval", "reply_url": BASE + "/reply"}
    monkeypatch.setattr(inbox, "_HOME", home)
    monkeypatch.setattr(inbox, "load_channel", lambda *args: ("ok", channel))
    monkeypatch.setattr(inbox, "cycle", lambda *args, **kwargs: "approval-idle")
    monkeypatch.setattr(owner_inbox_runtime, "advisor_step", lambda *args: None)
    monkeypatch.setattr(cl, "_REPORT_ROOT", w.reports)
    monkeypatch.setattr(cl, "vault_source", lambda **kwargs: w.source)
    monkeypatch.setattr(cl.time, "time", lambda: now[0])
    monkeypatch.setattr(inbox, "send", w.send)
    monkeypatch.setattr(inbox, "_fetch_topic", lambda ch, url, *args: w.fetch(ch, url))

    def parser(prompt, *, timeout, role):
        assert role == "sonnet"
        assert "Draft figures" not in prompt and "Allowed numbers: [1]" in prompt
        return {"ok": True, "output": '{"ops":[{"op":"done","ids":[1]}]}',
                "concrete_model": "claude-sonnet-5-5", "model_unverified": False}

    monkeypatch.setattr(estate_router, "execute_claude", parser)
    assert owner_inbox_runtime.run_cycle("operator") == "approval-idle"
    assert len(w.sent) == 1
    w.say("I finished the first thing", mid="ownerreply")
    now[0] += 60
    assert owner_inbox_runtime.run_cycle("operator") == "approval-idle"
    assert len(w.sent) == 2
    assert w.ticks("ownerreply")[0]["item"] == hashlib.sha256(b"a").hexdigest()
    assert ledger.listing(w.db, "operator") == []


def test_replies_beyond_the_cycle_cap_are_ticked_before_the_list_rolls_over(w, monkeypatch):
    monkeypatch.setattr(cl, "SHOW_NEW", 6)
    w.items = [{"key": f"k{n}", "text": f"Read chapter {n}"} for n in range(1, 7)]
    w.ready()
    for n in range(1, 7):
        w.say(f"done {n}", at=T0 + 30 + n)
    assert w.run(NEXT_DAY) == "tick,tick,tick,tick,tick"          # the sixth waits and the list does not roll over yet
    assert w.saved()["day"] == "2026-11-26"
    assert w.run(NEXT_DAY + 60) == "tick,daily"
    assert all(len(w.ticks(f"m{n}")) == 1 for n in range(6))


def test_an_unconfirmed_list_suspends_ticks_for_the_day_and_carries_over(w):
    send = w.send

    def timeout(*args):
        raise TimeoutError

    w.send = timeout
    assert w.run() == "daily"
    w.send = send
    assert w.saved()["unconfirmed"] == "2026-11-26"
    w.say("done 1")
    assert w.run(T0 + 60) == "unconfirmed"
    assert w.ticks("m0") == []                                    # no ledger row for a reply to a list that may not have arrived
    assert w.sent == [("PhD checklist reply", cl._UNCONFIRMED, URL)]
    assert all(item["state"] == "open" for item in w.saved()["items"])
    assert w.run(NEXT_DAY) == "daily"
    assert w.sent[-1][1].splitlines()[0] == "[ ] 1 Draft figures"


def test_a_stop_during_the_send_leaves_the_day_unconfirmed(w):
    send = w.send

    def stop(*args):
        raise SystemExit(1)                                       # not caught by post(): the process ends mid-send

    w.send = stop
    with pytest.raises(SystemExit):
        w.run()
    w.send = send
    assert w.saved()["unconfirmed"] == "2026-11-26"
    w.say("done 1")
    assert w.run(T0 + 60) == "unconfirmed"
    assert w.ticks("m0") == []                                    # no ledger row for a reply to a list that may not have arrived


def test_quoted_frontmatter_values_keep_their_hash(tmp_path):
    vault = tmp_path / "vault" / "10-inbox"
    vault.mkdir(parents=True)
    (vault / "q.md").write_text(
        '---\nartifact_type: work-item\nstatus: active\ntitle: "Review figure #2" # note\n---\n# q\n**Next:** Check it.\n')
    (entry,) = cl.vault_source(str(vault.parent), today=date(2026, 11, 26))(set())
    assert entry["text"] == "Review figure #2: Check it."


def test_an_incidental_number_does_not_override_a_named_item(w):
    w.ready()
    w.say("I finished Draft figures for chapter 2")
    w.answers = [('{"ops":[{"op":"done","ids":[2]}]}', "claude-sonnet-5-5")]
    assert w.run(T0 + 60) == "help"
    assert not w.parsed and w.ticks("m0") == []
    assert cl._references("done 2, the seminar is booked", w.saved()["items"]) == {2}
    assert cl._references("I finished Draft figures (item 2), not item 1", w.saved()["items"]) == set()
    assert cl._references("done 1, Draft figures", w.saved()["items"]) == {1}


def test_a_reply_in_the_same_second_as_the_list_is_stale(w):
    w.ready()
    assert w.run(NEXT_DAY) == "daily"
    w.say("done 1", NEXT_DAY)
    assert w.run(NEXT_DAY + 60) == "stale"
    assert w.ticks("m0") == []
