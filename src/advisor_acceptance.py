"""Stage an acceptance receipt for an eligible internal Odysseus tool."""

import os

from src.task_verification import (acceptance_criteria, collect_verification, matching_records,
                                   model_family, passing_records, record_ids)


SWITCH = "ODYSSEUS_ADVISOR_ACCEPTANCE"


def evaluate_acceptance(commit_sha, *, card, registered_criteria, scope, advisor_model, verification):
    """Evaluate a controller-classified result without writing owner state.

    The caller obtains registered_criteria from the parent of the first work
    commit and scope from the owner's classification of the whole deliverable.
    Any exclusion or unknown scope goes to the owner's acceptance path.
    """
    if os.environ.get(SWITCH) != "1":
        return {"reason": "disabled", "receipt": None}
    task_ref = verification.get("task_ref")
    if (scope != "internal_tool" or not isinstance(task_ref, str) or not task_ref.startswith("odysseus:")
            or card.get("approval_required") is not False or card.get("owner_gate_class") not in (None, "none")
            or any(card.get(field) for field in ("owner_gate", "protected_gate", "blocked_by"))):
        return {"reason": "protected_scope", "receipt": None}
    if not model_family(advisor_model):
        return {"reason": "advisor_identity_missing", "receipt": None}

    criteria = acceptance_criteria(card.get("acceptance_criteria"))
    if criteria is None or criteria != registered_criteria:
        return {"reason": "criteria_not_registered", "receipt": None}

    verdict = collect_verification(commit_sha, **verification)
    if not verdict["evidence"]:
        return {"reason": "verification_incomplete", "missing": verdict["missing"], "receipt": None}

    scoped = matching_records(verification["records"], task_ref=task_ref, commit_sha=commit_sha)
    proved = {key: passing_records([row for row in scoped if row.get("criterion_id") == key
                                    and row.get("criterion") == statement],
                                   sources=("criterion_check",), conclusion="success")
              for key, statement in criteria.items()}
    missing = sorted(key for key, checks in proved.items() if not checks)
    if missing:
        return {"reason": "criteria_evidence_missing", "missing": missing, "receipt": None}

    return {"reason": "accepted", "receipt": {
        "result": "accepted", "commit_sha": commit_sha, "ref": verification["evidence_ref"],
        "advisor_model": advisor_model, "verification": verdict["evidence"],
        "criteria_evidence": {key: record_ids(checks) for key, checks in sorted(proved.items())},
    }}
