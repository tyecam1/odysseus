"""Guard: no pipeline may hold a large inline system prompt; they live in prompts/library (see src/prompt_library.py)."""
import ast
import re
from pathlib import Path

from src import prompt_library as lib

NOT_MIGRATED = {"src/lazy_usage_advisor.py:PROMPT", "src/lazy_usage_coordinator.py:PROMPT"}  # added to dev after this migration; listed in prompts/library/README.md

ROOT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"(SYSTEM|PROMPT)")


def test_no_large_inline_prompt_constants_in_src():
    offenders = []
    for f in sorted((ROOT / "src").rglob("*.py")):
        for node in ast.parse(f.read_text(encoding="utf-8")).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and NAME.search(node.targets[0].id) and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str) and len(node.value.value) > 200):
                offenders.append(f"{f.relative_to(ROOT)}:{node.targets[0].id}")
    remaining = sorted(set(offenders) - NOT_MIGRATED)
    assert remaining == [], f"move to prompts/library: {remaining}"


def test_library_is_structurally_healthy():
    assert lib.lint() == []


def _demo(tmp_path, monkeypatch, pointer="1", parent="0"):
    monkeypatch.setattr(lib, "LIB", tmp_path / "lib")
    monkeypatch.setenv("ODYSSEUS_DATA_DIR", str(tmp_path / "data"))
    d = tmp_path / "lib" / "demo" / "x"
    d.mkdir(parents=True)
    (d / "v1.md").write_text(f"---\nid: demo/x\nversion: 1\nparent: {parent}\nreason: r\n---\nOne.\n")
    (d / "v2.md").write_text("---\nid: demo/x\nversion: 2\nparent: 1\nreason: r\n---\nTwo.\n")
    (d / "CURRENT").write_text(pointer + "\n")
    return d


def test_lint_reports_non_numeric_pointers_instead_of_raising(tmp_path, monkeypatch):
    _demo(tmp_path, monkeypatch, pointer="latest", parent="later")
    problems = lib.lint()
    assert any("CURRENT is not a number" in p for p in problems) and any("parent is not a number" in p for p in problems)


def test_outcome_credits_the_version_that_was_loaded(tmp_path, monkeypatch):
    d = _demo(tmp_path, monkeypatch)
    text, version = lib.get("demo/x")
    (d / "CURRENT").write_text("2\n")                                 # promoted after the text was loaded
    lib.outcome("demo/x", True, version=version)
    assert lib.summary("demo/x")["demo/x"] == {1: {"total": 1, "ok": 1, "failed": 0}}
