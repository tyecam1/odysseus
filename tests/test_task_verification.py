from datetime import date
import json

import pytest
import yaml

from scripts import card_hygiene_sweep as sweep
from src import advisor_acceptance
from src.task_verification import collect_verification, verification_recorded


SHA = "a" * 40
NEXT = "b" * 40
REF = "odysseus:ready/fixture.agent-task.md"
CRITERIA = {"cli": "The status command exits successfully.", "http": "The status endpoint responds."}
CARD = {"task_id": "fixture", "status": "ready", "execution_mode": "implementation", "approval_required": False}
TODAY = date(2026, 11, 29)
QUEUE = "automation/review/agent-tasks"


def record(source, ident, **details):
    return {"source": source, "id": ident, "task_ref": REF, "commit_sha": SHA, "conclusion": "success", **details}


@pytest.fixture
def verification():
    return {"task_ref": REF, "evidence_ref": "controller:bundle-1", "implementer_model": "gpt-6.2-sol",
            "deployments": ["lab"], "records": [
                record("github_actions", "101", workflow="CI", checkout_sha=SHA),
                record("pytest", "102", tests_run=25, exit_status=0),
                record("deployment_smoke", "103", target="lab", deployed_sha=SHA),
                record("pr_review", "104", model="claude-haiku-5-5", conclusion="approved"),
            ]}


def test_complete_evidence_uses_the_existing_gate_at_only_the_tested_commit(verification):
    outcome = collect_verification(SHA, **verification)
    assert outcome == {"missing": [], "evidence": {
        "result": "pass", "commit_sha": SHA, "ref": "controller:bundle-1",
        "verified_by": "deployment_smoke:103, github_actions:101, pr_review:104, pytest:102",
        "implementer_model": "gpt-6.2-sol", "reviewer_models": ["claude-haiku-5-5"],
    }}
    card = {"verification_evidence": [outcome["evidence"]]}
    assert verification_recorded(card, SHA)
    assert not verification_recorded(card, NEXT)
    assert collect_verification(NEXT, **verification)["evidence"] is None


@pytest.mark.parametrize("index,gap,change", [
    (0, "ci", {"checkout_sha": NEXT}),
    (0, "ci", {"conclusion": "cancelled"}),
    (0, "ci", {"workflow": "Release"}),
    (1, "deterministic_tests", {"commit_sha": NEXT}),
    (1, "deterministic_tests", {"tests_run": 0}),
    (1, "deterministic_tests", {"exit_status": 1}),
    (2, "smoke:lab", {"deployed_sha": NEXT}),
    (2, "smoke:lab", {"target": "home"}),
    (3, "independent_review", {"model": "gpt-6.1-terra"}),
    (3, "independent_review", {"model": "claude-haiku"}),
    (3, "independent_review", {"source": "review_prose", "body": "APPROVED by Claude"}),
    (3, "independent_review", {"conclusion": "conditional"}),
    (3, "independent_review", {"task_ref": "odysseus:ready/another.md"}),
])
def test_missing_or_stale_checks_never_produce_evidence(verification, index, gap, change):
    verification["records"][index].update(change)
    assert collect_verification(SHA, **verification) == {"missing": [gap], "evidence": None}


def test_deployment_coverage_must_be_explicit(verification):
    verification["records"].pop(2)
    assert collect_verification(SHA, **{**verification, "deployments": []})["evidence"]
    assert collect_verification(SHA, **{**verification, "deployments": None})["missing"] == ["deployment_inventory"]
    assert collect_verification(SHA, **{**verification, "deployments": ["lab", "home"]})["missing"] == [
        "smoke:home", "smoke:lab",
    ]


def test_conflicting_receipts_cannot_be_ignored_in_favor_of_another_success(verification):
    ci = verification["records"][0]
    verification["records"].extend([{**ci, "conclusion": "failure"}, {**ci, "id": "other-run"}])
    assert collect_verification(SHA, **verification) == {"missing": ["ci"], "evidence": None}


def write_card(root, **meta):
    path = root / QUEUE / "ready" / "fixture.agent-task.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump({**CARD, **meta}) + "---\nFixture\n", encoding="utf-8")
    return path


def work_snapshot(verification):
    return {"commit_sha": SHA, **{key: value for key, value in verification.items() if key != "task_ref"}}


def test_existing_proposal_writer_records_only_complete_checks_without_editing_card(tmp_path, verification):
    card = write_card(tmp_path)
    original = card.read_bytes()
    work = work_snapshot(verification)
    def run(snapshot):
        return sweep.sweep_repo("odysseus", tmp_path, [], TODAY, "tyecam1/odysseus",
                                verification_snapshots={REF: snapshot})

    incomplete = run({**work, "records": work["records"][:-1]})
    assert incomplete["proposals"] == []
    assert incomplete["mechanical_verification"][REF]["missing"] == ["independent_review"]
    report = run(work)
    sweep.write_proposals(tmp_path, report)
    artifact = tmp_path / sweep.OUTPUT / "odysseus/proposals.json"
    patch = json.loads(artifact.read_text())["proposals"][0]["metadata_patch"]["set"]
    assert verification_recorded(patch, SHA)
    assert card.read_bytes() == original
    write_card(tmp_path, **patch)
    report = run(work)
    assert report["proposals"] == []
    assert report["mechanical_verification"][REF]["recorded"] is True


def test_router_identity_and_prose_cannot_supply_an_approving_verdict(verification):
    metadata = {**CARD, "linked_pr": 42}
    identity = {"source": "sol_call", "record_id": "review-1", "concrete_model": "claude-haiku-5-5",
                "head_sha": SHA, "subject": "odysseus:review:fixture", "review": True}
    review = {"source": "pr_review", "record_id": "review-2", "concrete_model": "claude-haiku-5-5",
              "head_sha": SHA, "pull_request_url": "https://github.com/tyecam1/odysseus/pull/42", "state": "APPROVED"}
    work = {**work_snapshot(verification), "records": verification["records"][:-1]}
    for candidate in (identity, {**review, "state": "COMMENTED", "body": "APPROVED"}, {**review, "head_sha": NEXT}):
        reviews = sweep.review_verification_records([candidate], REF, metadata, "tyecam1/odysseus", SHA)
        status, edits = sweep.verification_proposal(REF, metadata, work, reviews)
        assert status["missing"] == ["independent_review"] and edits == {}
    reviews = sweep.review_verification_records([review], REF, metadata, "tyecam1/odysseus", SHA)
    assert verification_recorded(sweep.verification_proposal(REF, metadata, work, reviews)[1], SHA)


def test_ci_export_binds_workflow_repository_and_checkout(verification):
    slug = "tyecam1/odysseus"
    run = {"id": 1234, "name": "CI", "head_sha": SHA, "repository": {"full_name": slug},
           "status": "completed", "conclusion": "success", "event": "push"}
    work = {**work_snapshot(verification), "records": verification["records"][1:]}
    for candidate in ({**run, "event": "pull_request"}, {**run, "repository": {"full_name": "someone/else"}},
                      {**run, "status": "in_progress"}, {**run, "head_sha": NEXT}):
        records = sweep.ci_verification_records([candidate], REF, slug, SHA)
        status, edits = sweep.verification_proposal(REF, CARD, work, records)
        assert status["missing"] == ["ci"] and edits == {}
    records = sweep.ci_verification_records([run], REF, slug, SHA)
    assert verification_recorded(sweep.verification_proposal(REF, CARD, work, records)[1], SHA)


def git(root, *args):
    return sweep.git_output(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args).strip()


@pytest.mark.parametrize("registration", ["missing", "before", "same_commit", "after", "rewritten", "moved"])
def test_criteria_checker_warns_for_new_or_late_criteria(tmp_path, registration):
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "--allow-empty", "--no-gpg-sign", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    if registration != "same_commit":
        initial = CRITERIA if registration in {"before", "rewritten", "moved"} else None
        path = write_card(tmp_path, acceptance_criteria=initial)
        if registration == "moved":
            old_path = path.parent.parent / "inbox" / path.name
            old_path.parent.mkdir()
            path.rename(old_path)
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "--no-gpg-sign", "-qm", "register card")
        if registration == "moved":
            old_path.rename(path)
    else:
        write_card(tmp_path, acceptance_criteria=CRITERIA)
    (tmp_path / "implementation.py").touch()
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "--no-gpg-sign", "-qm", "first work")
    first_work = git(tmp_path, "rev-parse", "HEAD")
    if registration in {"after", "rewritten"}:
        write_card(tmp_path, acceptance_criteria={**CRITERIA, "cli": "Check the new CLI subcommand."})
    report = sweep.sweep_repo("odysseus", tmp_path, [], TODAY, "tyecam1/odysseus",
                              base_cards=sweep.committed_cards(tmp_path, base, QUEUE),
                              verification_snapshots={REF: {"first_work_sha": first_work}})
    expected = {"missing": ["acceptance_criteria_missing"], "same_commit": ["acceptance_criteria_late"],
                "after": ["acceptance_criteria_late"], "rewritten": ["acceptance_criteria_late"]}
    assert list(report["counts"]) == expected.get(registration, [])


def acceptance(verification, *, scope="internal_tool", card=None, registered=CRITERIA):
    return advisor_acceptance.evaluate_acceptance(SHA, verification=verification, scope=scope,
        card=card or {**CARD, "acceptance_criteria": CRITERIA}, registered_criteria=registered,
        advisor_model="claude-haiku-5-5")


@pytest.mark.parametrize("value", [None, "0", "true"])
def test_advisor_switch_defaults_off_and_refuses_before_touching_inputs(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(advisor_acceptance.SWITCH, raising=False)
    else:
        monkeypatch.setenv(advisor_acceptance.SWITCH, value)
    assert advisor_acceptance.evaluate_acceptance(None, card=None, registered_criteria=None, scope=None,
                                                  advisor_model=None, verification=None) == {
        "reason": "disabled", "receipt": None,
    }


@pytest.mark.parametrize("scope", ["owner_named_material", "physical_world_results", "canonical_thesis_claims", None])
def test_advisor_refuses_protected_and_unknown_scopes_even_when_enabled(verification, monkeypatch, scope):
    monkeypatch.setenv(advisor_acceptance.SWITCH, "1")
    assert acceptance(verification, scope=scope) == {"reason": "protected_scope", "receipt": None}
    assert acceptance(verification, card={**CARD, "owner_gate_class": "other_people"})["receipt"] is None


def test_advisor_needs_evidence_for_each_preregistered_criterion(verification, monkeypatch):
    monkeypatch.setenv(advisor_acceptance.SWITCH, "1")
    assert acceptance(verification, registered={"cli": CRITERIA["cli"]})["reason"] == "criteria_not_registered"
    verification["records"].append(record("criterion_check", "cli-run", criterion_id="cli", criterion=CRITERIA["cli"]))
    verification["records"].append(record("criterion_check", "old-http", criterion_id="http",
                                          criterion=CRITERIA["http"], commit_sha=NEXT))
    assert acceptance(verification) == {"reason": "criteria_evidence_missing", "missing": ["http"], "receipt": None}
    verification["records"].append(record("criterion_check", "http-run", criterion_id="http", criterion=CRITERIA["http"]))
    outcome = acceptance(verification)
    assert outcome["reason"] == "accepted"
    assert outcome["receipt"]["commit_sha"] == SHA
    assert outcome["receipt"]["criteria_evidence"] == {"cli": ["criterion_check:cli-run"],
                                                        "http": ["criterion_check:http-run"]}
