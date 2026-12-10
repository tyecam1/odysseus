import base64
import hashlib
from datetime import datetime, timezone

import pytest

from src import merge_evaluation_stage as stage, merge_evaluator, pr_visibility as visibility
from tests.test_merge_evaluator import BASE, HEAD, OTHER, evidence, family, file, github_pull

PHD = visibility.PHD_REPO
QUEUE = "automation/review/agent-tasks"


class GitHubReads:
    def __init__(self):
        self.policy = merge_evaluator.load_policy()
        self.responses = {}
        self.calls = []

    def repo(self, repo_id):
        return self.policy["repositories"][repo_id]["github"]

    def open(self, repo_id, *pulls):
        self.responses[f"repos/{self.repo(repo_id)}/pulls?state=open&per_page=100"] = list(pulls)

    def pull(self, repo_id, number, *, head=HEAD, base=BASE, files=(), **fields):
        repo = self.repo(repo_id)
        pull = github_pull(number, head={"sha": head}, changed_files=len(files),
                           base={"sha": base, "ref": self.policy["repositories"][repo_id]["base"],
                                 "repo": {"full_name": repo}}, **fields)
        self.responses[f"repos/{repo}/pulls/{number}"] = pull
        self.responses[f"repos/{repo}/pulls/{number}/files?per_page=100"] = list(files)
        return pull

    def blob(self, repo_id, content):
        raw = content.encode()
        sha = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()
        self.responses[f"repos/{self.repo(repo_id)}/git/blobs/{sha}"] = {
            "sha": sha, "size": len(raw), "encoding": "base64", "content": base64.b64encode(raw).decode(),
        }
        return sha

    def tree(self, repo_id, commit, files, *, truncated=False):
        repo = self.repo(repo_id)
        tree = hashlib.sha1(f"{repo}/{commit}".encode(), usedforsecurity=False).hexdigest()
        self.responses[f"repos/{repo}/git/commits/{commit}"] = {"sha": commit, "tree": {"sha": tree}}
        self.responses[f"repos/{repo}/git/trees/{tree}?recursive=1"] = {
            "sha": tree, "truncated": truncated,
            "tree": [{"path": f["filename"], "sha": f["sha"], "mode": f.get("mode", "100644"), "type": "blob"}
                     for f in files],
        }

    def __call__(self, path, deadline, *, pages=False):
        self.calls.append(path)
        if path not in self.responses:
            raise stage.ObservationError("github_read_unavailable")
        return self.responses[path]

    def observe(self, scope, *, prior=None, cards=None):
        return visibility.observe(scope, cards or {}, self.policy, prior or {}, family=family, source=self)


def test_backfill_dedupes_pagination_and_replaces_a_changed_head():
    github = GitHubReads()
    repo = "odysseus"
    first = github.pull(repo, 1)
    same_head_other_pr = github.pull(repo, 2)
    github.open(repo, first, first, same_head_other_pr)
    batch, ledger = github.observe([repo])
    assert len(batch["events"]) == 2
    entries = ledger[repo]["pulls"]
    assert list(entries) == ["1", "2"]
    assert all(entry["outcome"] == "delivered-unmerged" for entry in entries.values())
    github.open(repo, first, github.pull(repo, 2, head=OTHER))
    _, refreshed = github.observe([repo], prior=ledger)
    assert refreshed[repo]["pulls"]["1"]["first_seen_at"] == entries["1"]["first_seen_at"]
    assert refreshed[repo]["pulls"]["2"]["head_sha"] == OTHER
    assert len(refreshed[repo]["pulls"]) == 2

    github.open(repo, first, {**first, "head": {"sha": OTHER}})
    _, uncertain = github.observe([repo], prior=refreshed)
    assert uncertain[repo]["error"] == "conflicting_pr_observations"
    assert uncertain[repo]["pulls"] == refreshed[repo]["pulls"]
    github.open(repo)
    _, closed = github.observe([repo], prior=uncertain)
    assert closed[repo]["pulls"] == {} and closed[repo]["error"] is None


def test_embedded_ready_cards_are_idempotent_owner_items_and_prefer_canonical_ids():
    github = GitHubReads()
    ready = github.blob(PHD, "---\ntask_id: example-talk\nstatus: ready\n---\nPrivate body.")
    duplicate = github.blob(PHD, "---\ntask_id: EXAMPLE-TALK\nstatus: ready\n---\nAnother revision.")
    canonical = github.blob(PHD, "---\ntask_id: canonical-card\nstatus: ready\n---\nBody.")
    ineligible = github.blob(PHD, "---\ntask_id: pending-card\nstatus: blocked\n---\nBody.")
    files = [
        file(f"{QUEUE}/ready/example.md", sha=ready, status="added"),
        file(f"{QUEUE}/ready/canonical.md", sha=canonical, status="added"),
        file(f"{QUEUE}/ready/blocked.md", sha=ineligible, status="added"),
        file(f"{QUEUE}/inbox/wrong-bucket.md", sha=ready, status="added"),
        file(f"{QUEUE}/ready/symlink.md", sha=ready, status="added", mode="120000"),
    ]
    other_files = [file(f"{QUEUE}/ready/alternate.md", sha=duplicate, status="added")]
    github.open(PHD, github.pull(PHD, 1, files=files), github.pull(PHD, 2, head=OTHER, files=other_files))
    github.tree(PHD, HEAD, files)
    github.tree(PHD, OTHER, other_files)
    batch, ledger = github.observe([PHD])
    assert [event["action"] for event in batch["events"]] == ["OWNER_TAP", "OWNER_TAP"]
    assert ledger[PHD]["pulls"]["1"]["embedded_card_ids"] == ["canonical-card", "example-talk"]
    assert ledger[PHD]["pulls"]["2"]["embedded_card_ids"] == ["EXAMPLE-TALK"]
    records = visibility.embedded_queue(ledger, {"canonical-card"}, datetime.now(timezone.utc))
    assert [(row["task_id"], row["pull_request"], row["eligible"]) for row in records] == [
        ("example-talk", 1, "owner-tap"),
    ]
    assert "Private body." not in repr(ledger)

    github.calls.clear()
    _, refreshed = github.observe([PHD], prior=ledger)
    assert len(github.calls) == 1  # The immutable per-PR card results were reused.
    assert visibility.embedded_queue(refreshed, {"canonical-card"}, datetime.now(timezone.utc)) == records

    github.open(PHD, github.pull(PHD, 1, head="d" * 40, files=files))
    _, drifted = github.observe([PHD], prior=refreshed)
    assert "embedded_card_ids" not in drifted[PHD]["pulls"]["1"]
    assert visibility.embedded_queue(drifted, set(), datetime.now(timezone.utc)) == []


@pytest.mark.parametrize("base_result", ["landed", "different", "truncated", "fix"])
def test_sweep_landed_evidence_never_sends_merge_or_closure(evidence, base_result):
    github = GitHubReads()
    repo = "odysseus"
    contents = [file(sha=OTHER)]
    github.open(repo, github.pull(repo, 42, files=contents))
    github.tree(repo, HEAD, contents)
    base_files = [file(sha=HEAD)] if base_result in {"different", "fix"} else contents
    github.tree(repo, BASE, base_files, truncated=base_result == "truncated")
    for key in ("verification_evidence", "review_evidence"):
        evidence[key][0]["completed_at"] = datetime.now(timezone.utc).isoformat()
    if base_result == "fix":
        evidence["review_evidence"][0]["verdict"] = "CHANGES_REQUIRED"
    batch, ledger = github.observe([repo], cards={repo: {"canonical": evidence}})
    event, = batch["events"]
    row = ledger[repo]["pulls"]["42"]
    assert row["outcome"] == "delivered-unmerged"
    if base_result == "landed":
        assert event["action"] == "PARK" and row["classification"] == "superseded"
        assert event["landed_content"] == {"head_sha": HEAD, "base_sha": BASE}
        assert event["debt"]["reason"] == "superseded_closure_requires_authority"
        assert "publisher_plan" not in event
        cards = {repo: {"canonical": evidence}}
        later = stage.evaluate_batch([repo], cards, github.policy, family=family, source=github,
                                     visibility_ledger=ledger)["events"][0]
        assert later["action"] == "PARK" and "publisher_plan" not in later
        github.open(repo, github.pull(repo, 42, base=OTHER, files=contents))
        changed = stage.evaluate_batch([repo], cards, github.policy, family=family, source=github,
                                       visibility_ledger=ledger)["events"][0]
        assert changed["publisher_plan"]["expected_base_sha"] == OTHER
    elif base_result == "different":
        assert event["action"] == "MERGE" and row["classification"] == "merge-ready"
        assert event["publisher_plan"]["expected_head_sha"] == HEAD
    elif base_result == "fix":
        assert event["action"] == "FIX" and row["classification"] == "fix-now"
        assert "publisher_plan" not in event
    else:
        assert event["action"] == "PARK" and row["classification"] == "owner-tap"
        assert event["reason"] == "commit_tree_unverified"
