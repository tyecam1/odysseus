"""Guard the normative routing documents against stale dispatch instructions."""

import re
from pathlib import Path

import pytest


DOCS = Path(__file__).resolve().parents[1] / "docs"
VERSIONED_MODEL = re.compile(
    r"\b(?:gpt|sol|terra|luna|astra|opus|sonnet|haiku|glm)[ _-]+v?\d+(?:[.-]\d+)*\b",
    re.IGNORECASE,
)
STALE_PROVIDER_CLAIM = re.compile(
    r"no paid providers? (?:is|are) configured"
    r"|model classes at rungs 3-6 are not configured"
    r"|no modelendpoint rows for a paid provider",
    re.IGNORECASE,
)


@pytest.mark.parametrize(
    "filename",
    ["aoteru-model-host-routing-contract.md", "subscription-model-currency-policy.md"],
)
def test_model_lane_docs_use_current_roles_and_provider_status(filename):
    content = " ".join((DOCS / filename).read_text(encoding="utf-8").split())
    assert not (pin := VERSIONED_MODEL.search(content)), f"Versioned dispatch model: {pin.group()}"
    assert not (stale := STALE_PROVIDER_CLAIM.search(content)), f"Stale provider claim: {stale.group()}"
