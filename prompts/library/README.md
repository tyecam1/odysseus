# Prompt library

Central, versioned prompts for Odysseus pipelines (code: src/prompt_library.py).  Versions are immutable; CURRENT names the promoted
one.  Outcome counts (never text) go to <data>/prompt-library/outcomes.jsonl.

Loop: pipelines load the text and its version via `get(id)` and call `outcome(id, ok, version=...)`/`record()` with that loaded version -> `python -m src.prompt_library cycle` (lint, weak prompts,
children with evidence) -> an agent drafts a child with `register_child` -> `promote` only if it beats its parent.  The recurring
work item (docs/routine-owner-data-export-ingest.agent-task.md) runs the cycle.  tests/test_prompt_coverage.py fails only for a module-level
plain assignment (`NAME = "..."`) whose name contains SYSTEM or PROMPT and whose string is longer than 200 characters; dictionary
values, annotated assignments and other static forms are not detected.

## Migrated (library ids)
chatgpt/* (7, ingest PR) and 12 static prompts in this PR: research/* (6: plan, query-gen, synthesize, stop, final-report,
goal-extractor), context/self-summary, instagram/triage, teacher/* (4).

## Not migrated
`deep_research.CATEGORY_PROMPTS` (the per-category prompt dictionary in src/deep_research.py) is still inline.

`lazy_usage_advisor.PROMPT` and `lazy_usage_coordinator.PROMPT` are also inline: they were added to dev after this migration, and the coverage test allow-lists them.

## Runtime-assembled directives (not static text; migrate case by case when they become stable)
src/agent_loop.py (plan/guide directives, per-turn system messages), src/chat_processor.py, src/task_scheduler.py,
src/builtin_actions.py, src/ai_interaction.py, src/context_compactor.py (dynamic notes).  Misumi personas live in the Misumi repo
(agents/core/*.md, registry) under its own propose/ratify law; the library does not override them.
