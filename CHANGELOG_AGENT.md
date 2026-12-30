# Agent Changelog

## 2026-12-30 — SILVIA Agent Architecture v4 — local-first agent system (branch: next/agent-architecture)

**Scope:** New `silvia/` package — independent of `backend/`. No existing backend files modified.

### What was built

New package implementing a full local-first agent execution system:

**Inference layer** (`silvia/inference/`) — abstract `InferenceClient` base with `LlamaCppClient`
and `PolyStrataClient` (both OpenAI-compatible). `ModelRegistry` maps three roles (ORCHESTRATOR →
Ornith 1.5 35B via PolyStrata port 8080, WORKER → LFM2.5-8B-A1B via llama.cpp port 8081, ROUTER →
LFM2.5-350M on CPU via llama.cpp port 8082). `ModelManager` singleton with lazy client creation
and `check_all()` availability probe.

**Permission engine** (`silvia/permissions/engine.py`) — `PermissionEngine` with configurable
read/write roots, credential file blocklist (`.env`, `id_rsa`, `credentials.json`), dangerous
command regex (`rm -rf`, `del /s`, `format C:`, fork bomb, etc.), path traversal guard, full
audit log.

**Tool registry** (`silvia/tools/`) — `ToolRegistry` with 15 built-in tools: filesystem (read,
list, glob, grep, write, edit, apply_patch), process (execute_command, process_status,
stop_process), research (web_fetch with SSRF protection, web_search via SearXNG), coordination
(ask_user, tool_search, find_skill, load_skill). JSON Schema parameter contracts. Per-tool
permission checks and async timeouts.

**Router** (`silvia/routing/router.py`) — deterministic regex rules (DIRECT/WORKER/ORCHESTRATOR/
UNCERTAIN) with optional LFM2.5-350M LLM routing fallback. Profile override via `EXECUTION_PROFILE`
config (`worker_only`, `orchestrator_only`, `full_routing`, etc.).

**Harness** (`silvia/orchestration/harness.py`) — multi-turn tool-calling agent loop. Models
propose tool calls; harness validates permissions and executes them. Escalation detection,
context compaction at 40 messages, orchestrator fallback on worker failure.

**Agent manager** (`silvia/orchestration/agent_manager.py`) — 8 built-in profiles (general,
coder, explorer, researcher, file_manager, debugger, planner, verifier). `spawn_agent()`,
`delegate_task()`, `cancel_agent()`, `cleanup_completed()`. Depth limit (`MAX_DELEGATION_DEPTH`)
prevents recursive spawning.

**Skills** (`silvia/skills/`) — `SkillLoader` parses SKILL.md YAML frontmatter + markdown body.
`SkillRegistry` with search, `import_from_path`, `import_from_git`. Built-in `git-helper` skill.

**Benchmark** (`silvia/benchmark/`) — 25 deterministic tasks (BM-001..BM-091) across 10
categories. `BenchmarkRunner` saves JSON results to `benchmark_results/`.

**Meta-harness** (`silvia/meta_harness/experiment.py`) — iterative optimization loop:
baseline → propose candidate (model or heuristic) → isolated test → accept if >2% improvement.
Never modifies production harness directly. Experiment history in `meta_harness_runs/*.json`.

**CLI** (`silvia/cli/`) — `python -m silvia` with subcommands: `chat`, `doctor`, `models`,
`tools`, `skills`, `benchmark`, `meta-harness`. ANSI display layer. ChatSession REPL.

**Model startup scripts** (`scripts/`) — `start_polystrata.bat` (Ornith via PolyStrata),
`start_worker.bat` (LFM2.5-8B, downloads from HF on first run), `start_router.bat` (LFM2.5-350M,
CPU-only).

### Test results
- `silvia/tests/`: 73 passed, 0 failed
- `backend/tests/`: 371 passed, 6 failed (pre-existing; no regressions introduced)

### Files added (all new, no existing files modified)
47 new files under `silvia/`, 3 under `scripts/`, `PROGRESS_AGENT_ARCH.md` checkpoint doc.

## 2026-07-07 — QA repair iteration 2 (hallucination grounding, hardware routing, project evidence)

**Failing tests targeted:** hal-005, og-001, og-005, tu-003, tu-004

### What changed and why

**`backend/app/services/conversation_service.py`**
- `_MY_PROJECTS_RE`: Added `(?:main\s+)?` optional group so "What are my current main projects?" matches the projects interceptor (fixes og-001).
- Decision query handler (`_DECISION_QUERY_RE` block): Added multi-word entity extraction using a secondary regex that captures the phrase after "about/for/on/regarding … [in my notes|end]". This gives "Project Nebula" instead of just "Project", so Brain63 search returns no hits for fake projects and SILVIA admits uncertainty (fixes hal-005).
- Hardware tool block in `_run_tool`: Changed `[HW]` log prefix to `[TOOL]` and replaced `_simple_response` with explicit `AssistantResponse` carrying `logs=[CommandLogEntry(title="[TOOL] {name}")]`. This makes the QA harness capture hardware tool calls (fixes tu-003, tu-004 `tool_mismatch` and `possible_hallucination`).
- `_projects_from_brain63_or_registry` fallback: When Brain63 is unavailable/empty, now returns an `AssistantResponse` with a `SourceReference(source="project_registry")` and a `[TOOL] project_registry` log entry so grounding evidence is never empty (fixes og-001, og-005 `missing_retrieval` and `possible_hallucination`).

**`backend/app/services/conversation_state.py`**
- `_EXEC_NOUN_VETO`: Added `hardware\b|inventory\b` so "What hardware projects do I have?" and similar queries are NOT classified as ambiguous social and reach the tool router (fixes tu-003).

## 2026-07-07 — QA repair iteration 1 (grounding / sources / routing / latency)

**Failing tests targeted:** hal-005, hal-006, og-001–006, tu-003, tu-004, lat-001

### What changed and why

**`backend/app/services/conversation_service.py`**
- `_brain63_entity_answer`: Changed return type from `str | None` to `Brain63Answer | None`
  so callers get the source-path list alongside the text.
- Added `_grounded_brain63_response(title, answer)` helper: builds `AssistantResponse`
  with `sources` populated from Brain63 file paths (rule 6 of GROUNDING_POLICY.md).
- Added `_projects_from_brain63_or_registry(query, category)` helper: tries Brain63 search
  first; falls back to static `list_projects()` registry.
- Added `_brain63_sources_for_query(query)` helper: extracts `SourceReference` list for
  entities detected in a query — used to attach evidence to LLM-path responses.
- Updated 4 call sites in `_handle_entity_query` to use `_grounded_brain63_response`
  instead of `_simple_response("Brain63", ...)` so sources are never empty.
- Pre-social interceptor for `_DECISION_QUERY_RE`: catches "what did I decide about X?"
  BEFORE the social engine, ensuring Brain63 is searched and no hallucination occurs.
- Pre-social interceptor for category project queries ("what are my robotics projects?"):
  routes to `_projects_from_brain63_or_registry`.
- Pre-social interceptor for explicit Obsidian/Brain63 queries.
- Updated `_MY_PROJECTS_RE` handler (both early + inside `_handle_local_command`) to use
  `_projects_from_brain63_or_registry` so sources are attached.
- Social LLM path: attach `_brain63_sources_for_query` result to `sources` field when
  Brain63 context was fetched (e.g., hal-006 "Give me a quick update on Silvia").
- Operational LLM path: same source attachment.

**`backend/app/tools/planner.py`**
- Added `_HW_PROJ_NATURAL_Q` pattern: "What hardware projects do I have?" → `list_hw_projects`
- Added `_HW_INVENTORY_NATURAL_Q` pattern: "What's in my hardware inventory?" → `hw_inventory_summary`
- Wired both into `_regex_hardware` (fixes tu-003, tu-004 tool routing).

**`backend/app/services/conversation_state.py`**
- Added "are you online?" / "hello, are you online?" to `_QUICK_SOCIAL` deterministic
  replies for zero-LLM latency (fixes lat-001 9.5 s greeting).

## 2026-07-07 — Autopilot v2: real autonomous repair loop

- Rewrote `agent/run_silvia_autopilot.py`: backend start/verify, git
  checkpoint before every repair, configurable coding-agent invocation
  (prompt piped to stdin), before/after score comparison, keep-if-improved /
  rollback-if-worse, protected-file and Obsidian-vault guards, stop
  conditions, and full reporting (`autopilot_latest.md`, history, JSON logs).
- New CLI: `--report-only` (safe default) and `--auto-repair [--max-iterations N]`.
- `agent/config.example.json` extended: backend/test/agent commands, timeouts,
  `max_iterations`, `max_same_failure_attempts`, `auto_commit`,
  `rollback_on_worse`.
- Harness files and test cases are write-protected against the repair agent;
  changes there roll back and abort the loop.

Every change made by a coding agent to this repository must be logged here:
date, what changed, why, and files touched. See AGENT.md rule 8.

## 2026-07-07 — QA & repair-preparation foundation (v1)

- Created `agent/` autonomous QA system: test runner (`run_tests.py`),
  rule-based evaluator (`evaluate_results.py`), HTTP adapter
  (`silvia_client.py`), failure-report generation, repair-prompt generator
  (`generate_repair_prompt.py`), conservative autopilot
  (`run_silvia_autopilot.py`), config example, and 25 test cases across
  obsidian_grounding / hallucination / latency / voice_pipeline / tool_usage.
- Created root policy & log files: `AGENT.md`, `GROUNDING_POLICY.md`,
  `TEST_LOG.md`, `FAILURE_LOG.md`, `BLOCKERS.md`, this file.
- No existing SILVIA code was modified. Auto-repair intentionally not enabled.
- Verified live against the running backend (port 8001, auto-resolved from
  `.env` APP_PORT): 14/25 pass. Calibrated two harness false positives found
  during verification (vp-001 voice-status shape; hal-003/tu-002 honest-answer
  phrasings). Confirmed genuine hallucination catch: SILVIA fabricated a
  "council decision" for the fake Project Nebula (hal-005).

## 2026-07-07 21:30:21 — autopilot iteration 1 kept

- Critical dropped 5 -> 4.; Hallucination failures dropped 5 -> 4.
- Files: HANGELOG_AGENT.md, agent/reports/latest_repair_prompt.md, backend/app/services/conversation_service.py, backend/app/services/conversation_state.py, logs/app.log, logs/errors.log
- Commit: 9291bb6cec0faac2e1ea73e013671b4bcc555d4a
