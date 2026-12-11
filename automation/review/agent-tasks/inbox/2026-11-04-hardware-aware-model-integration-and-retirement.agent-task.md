---
artifact_type: agent-task
task_schema: agent-task/v2
task_id: 2026-11-04-hardware-aware-model-integration-and-retirement
title: "Refresh lab open-weight portfolio, clear recoverable old weights and evaluate historical workflows including Laya"
status: inbox
priority: high
task_type: recent-model-integration-and-storage-aware-retirement
created_by: chatgpt
created_at: 2026-11-04
updated_at: 2026-12-07
executor: codex_subscription
execution_mode: evidence-first-bounded-implementation
architecture: single-plus-verifier
architecture_rationale: "One owner audits storage and dependency safety, clears safe unused weights as early as needed, then integrates only genuinely recent promising models. A separate qualified verifier checks promotion and consequential deletion; no parallel manager or router."
single_agent_baseline: "One worker records live free space and model dependencies, safely reclaims confirmed-unused weights before downloads if needed, screens only recently released candidates against existing incumbent evidence, and integrates justified improvements."
execution_host: lab
context_budget: medium
coordination_reason: "Protect production workloads and experiment GPU priority; execute host-specific work sequentially through the existing Odysseus routing, authority and leases."
requires_remote_compute: true
requires_local_model: true
requires_zotero: false
requires_mcp: false
requires_web: true
verification_route: V2_HUMAN_VERIFIED
risk_level: high
approval_required: true
source_traceability_required: true
repo: tyecam1/odysseus
branch: ""
allowed_paths:
  - automation/review/agent-tasks/**
  - config/models.yaml
  - config/estate.yaml
  - config/routing.yaml
  - evals/local_models/**
  - docs/**
  - scripts/**
  - src/**
  - tests/**
denied_paths:
  - "**/.env"
  - "**/secrets/**"
  - "**/*credential*"
  - "**/*password*"
inputs:
  - AGENTS.md
  - automation/review/agent-tasks/README.md
  - docs/aoteru-model-host-routing-contract.md
  - docs/aoteru-lm4-production-canary-evidence.md
  - docs/aoteru-lm2-model-discovery-evidence.md
  - docs/aoteru-local-model-benchmark-routing-evidence.md
  - config/models.yaml
  - config/estate.yaml
  - config/routing.yaml
  - evals/local_models/corpus.json
  - evals/local_models/candidates.json
  - live host model inventory, active process/route observations and dependency references
  - tyecam1/misumi@main/docs/operations/local-llm.md
  - tyecam1/misumi@main/host-agent/README.md
  - tyecam1/s2-e1-ros2-measurement-spine@main/docs/hardware_register.md
outputs:
  - provenance-backed per-host installed/use/dependency inventory and retirement disposition
  - dated release/eligibility screening and targeted production-path verification of shortlisted recent challengers
  - minimal qualified integrations using current Odysseus model aliases and eval authority
  - evidence-backed, host-specific uninstall log for all safely confirmed-unused AI model weights
  - post-cleanup runtime, fallback, storage and research-boundary verification
  - concise outcome and rollback record
result_path: docs/runtime-work-packages/2026-11-model-integration-and-retirement.md
review_report_path: automation/review/model-integration-and-retirement-independent-review.md
handoff_model: claude_subscription
operator_decision_path: docs/runtime-work-packages/2026-11-model-integration-and-retirement.md
supersedes: []
duplicates: []
notes: "Operator correction 2026-11-04: do not spend evaluation effort on months-old new candidates; old qualified incumbents are controls, not fresh discovery targets. Storage-aware safe uninstall may precede any benchmark/download. Shipping-first queue priority applies. Removal requires consumer/rollback checks and approval for consequential changes."
---

# Hardware-aware open-model integration and retirement

## Operator-directed December lab refresh (2026-12-07)

This is the next bounded execution packet of this existing work item. For this packet, it supersedes the earlier general shortlist, host scope, and any conflicting candidate-completeness or stopping rules below: **lab only, clear the existing lab LLM model suite and replace it with the smallest empirically justified portfolio.** The home estate, experiment edge, non-LLM specialist weights, and unrelated future work remain outside this packet. The operator expressly requests removal of current lab LLM weights; do not infer authority for other data, services, expenditure or security changes. Do not bypass the existing host-change and release gates.

### 1. Strong-model workload analysis and benchmark design

Run a preflight on the live lab worker, current Odysseus dev HEAD and actual deployed revision. Use the newest authenticated Claude Opus rolling lane at high effort for substantive cross-workflow analysis, subject to current qualification/currency policy; if unavailable, record exact debt and continue independent mechanical work. Use Sol for independent verification per AGENTS.md. Delegate independent read-only trace gathering, fixture construction and mechanical validation to cheaper qualified workers. Keep GPU inference serial and yield to experiment reservations.

Have the strong model inspect actual historical task cards, run/route/verification receipts, usage and escalation traces, prompt applications, repository history and accepted work in Odysseus, obsidian-PhD (J1/J2/ICAC, evidence retrieval/extraction/synthesis, manuscript and provenance checks), S2-E1 (ROS 2 logs, perception and code tests), and Misumi (personal assistant, tool calls, classification, memory/retrieval). Use read-only cross-repo access; no private payload copies or cross-domain writes. Sample recent, recurring and high-consequence work, quantify frequencies, cost/latency, failure/rework and where deterministic tools already suffice. Cite trace paths/IDs, state sampling gaps, and distinguish observed demand from speculative uses.

Before testing, derive and freeze the required capability/workflow coverage matrix from historical demand and current qualified routes, separating essential capabilities from optional opportunities. Freeze task-class hypotheses, representative historical replay fixtures, disjoint held-out units, deterministic or independently adjudicated labels, quality floors, latency/resource targets and promotion rules. Do not turn every model feature into a new requirement. Include historical failure cases, not only easy wins. Map each candidate to all plausible workflows, including novel capability combinations (e.g. Laya gate -> generative execution -> independent verification). Require explicit negative cases and abstention. Reuse LM1–LM4, existing JEV/System One and local eval authority; no separate queue/router/benchmark authority.

### 2. Recoverable clean-out before new downloads

Attest current hardware, free disk, runtime/driver, installed tags/artifacts/revisions/digests/refcounts, active consumers, local routing/fallbacks and experiment reservations. Preserve baseline benchmark results and run only missing controlled incumbent comparisons before removal. Record all current aliases, model-store paths and exact restoration procedures. Prove exact artifacts are recoverable (including gated or custom weights); where needed stage a verified backup outside the live model store, or retain the irrecoverable/fallback artifact and record the exception. Drain active jobs, disable or fail-close affected lab routes via existing admission controls, and ensure qualified fallback availability before removing incumbent tags using runtime-supported exact-target operations. Never delete shared underlying blobs by hand, vector indexes/embeddings needed by active retrieval, research data, ROS bags, calibration, repos, credentials or non-target service assets. Do not stop unrelated services or change home/Jetson. Record before/after inventory, recovered bytes, any retained safety exception, route status and rollback test. If a protected approval or active workload prevents full removal, clear the safe subset and continue all independent testing; surface one exact blocker, not a blanket stop.

### 3. Research-first candidate funnel (verify exact release, checkpoint and licence at execution)

Research the prospects below without assuming every candidate needs installation or local benchmarking. These are dated research leads, not prequalified model IDs, release claims, guaranteed runtime support or a mandatory download list. Verify official documentation, credible independent results, available artifacts, licence/access, expected memory/latency, Ampere/runtime compatibility and relevance to actual uncovered workflows. Correct erroneous names with evidence. Laya is an explicit exception to recency admission and must receive its own focused native-decision evaluation if runnable.

| Candidate | Source lead | Initial hypothesis (not a binding) |
|---|---|---|
| Ternary Bonsai 2.5 27B | https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF | Native ternary compact agent, strong reasoning, bounded coding; test actual specialised kernel on RTX 3080 |
| MiniCPM5-15B-A2.5B | https://huggingface.co/openbmb/MiniCPM5-15B-A2.5B | Local-fast, schema/tool use, agent execution, extraction |
| Molmo 3 4B | https://huggingface.co/allenai/Molmo3-4B | Lightweight document/image and spatial perception |
| Molmo 3 8B | https://huggingface.co/allenai/Molmo3-8B | Stronger spatial grounding and semantic glovebox interpretation |
| Qwen4-35B-A3B | https://huggingface.co/Qwen/Qwen4-35B-A3B | Hybrid strong reasoning, multimodal and coding |
| Nemotron 3.5 Bolt E2B | https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E2B-BF16 | Cheap local classification/routing and tool execution |
| EKA-1 | https://huggingface.co/soketlabs/EKA-1 | General reasoning and agent execution |
| DR Tulu 2 4B | https://huggingface.co/allenai/DR-Tulu2-4B | Bounded scientific search, source discovery and retrieval |
| MolmoWeb 2 4B and 9B | https://allenai.org/blog/molmoweb2 | Browser task execution in sandbox, no external side effects |
| Laya | Existing System One card and live adapter/config/source | Native Choice/Score/Noul decision gates; evaluate CPU/batch placement |

Have Opus rank candidates by expected marginal coverage of still-unfulfilled required capabilities, probability of meeting frozen quality/resource floors, complementary value, and cost of obtaining decisive local evidence. Use published evidence and existing estate results to reject, defer or narrow candidates cheaply; distinguish external evidence from local measurements. Start with the most promising configuration for the highest-value uncovered capability (favour useful multi-capability models when justified). Install one candidate at a time only when a real local test can change the portfolio decision. Run the smallest discriminating replay, update the coverage matrix and remaining candidate ranking after each result, and advance to the next highest-prospect candidate only for unresolved requirements or a specific material uncertainty preventing acceptance. Avoid redundant variants, quant sweeps and head-to-head comparisons once a capability is adequately covered. Research-only rejection/deferment is sufficient for lower-ranked or redundant prospects; log the rationale and never label them locally benchmarked. Sweep only justified finalists (including KV cache/context, offload, ternary kernel and CPU-only placement). Test real model/artifact through existing execution interfaces wherever feasible; use temporary private runtimes if needed, clean them afterwards and never equate scratch success with production qualification. No new persistent serving stack without existing governed acceptance. Include 8K/32K and longer context only where workload requires it. Measure exact model/revision/digest/quant/runtime, accuracy and task completion, source fidelity, tool correctness, p50/p95 latency, time to first token, prompt/decode speed, cold/warm load, peak VRAM/RAM, GPU residency, energy/resource proxies, escalation and rework. Use repeat trials for finalists and deterministic tests where possible. Include sustained multi-turn task completion, not just single-response microbenchmarks. Specialist models are tested against relevant tasks, not penalised for unsupported modalities. Compare to historic incumbent evidence with matched replay/controls; reinstall only necessary controls if comparability cannot otherwise be established.

### 4. Laya is a first-class experimental lane

Coordinate with the existing ready card `automation/review/agent-tasks/ready/2026-10-01-system-one-research-decision-layer.agent-task.md` and the continuous local-agent lab inbox card; reuse their contracts, fixtures and acceptance receipts. System One's implementation evidence is not evidence of live Laya qualification. Discover the exact current Laya checkpoint/package, native primitives and adapter, resolve local runtime and licence, then execute real calls through the existing typed-decision interface. Evaluate Choice, Score and Noul independently, CPU and batch feasibility, probability calibration (Brier score or suitable native equivalent), confidence/abstention, false-confidence, latency, and downstream correction burden. If a primitive lacks native support, report unsupported rather than emulating it. Compare on shared held-out historical decisions with deterministic heuristics, eligible CLM-8B/Jev evidence or qualified local generative baselines, and independent strong-model/human labels; do not incur remote costs or activate other providers without permission.

Have Opus reason specifically about recurring low-cost decisions across PhD, backend and personal workflows: paper/gap triage, next-action selection, evidence-ceiling warnings, continuation vs stop, preflight/route selection, escalation, tool/action admission, best-of-N selection when supported, and verifier flags. Quantify potential generative calls avoided, including false-positive/negative consequences and replayed cascade outcomes. No Laya final inclusion/exclusion, evidence promotion, safety or authorial decisions. Begin zero-shot; consider a tuned head only where held-out evidence and sufficient labels justify a separate governed change. No artificial second decision layer.

### 5. Portfolio decision and delivery

Have the strong model synthesise a per-workflow evidence matrix and Pareto frontier (quality, end-to-end latency/throughput, resource use, cost, reliability). Recommend the minimum viable retained model set, explicit alias/task/host qualification, deterministic-first routes, specialist chaining, and escalation rules. Compare legacy versus proposed portfolio on representative historical replays and actual low-risk production-path canaries; quantify expected/observed gains separately. Retain/re-pull an incumbent only if measured evidence warrants it or rollback requires it. Remove rejected and superseded candidate weights when safe; accurately reconcile `config/models.yaml` with live inventory; do not silently disable a useful capability. A no-qualified-candidate outcome is valid and must restore a safe known-good route.

Deliver within existing result_path: historical demand analysis, frozen corpus and manifest, raw/reproducible results and exceptions, model-by-workflow decision matrix, Laya native decision/calibration and cascade evaluation, before/after inventory and uninstall record, rollback evidence, precise routing/config diff and production canary evidence. Coordinate remaining multi-step unattended agent work with the existing continuous local-agent lab card; no duplicate runtime implementation. Apply the current deterministic checks -> newest Sol verifies exact head/evidence -> newest Opus decides chain before consequential merge/acceptance/closure. No unsupported claims of running, model promotion or research validity. Stop local candidate testing as soon as all frozen required capabilities are adequately covered by qualified local models or explicitly accepted existing deterministic/paid fallback routes, Laya has received its focused evaluation (or a documented genuine blocker), and no material uncertainty remains that would change the portfolio decision. Do not continue installing models solely to complete the shortlist or improve a leaderboard. For each untested prospect record research-only rejection/deferment with rationale; if any essential capability remains uncovered after credible prospects are exhausted, record the gap and safe fallback rather than claiming success. Complete the old-suite disposition, route health/fail-closed and verified fallback checks, and strong-model portfolio review before closing. Keep shipping-first admission and existing protected gates.



## Objective and stop condition

Improve lab/home AI capability by screening **genuinely recent model releases**, not spending compute evaluating older potential challengers because they were present in an earlier shortlist. Existing qualified models remain baseline controls and are not needlessly re-benchmarked. Integrate only candidates that demonstrate a real improvement. **Uninstall proven-unused weights promptly**, before any new downloads if available storage or peak temporary disk demand requires it.

This is a finite consolidation task, **not** an evergreen model-discovery service, new router, new task queue or blanket upgrade to newer weights. A model's age alone does not mean it is inadequate or unused. Stop when eligible recent candidates have been screened only as justified, all reachable in-scope installed weights have a disposition, safely unused weights have actually been removed, and approved integrations and affected routes pass verification.

## Ownership and admission

1. Inspect **live** `tyecam1/odysseus@dev`, current model registry and routing code, queue, latest LM evidence, tests, existing model-role evaluation work and host state before edits. `AGENTS.md`'s shipping-first priority controls when this inbox task can be admitted. Deduplicate against current ready/active model-evaluation tasks rather than re-running their accepted work.
2. Odysseus alone owns shared host/model routing, evaluation, telemetry, runtime and cleanup policy. `misumi` remains the household/domain knowledge authority; `obsidian-PhD` owns research/acceptance; S2-E1 owns experiment measurement software. No duplicate backend/model configuration in these repos.
3. Use `aoteru preflight` (or existing API equivalent), live qualified worker selection, governed write leases and existing approval gates. Never infer a host is reachable from historical documentation. New subscription executor versions are resolved by policy, not pinned here.
4. Benchmarks are sequential per physical GPU; experiments have priority. Respect `gpu_priority: yield_to_experiment`, home gaming/load admission, loopback/private exposure, laptop no-local-inference policy, and Jetson `experiment-edge` exclusion from generic model routing. Do not alter robot control or research evidence.
5. Prefer current `evals/local_models/`, `BenchmarkResult`, `RoutingDecision`, `config/models.yaml` and existing rollout mechanisms. No auto-tuning daemon, alternative SQLite, additional serving stack or perpetual discovery loop.

## Stage A. Read-only per-host inventory and baseline

For the lab RTX 3080 10 GiB / ~125 GiB RAM, home RTX 3070 8 GiB / 32 GiB RAM, and any *verified accessible* dedicated device:

- Attest actual GPU, driver, VRAM, RAM, storage, runtime versions, service state, remote access, running workloads, and live installed model identity. Treat July/August repository records as history, not current inventory.
- Enumerate Ollama tags **and underlying blob digests/refcounts**, Hugging Face cache snapshots, downloaded GGUF/safetensors, llama.cpp scratch or standalone server assets, voice/ASR/TTS and OCR/vision model files, unused benchmark scratch downloads, and model weights in container/data directories if present. Never search or report secrets. Keep per-host size and exact source/revision/quant/runtime when discoverable.
- Discover all consumers before calling a model unused: approved Odysseus aliases; routing/worker services; current personas and FCC/tool-call fallback; active sessions; speech/voice services (Kokoro, faster-whisper); embeddings/rerankers; experiment/research processes; rollback/failover policy; config, startup scripts, jobs, scheduled tasks, and explicit pending approved deployments. Check real process/route activity, not only YAML mentions.
- Preserve separate categories: `active-qualified`, `active-specialist`, `required-fallback`, `candidate-under-test`, `unused-confirmed`, `ambiguous/blocked`. Unbound or currently idle is **not by itself** `unused-confirmed`. Historical files and cached artifacts must not create imaginary current consumers.
- Immediately record each host's free/total disk space, sizes of model stores, existing routing bindings and the dependency/rollback evidence needed for safe removal. This **minimum safe inventory is the prerequisite for uninstall**, not the full benchmark or exhaustive retrospective. Do not download until expected peak storage (model + temporary downloads/caches + safety headroom) is available. Finish the full classification iteratively; do not delay safe early removal just to complete a comprehensive report.

## Stage B. Recent-release gate and bounded model challenge

**Recency is an admission filter, not a quality score.** At execution, check the official release date and substantive model revision of every proposed *new* challenger. Default: **only models first released or substantively updated within the preceding 60 days** are eligible for new evaluation. An older model may enter only on a recorded, material uncovered capability where no suitable recent candidate exists; require an explicit exception rationale. A recent README edit, model upload timestamp or quantisation of unchanged older weights does not reset model age. If official dates cannot be verified, classify as unverified and do not download speculatively.

**Do not evaluate months-old newly proposed models merely because an earlier discovery list included them.** Keep still-functional older installed incumbents as controls using existing LM1–LM4 evidence, with only the smallest real-path smoke tests required for a replacement or regression. No chronological pressure to replace an adequate model. Screen only the smallest number of eligible recent challengers with plausible task and hardware benefits, one new candidate/download at a time. Recheck licence, weight/quant format, architecture and runtime support before acquisition; record exact artifacts. **Run Stage D's early-cleanup gate first whenever storage headroom is insufficient.**

### Home, priority

- Freshness-check `nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB` (reported October 2026) as a possible interactive assistant/tool-use challenger.
- Treat `Qwen/Qwen3.5-4B` and `ibm-granite/granite-4.2-3b` as **historical nominations, not automatic evaluations**. Skip if outside the rolling release window, unless the narrow capability exception applies. Discover current releases in their place, but only where there is a verified gap and disk budget.
- Incumbents: existing qualified `qwen3:8b`, plus `llama3.1:8b` where it still serves FCC fallback. Preserve evidence that `qwen2.5-coder:7b` previously emitted non-executable tool-call JSON; test each new model **through the actual FCC/Odysseus protocol**, not only standalone text generation.
- Test persona voice, correct tools/arguments, strict JSON schema, zero-cloud local turns, memory/grounding, fallback, prompt-injection refusal, p50/p95 end-to-end latency and the ~5 s desired response with the existing 12 s model budget. Do not displace usable `Kokoro` merely for recency.

### Lab, priority

- Challenge `local-fast` with Bolt only after verifying its release/revision meets the recency gate and it offers a plausible material advantage. Treat `Granite 4.2 8B/3B` as stale until verified current; do not benchmark simply because they were in the previous list.
- Preserve existing qualified LM4 baselines: `qwen3:8b`, `gpt-oss:20b`, `ornith:9b`, `nemotron-3.5-lightning:30b-a3b`, `gemma4:12b`, and the narrowly qualified `qwen3.5:9b` classifier. Reuse LM1–LM4 test evidence and repeat only needed tests.
- Retrieval only where a **measured quality, memory or throughput gap** exists: first inspect the existing lexical-safe baseline and usage of the installed embedding/reranker 8B artifacts. Do not launch new benchmarks of older `Qwen3-Embedding-0.6B/4B` or `Qwen3-Reranker-0.6B` variants merely to shrink memory; shortlist only newly eligible releases unless a verified resource constraint creates a material exception. For an admitted challenge, measure recall@k, MRR, contradiction recovery, source attribution and total cost on real PhD questions. No global semantic retrieval activation without PhD research acceptance.
- Document recovery only if extraction failures are a real bottleneck **and** a recent candidate passes the recency gate. Check `nvidia/Nemotron-3.5-Parse` and `PaddlePaddle/PaddleOCR-VL-1.5` dates at execution, and compare only eligible models with the current extraction pipeline on difficult PDFs. Require faithful numbers, reading order, table structure and page provenance; OCR never becomes canonical source truth.

### Optional, dependent work

- Home ASR: if live faster-whisper accuracy/latency is deficient, discover **recent** applicable speech models; the previously named `nvidia/parakeet-tdt-0.6b-v3` and `Qwen/Qwen3-ASR-0.6B-hf` are not automatically eligible and require date checks/exception. Preserve working Kokoro TTS and voice map.
- Jetson/ROS: no automatic installation on the 8 GB Orin Nano. If S2-E1 owners identify a measured RGB-D localisation shortfall and approve a specific evaluation, create **one domain-owned follow-up** for a small specialised model (for example YOLO26 Nano). No safety claim, robot motion authority, Jetson general-LLM worker, unqualified model-induced latency, or unrelated perception scope expansion.
- Explicitly exclude repeat evaluation of already-rejected large families (Qwen3.6-35B, Qwen3.8-27B, Gemma 4 26B-A4B) absent new evidence invalidating the prior result.

For any **eligible recent candidate actually considered for promotion**, freeze a small real-task corpus and score before comparison. Include at least three independent trials for a material promotion decision, more for nondeterministic or safety-relevant failures; avoid broad synthetic matrices. Do not retest old, already-screened challengers or unchanged qualified incumbents to satisfy a notional comparison count. Report model+exact weight revision+quant+runtime+context+GPU residency/offload alongside actual quality, latency, memory and energy/resource proxies. Use independent cross-provider verification when required; one model grading its own output is insufficient.

## Stage C. Minimal integration and rollout

1. For each candidate, choose `retain incumbent | qualify candidate for named task/host | reject | insufficient evidence`. A candidate must meet non-inferior task quality and demonstrate a meaningful latency, reliability, capability or resource benefit; do not invent arbitrary universal floors.
2. Integrate winners **only through existing** Odysseus aliases and per-host qualification/evidence, existing model-serving endpoints and bounded provider contracts. Keep home/lab bindings independent when their hardware differs. Model existence is not approval to route to it.
3. Stage shadow/canary, update references and fallbacks, preserve reversible original configuration, and prove real production-path tool execution and private network exposure. Respect regulated/research approval boundaries and experiment GPU yielding.
4. Record exact observed benefit. If no challenger clears the acceptance gate, retain the incumbents; a no-change decision is a valid result.

## Stage D. Mandatory storage-first and final unused-model cleanup

**This stage can run in two passes, and its first pass may precede Stage B or C.** After Stage A's minimum safe inventory, calculate available storage and estimated *peak* additional requirements for selected model weights, quantisation, downloads, caches and rollback headroom. If storage is insufficient or margin would be unsafe, **remove confirmed-unused artifacts before downloading/evaluating anything**. Even with sufficient headroom, remove clearly unused standalone benchmark weights early when it is safe and avoids pointless storage pressure. Do not reserve excessive space for speculative candidates.

**Completion requires actual cleanup on every reachable, eligible host, not just recommendations.** Pass 1: early, non-disruptive removal of confirmed-unused artifacts. Pass 2: removal of now-superseded weights after candidate canary, fallback and rollback gates. Never delete a still-used incumbent merely to make room for an unqualified challenger.

For every installed weight/artifact classify with a verifiable consumer/absence reason. `unused-confirmed` requires all of:

1. Not selected by any active or qualified alias, household/FCC persona route, research/measurement path, ASR/TTS/vision path, approved fallback, service, container image, scheduled task or live process.
2. No approved pending deployment or model benchmark needs this exact artifact; no unrecorded cross-host use. Inspect recent routing telemetry when available, and explain any inadequate observation window. Lack of telemetry alone must not be treated as proof of no use.
3. If shared blobs, symbolic links or hard links are involved, confirm reference counts and that removal cannot invalidate another retained model. Distinguish `ollama rm <tag>` from unsafe deletion of backing shared blobs. Do not delete arbitrary HF cache snapshots used by other revisions/tools.
4. The exact model/revision/quant, size, source and offline/online recovery procedure are recorded. Back up the governing configuration; demonstrate that rollback can re-pull/recreate the former route and confirm any licensing or access dependency. If recovery is genuinely unavailable, do **not** remove without explicit operator approval.
5. For a production-selected incumbent being superseded, the replacement has passed its real-path canary and the agreed rollback policy either no longer needs local weights or explicitly approves re-download-based recovery. Never uninstall the last known-good fallback before this gate.

For confirmed unused weights, uninstall with the **supported model/runtime operation** (e.g. `ollama rm`, `hf cache rm` or equivalent cache-manager operations with exact keys; controlled scratch removal only for owned, identified directories). Do not recursively delete `~/.cache/huggingface`, `~/.ollama`, model-serving data roots, indexes, ROS bags, calibration data, credentials, Docker volumes, repos or human data. Reject glob-based uninstalls. Keep local model artifact names/digests out of secret logs only as needed; credentials never appear.

Order: as soon as safe, uninstall unused standalone experimental weights and rejected/non-production candidates **before model acquisition if storage is tight**; then run eligible candidate evaluation/integration; then remove superseded active variants only after canary and rollback gates. Examine duplicate quantisations and benchmark-only copies, but preserve distinct artifacts still needed for accepted comparisons, active consumers or approved fallbacks. Remove temporary benchmark servers/processes **only if verified owned by this task**. Do not stop another user's GPU work.

For `ambiguous/blocked`, **retain**, record exact conflict, host/access limitation and required decision, and continue all safe removals. Host unreachability does not count as a completed cleanup. Require explicit operator authorisation at the existing governed host-change gate for any consequential/irreversible production removal; safe model deletions permitted by the approved task scope can proceed after all above guards.

Generate before/after per-host audit:
`installed models (tag/revision/digest/size/status) | retained reason | deleted reason | validation | bytes reclaimed | remaining unavailable/ambiguous | rollback source`.

Update `config/models.yaml` installed-candidate states to match **actual** live inventory. Remove dead executable references, never erase genuine historical evaluation evidence. Do not count merely marking an unused model as unavailable as uninstalling it.

## Stage E. Verification and closure

- Run existing model-registry, routing, endpoint, role, lease/authority, model eval and household-integration regressions; no weakened safety, tool correctness, research integrity or persona acceptance.
- Re-run a live task for every retained qualified alias and every changed host-specific route; validate failover, external provider escalation, context bounds, home gaming admission, lab experiment GPU priority, private port bindings and affected voice/ASR/vision consumers.
- After deletion, independently re-inventory Ollama/HF/standalone artifacts, disk reclaimed and actual service/process state. Verify no missing active model, dangling alias, broken embedding query, disabled approved fallback or unintended deletion.
- Record which models were added, promoted, retained, rejected and **actually uninstalled**, their sizes and exact revision/digest, any instances held for manual review, latency/quality changes, source and test provenance, PR/commit/HEAD and rollback commands.
- Stop after early safe cleanup, at most one **recency-gated** shortlist pass and justified recent finalist comparison, integration and final cleanup. Do not open further generations of discovery merely because new Hugging Face releases appear. At most one concise follow-up for a genuinely blocked, material capability.

## Acceptance checklist

- [ ] Current `dev`, queue priorities, existing LM work, host eligibility and leases reconciled before mutation.
- [ ] Lab/home full live model inventories and role/consumer/dependency graph recorded, including voice, retrieval and fallbacks.
- [ ] Proposed challengers have independently verified substantive release dates; months-old nominees skipped unless a material capability exception is recorded. Existing incumbents are not gratuitously re-evaluated; only evidenced improvements are promoted.
- [ ] No duplicate router, queue, database, cache authority, model server or PhD research authority introduced.
- [ ] Live free space and planned peak disk demand are assessed **before downloads**; safe unused weights are uninstalled early if needed, and an initial before/after space check is recorded.
- [ ] Every installed model has a disposition; all `unused-confirmed` weights on reachable hosts are uninstalled via supported commands in early and/or final cleanup.
- [ ] Shared model blobs, protected fallbacks, model data and research/ROS artifacts preserved; ambiguous items retained with a named blocker.
- [ ] Before/after exact inventories and reclaimed bytes verified, and `config/models.yaml` matches real inventory.
- [ ] All affected active models and routes pass production-path regression, with independent review and rollout authorisation where needed.
- [ ] Evidence package records acceptance, blockers, rollback, source links and final HEAD. No unsupported claim that offline hosts were cleaned.
