import importlib.util
import types
from time import monotonic

import pytest

from src import merge_evaluation_stage as registered


def _fresh_stage():
    # tests/conftest.py replaces `_get` on the registered module in every test, so
    # exercise the real function through a separate copy of the module.
    spec = importlib.util.spec_from_file_location("merge_evaluation_stage_fresh", registered.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _capture(monkeypatch, stage, stdout):
    seen = []

    def fake_run(command, **kwargs):
        seen.append((command, kwargs["timeout"]))
        return types.SimpleNamespace(stdout=stdout)

    monkeypatch.setattr(stage.subprocess, "run", fake_run)
    return seen


def test_paginated_read_gets_the_whole_inventory_ceiling(monkeypatch):
    stage = _fresh_stage()
    seen = _capture(monkeypatch, stage, '[[{"a": 1}], [{"a": 2}]]')

    result = stage._get("repos/o/r/pulls/1/files?per_page=100", monotonic() + stage.READ_BUDGET_SECONDS, pages=True)

    assert result == [{"a": 1}, {"a": 2}]
    command, timeout = seen[0]
    assert "--paginate" in command and "--slurp" in command
    assert timeout == stage.PAGED_READ_TIMEOUT_SECONDS == 30


def test_single_read_keeps_the_short_ceiling(monkeypatch):
    stage = _fresh_stage()
    seen = _capture(monkeypatch, stage, "{}")

    assert stage._get("repos/o/r/pulls/1", monotonic() + stage.READ_BUDGET_SECONDS) == {}

    assert seen[0][1] == stage.READ_TIMEOUT_SECONDS == 8


def test_shared_deadline_still_bounds_a_paginated_read(monkeypatch):
    stage = _fresh_stage()
    seen = _capture(monkeypatch, stage, "[[]]")

    stage._get("repos/o/r/pulls/1/files?per_page=100", monotonic() + 5, pages=True)

    assert 0 < seen[0][1] <= 5


def test_exhausted_deadline_makes_no_call(monkeypatch):
    stage = _fresh_stage()
    seen = _capture(monkeypatch, stage, "[[]]")

    with pytest.raises(stage.ObservationError, match="github_read_budget_exhausted"):
        stage._get("repos/o/r/pulls/1/files?per_page=100", monotonic() - 1, pages=True)

    assert seen == []
