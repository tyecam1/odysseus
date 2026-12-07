"""Exact-commit evidence from controller-owned machine records."""

from collections.abc import Mapping
import re


FULL_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
RECORD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
MODEL = re.compile(r"(gpt|codex|claude|glm)[-_.][a-z0-9_.-]*\d[a-z0-9_.-]*\Z", re.I)
MODEL_FAMILY = {"gpt": "openai", "codex": "openai", "claude": "anthropic", "glm": "zhipu"}
REVIEW_SOURCES = ("pr_review", "sol_call", "fallback_header")


def model_family(model):
    found = MODEL.fullmatch(model) if isinstance(model, str) else None
    if found and not model.lower().endswith(("-latest", "-rolling")):
        return MODEL_FAMILY[found[1].lower()]
    return None


def acceptance_criteria(value):
    """A nonempty mapping of stable criterion IDs to checkable statements."""
    if not isinstance(value, dict) or not value:
        return None
    if any(not isinstance(key, str) or not RECORD_ID.fullmatch(key) or
           not isinstance(statement, str) or not statement.strip() for key, statement in value.items()):
        return None
    return value


def matching_records(records, *, task_ref, commit_sha):
    """Ignore unrelated, stale, and unidentifiable records from the trusted snapshot."""
    groups = {}
    for row in records:
        if (not isinstance(row, Mapping) or row.get("task_ref") != task_ref or row.get("commit_sha") != commit_sha
                or not isinstance(row.get("source"), str)
                or not isinstance(row.get("id"), str) or not RECORD_ID.fullmatch(row["id"])):
            continue
        groups.setdefault((row["source"], row["id"]), []).append(row)
    matched = []
    for group in groups.values():
        first = group[0]
        if all(row == first for row in group):
            matched.append(first)
        else:
            matched.extend({**row, "conclusion": "conflicting_records"} for row in group)
    return matched


def passing_records(records, *, sources, conclusion):
    """Pass only when the selected current records are unanimous."""
    selected = [row for row in records if row.get("source") in sources]
    if selected and all(row.get("conclusion") == conclusion for row in selected):
        return selected
    return []


def record_ids(records):
    return sorted({f"{row['source']}:{row['id']}" for row in records})


def collect_verification(commit_sha, *, task_ref, evidence_ref, implementer_model, records, deployments):
    """Return a card entry or named gaps. This function has no I/O.

    The controller supplies current, authenticated records and the complete
    deployment inventory. An empty inventory explicitly attests undeployed
    work, while None means coverage is unknown. Each CI record must identify
    the commit actually checked out by the workflow.
    """
    if not isinstance(commit_sha, str) or not FULL_SHA.fullmatch(commit_sha):
        return {"missing": ["commit_sha"], "evidence": None}
    if not isinstance(task_ref, str) or not task_ref.startswith("odysseus:"):
        return {"missing": ["task_ref"], "evidence": None}

    scoped = matching_records(records, task_ref=task_ref, commit_sha=commit_sha)
    ci = passing_records(scoped, sources=("github_actions",), conclusion="success")
    tests = passing_records(scoped, sources=("pytest",), conclusion="success")
    checks = []
    missing = []
    if not ci or any(row.get("workflow") != "CI" or row.get("checkout_sha") != commit_sha for row in ci):
        missing.append("ci")
    else:
        checks.extend(ci)
    if not tests or any(type(row.get("tests_run")) is not int or row["tests_run"] < 1
                        or type(row.get("exit_status")) is not int or row["exit_status"] != 0 for row in tests):
        missing.append("deterministic_tests")
    else:
        checks.extend(tests)

    if (not isinstance(deployments, (list, tuple)) or
            any(not isinstance(target, str) or not RECORD_ID.fullmatch(target) for target in deployments)):
        missing.append("deployment_inventory")
    else:
        for target in sorted(set(deployments)):
            smoke = passing_records([row for row in scoped if row.get("target") == target],
                                    sources=("deployment_smoke",), conclusion="success")
            if not smoke or any(row.get("deployed_sha") != commit_sha for row in smoke):
                missing.append(f"smoke:{target}")
            else:
                checks.extend(smoke)

    author_family = model_family(implementer_model)
    independent = [row for row in scoped if author_family and
                   (family := model_family(row.get("model"))) and family != author_family]
    reviews = passing_records(independent, sources=REVIEW_SOURCES, conclusion="approved")
    if not reviews:
        missing.append("independent_review")
    else:
        checks.extend(reviews)
    if not isinstance(evidence_ref, str) or not evidence_ref.strip():
        missing.append("evidence_ref")
    if missing:
        return {"missing": missing, "evidence": None}

    return {"missing": [], "evidence": {
        "result": "pass", "commit_sha": commit_sha, "ref": evidence_ref,
        "verified_by": ", ".join(record_ids(checks)), "implementer_model": implementer_model,
        "reviewer_models": sorted({row["model"] for row in reviews}),
    }}


def verification_recorded(meta, commit_sha):
    """Existing owner-card verification gate, including legacy attestations."""
    if not isinstance(commit_sha, str) or not commit_sha:
        return False
    return any(isinstance(entry, dict) and str(entry.get("result", "")).lower() == "pass"
               and entry.get("commit_sha") == commit_sha
               and isinstance(entry.get("ref"), str) and entry["ref"].strip()
               and isinstance(entry.get("verified_by"), str) and entry["verified_by"].strip()
               for entry in (meta.get("verification_evidence") or []))
