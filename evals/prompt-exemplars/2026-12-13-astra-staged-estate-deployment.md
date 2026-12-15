---
exemplar_id: 2026-12-13-astra-staged-estate-deployment
title: Thin-context Astra staged estate deployment
status: candidate
captured_at: 2026-12-13
capture_basis: operator-request
source_surface: chatgpt
source_reference: automation/review/agent-tasks/inbox/2026-11-19-astra-advisory-planning-and-stall-escalation.agent-task.md
task_context: Frontier model deployment planning across active repositories
applications: []
evaluations: []
supersedes: []
---

# Capture rationale

Operator requested persistence of a deliberately thin initial prompt that makes repository truth authoritative and separates stage planning from execution.

## Reusable behaviours

- Recover current priorities and constraints from authoritative repository state rather than embedding stale context.
- Require measurable stage plans and owner-queue persistence before implementation.

## Task-specific assumptions / limitations

- Requires access to the active repositories and current provider information. No execution evidence yet; does not confer model qualification, spending or write authority.

## Exact prompt

```text
Develop a staged deployment strategy for GPT-6.3 Astra across my active repositories.

Infer priorities, opportunities and constraints from live repository truth, existing workstreams, operating contracts and model capabilities.

Develop each stage into an actionable, measurable plan. Prioritise scientific progress, verified delivery and complementary model utilisation over further infrastructure complexity.

Persist the programme through existing agentic work items, preserving repository ownership and acceptance authority. Do not begin implementation until the relevant stage plan and prerequisites are established.
```
