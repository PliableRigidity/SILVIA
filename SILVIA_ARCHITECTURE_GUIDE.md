# SILVIA — Architecture Guide & Self-Study Reference

> **Status:** Evidence-based, read-only analysis. Nothing in the codebase was modified to produce this document.
> **Date:** 2026-12-23 · **Working tree:** `C:\Users\IshaanV\Documents\GitHub\CMD-CTR`, branch `main` (with a large uncommitted orchestration rebuild — see §2).
> **How to read it:** Every architectural claim is tied to a concrete `file:line`. Where documentation and code disagree, the **code wins** and the discrepancy is flagged. Simplified "what it is" explanations come first in each section; the deeper "how it works" follows.

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Repository Map & the Three+ Generations](#2-repository-map--the-three-generations)
3. [Vocabulary: LLM vs Inference Engine vs Harness vs Infrastructure](#3-vocabulary-llm-vs-inference-engine-vs-harness-vs-infrastructure)
4. [Architecture Diagrams](#4-architecture-diagrams)
5. [Layer-by-Layer Breakdown](#5-layer-by-layer-breakdown)
   - [5.1 Input & Communication](#51-input--communication-layer)
   - [5.2 Orchestration & Planning](#52-orchestration--planning)
   - [5.3 Tool Calling](#53-tool-calling)
   - [5.4 Context Engineering](#54-context-engineering)
   - [5.5 Memory & Knowledge](#55-memory--knowledge)
   - [5.6 Verification, Repair & Error Recovery](#56-verification-repair--error-recovery)
   - [5.7 Model & Inference](#57-model--inference)
   - [5.8 Infrastructure & Deployment](#58-infrastructure--deployment)
6. [End-to-End Execution Walkthroughs](#6-end-to-end-execution-walkthroughs)
7. [SILVIA as an Agent Harness](#7-silvia-as-an-agent-harness)
8. [Meta-Harness Readiness Assessment](#8-meta-harness-readiness-assessment)
9. [Technical Assessment](#9-technical-assessment)
10. [Technical Glossary](#10-technical-glossary)
11. [Current Limitations & Unanswered Questions](#11-current-limitations--unanswered-questions)

---

## 1. Executive Summary

**What SILVIA is.** SILVIA ("Strategic Intelligence, Logistics, Voice & Integrated Assistant") is a **local-first personal command center**: a Python/FastAPI backend that talks to local LLMs through **Ollama**, a React single-page UI, a voice pipeline (wake-word → STT → LLM → TTS), and a large set of *deterministic* tools for controlling the user's desktop, infrastructure (nodes/SSH/robots), hardware-project inventory, tasks/calendar, and a **read-only** view of the user's Obsidian "Brain63" vault. Its explicit design goal (`AGENT.md:15-22`) is to answer **truthfully and grounded in real data**, never to hallucinate project facts.

**The single most important architectural fact** is that SILVIA is a **hybrid, two-generation system mid-migration**:

- A **legacy core** — `ConversationService` (`backend/app/services/conversation_service.py`, **8,434 lines, one class**) plus a **5,297-line regex planner** (`backend/app/tools/planner.py`) — still does essentially all of the real request handling. It is an *ordered cascade of early-return interceptors*, and tool selection is **deterministic regex/keyword matching**, not LLM tool-calling, in the overwhelmingly common path.
- A **newer "authoritative orchestration" layer** (`backend/app/orchestration/*`, an uncommitted Phases 0–10 rebuild) wraps and instruments that legacy core with a typed task model, a one-route-per-request **authoritative router**, a 34-entry **capability registry**, a deterministic **multi-step task executor**, **postcondition verification**, and **provenance-aware memory**. It is genuinely on the live path, but it currently *owns* execution for only one intent family (`desktop_control`); everything else is routed back into the legacy adapter.

**Is it a workflow or an autonomous agent?** Primarily a **fixed, deterministic workflow** with an *optional, narrowly-gated* autonomous agent loop (Hermes/`ExecutionEngine`, max 5 iterations, only for long multi-step queries). See §7.

**Does it "learn"?** Only through **external memory (retrieval-augmentation)** — conversation embeddings, durable user facts, a project-memory store, and a knowledge graph. **There are no model weight updates anywhere** (§5.5).

**How reliable is it?** The project's own deterministic reliability benchmark (`backend/tests/evaluation/`, 493 cases) reports **93.5% overall accuracy and a 0.0% false-success rate** — i.e. the rebuild's structural guarantee that *a failed/blocked/unverified action is never reported as success* holds (`OPEN_SILVIA_PHASE11_RELIABILITY_EVALUATION.md`). Remaining errors are language-understanding gaps (colloquial phrasing), not routing-safety failures.

**Notable verified gaps** (details in §9/§11): HTTP token-streaming is effectively disabled (`/chat/stream` returns one full frame; the real token generator is orphaned); the Phase-17 **safety gate is bypassed by every registry-migrated capability** and is **fail-open**; launch **verification can never return `VERIFIED`** in production (no process checker installed); the semantic-memory **retroactive backfill is broken** (column mismatch → indexes 0 at boot); and several documented features (KOSINE memory backend, vision inventory) are **absent or disabled** in this tree.

---

## 2. Repository Map & the Three+ Generations

SILVIA's repository is an **archaeological site**: multiple generations of the project coexist, only some active. Classifying them is step one.

### 2.1 Lineage

```mermaid
timeline
    title SILVIA / CMD-CTR generations
    Gen 1 (origin) : MAGI decision engine : backend/modes/decision + magi_ui : endpoint /api/decide
    Gen 2 (primary) : SILVIA command center : backend/ + frontend/ : endpoint /api/chat
    Gen 3 (rebuild, uncommitted) : Authoritative orchestration : backend/app/orchestration/* : Phases 0-10, Oct 2026
    Gen 4 (persona) : Capri desktop companion : capri-silvia/ (separate C#/.NET repo) : Nov 2026
```

- **Gen 1 — MAGI** (`PROJECT_DESCRIPTION.txt`): a *multi-brain decision-support* system. Three "brains" (SARASWATI/LAKSHMI/DURGA) deliberate, debate, and vote on candidate actions; a chair (VIVEKA) summarizes. This survives today as **decision mode** (`backend/modes/decision/`, §5.2.5) and the alternate `magi_ui/` frontend.
- **Gen 2 — SILVIA command center** (this repo's main identity, `README.md`, `AGENT.md`): the FastAPI assistant + `frontend/` React SPA. This is the **primary active system**.
- **Gen 3 — Orchestration rebuild** (`OPEN_SILVIA_*.md` docs, `backend/app/orchestration/`): a disciplined re-architecture layered *over* Gen 2, currently **uncommitted** (`git status` shows all orchestration files as `M`/`??`). It is wired into the live entry point.
- **Gen 4 — Capri** (`capri-silvia/`, a **nested, separate git repo**): a C#/.NET Windows "desktop pet" persona companion that consumes SILVIA's backend over HTTP as a client. Different license (PolyForm Noncommercial), different voice stack (ElevenLabs).

### 2.2 Top-level directory classification

| Path | What it is | Classification |
|---|---|---|
| `backend/` | FastAPI backend — the real SILVIA | **ACTIVE (primary)** |
| `backend/app/orchestration/` | Gen-3 authoritative layer (typed tasks, registry, verifier) | **ACTIVE, uncommitted rebuild** |
| `backend/app/services/` | All business logic incl. the 8.4k-line `ConversationService` | **ACTIVE (legacy core)** |
| `backend/app/tools/` | Deterministic tool functions + the 5.3k-line regex `planner.py` | **ACTIVE** |
| `backend/modes/decision/` | MAGI 3-brain decision engine | **ACTIVE (decision mode)** |
| `backend/voice/`, `backend/app/voice/` | STT/TTS/VAD/wake-word engines | **ACTIVE (`stt_only` default)** |
| `backend/memory/`, `backend/app/memory/` | SQLite base + 6-provider memory abstraction | **ACTIVE** |
| `frontend/` | React 18 + Vite SPA (package name `magi-frontend`), port 8001 | **ACTIVE (primary UI)** |
| `agent/` | Autonomous QA / autopilot harness | **ACTIVE (dev tooling)** |
| `backend/tests/` | 136+ orchestration regression tests + 493-case eval | **ACTIVE** |
| `magi_ui/` | Alternate MAGI decision UI (`/api/decide`, port 8000) | **EXPERIMENTAL / not active** |
| `silvia_v2_ui/` | Next.js/`vinext` attempt — build artifacts only, **no source** | **ABANDONED / dead** |
| `capri-silvia/` | Separate C#/.NET desktop companion (nested repo) | **EXTERNAL companion product** |
| `backend/app/integrations/kosine/` | KOSINE memory backend | **REMOVED in `main`** — orphaned `.pyc` only; lives on branch `feature/kosine-memory-provider` |
| `silvia-agent/` | Node-side telemetry agent (polled by backend) | Supporting component |
| `docs/` | ~35 docs; several predate Gen 3 and have drifted | Reference (verify against code) |
| `OPEN_SILVIA_*.md` | Gen-3 rebuild's own audit/design docs (Oct 2026) | Reference (mostly accurate; some stale lines) |

### 2.3 Backend internal map

```
backend/
  app/
    main.py                      # create_app() one-liner
    core/application.py          # app factory, lifespan, 38 routers, 6 background loops
    core/auth_middleware.py      # optional API-key auth (off by default)
    api/*.py                     # 38 FastAPI routers; api/assistant.py = /chat + /chat/stream
    orchestration/               # GEN-3 authoritative layer
      assistant_router.py        #   AssistantPlatformRouter.orchestrate (live entry)
      task_interpreter.py        #   raw request -> typed TaskRequest (compat shim)
      authoritative_router.py    #   one AuthoritativeRoute per request
      entity_resolver.py         #   apps/projects/nodes/services -> canonical identity
      capability_registry.py     #   34 Capability dataclasses (single source of truth)
      capabilities/*.py          #   desktop, local_read, infrastructure, remote_services, productivity
      task_models.py             #   TaskRequest/Plan/Step, ExecutionOutcome, VerificationOutcome
      task_executor.py           #   deterministic dependency-aware multi-step scheduler
      verification.py            #   postcondition policies + active checks
      memory_provenance.py       #   provenance-tagged facts, deictic resolution, bounded context
      tracing.py                 #   per-request observational trace store (ring buffer, 200)
      execution_engine.py        #   Hermes agentic loop (<=5 iters), gated to multi-step
      presentation.py            #   SSE framing (as_sse_full)
      task_context.py            #   contextvar carrying the TaskRequest across the call chain
    services/
      conversation_service.py    # 8,434 LOC LEGACY CORE: handle / handle_stream / _run_tool(_impl)
      command_router.py          # classify() -> 6 categories (demoted to logging/web-gating)
      hermes_service.py          # stateless LLM tool-calling + synthesis helper
      safety_engine.py           # 177-entry risk registry, 5 levels, gate()
      approval_manager.py / policy_engine.py / workflow_engine.py   # Phase 17A/17B safety
      capability_executor.py / capability_resolver.py               # named capability -> node/service
      capability_verification.py # anti-hallucination execution-result tracking
      semantic_memory_service.py / embedding_service.py             # sqlite-vec + nomic-embed-text
      memory_manager.py          # 6-provider aggregator (query/REST only)
      brain63_service.py         # READ-ONLY Obsidian vault
      project_memory.py / knowledge_graph.py                        # structured engineering memory
      decision_service.py        # bridges chat -> MAGI pipeline
      voice_service.py           # STT/TTS provider selection + fallback
      telegram_bridge.py         # Telegram interface (same router)
      execution_ledger.py        # persistent SQLite audit trail
      ...                        # ~60 service modules total
    tools/
      planner.py                 # 5,297 LOC: SYSTEM_RULES, FEW_SHOTS, ~24 _regex_* matchers, plan()
      desktop_tool.py node_tool.py hardware_tool.py system_tool.py ...   # deterministic tool fns
  modes/decision/*               # MAGI engine (orchestrator, world_model, action_generator, debate, voting)
  memory/database.py             # base SQLite schema (messages/sessions/facts/memory_facts)
  voice/*                        # whisper/speaches STT, piper/speaches/voicestudio TTS, silero VAD, OWW
  config.py                      # all configuration constants + model routing
data/cmdctr.db                   # the ONE SQLite database (~30 MB, WAL)
```

---

## 3. Vocabulary: LLM vs Inference Engine vs Harness vs Infrastructure

Because you're new to agent-harness engineering, here are the four distinct layers people conflate, grounded in SILVIA:

| Concept | Plain meaning | In SILVIA | Where |
|---|---|---|---|
| **The LLM (model)** | The trained neural network weights. Stateless; maps tokens→tokens. Does **not** learn between calls. | `qwen2.5:3b`, `phi4-mini-reasoning`, `gemma2:2b`, `nomic-embed-text` | model files, run by Ollama |
| **The inference engine** | The server that loads weights onto CPU/GPU and serves token generation over an API. | **Ollama** (`http://localhost:11434`, `/api/chat` + `/api/embeddings`) | external process |
| **The agent harness** | All the code *around* the model that makes it useful: prompts, tool interfaces, context assembly, control flow, memory, verification, routing, termination. **This is where SILVIA's engineering effort lives.** | `ConversationService`, `planner`, the `orchestration/` layer, tools, memory | `backend/app/**` |
| **Infrastructure** | Hosting, networking, storage, processes, devices. | FastAPI/uvicorn, SQLite, WebSockets, Telegram, SSH, silvia-agent nodes | `backend/app/core`, `data/`, OS |

**Key insight for this project:** SILVIA is *harness-heavy and model-light*. It deliberately keeps small local models fast and offloads correctness to **deterministic harness code** (regex routing, structured tools, Pydantic validation, postcondition verification). The model is used mostly for *natural-language synthesis of results* and only secondarily for decision-making. This is the opposite of a "big model, thin harness" cloud agent.

Three things that are **not** learning (common confusion): retrieving past-conversation embeddings as prompt context (§5.5), storing user facts in SQLite, and the KnowledgeGraph — all are **external memory / retrieval-augmentation**, not weight updates.

---

## 4. Architecture Diagrams

> Dashed edges / `[planned]` / `[dormant]` labels mark components that exist in code but are not on the live path, or are planned/disabled.

### 4.1 High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["User interfaces"]
        FE["frontend/ React SPA (Vite, :8001)"]
        TG["Telegram bridge"]
        CAP["capri-silvia C#/.NET companion"]
        MAGI["magi_ui [experimental]"]
    end

    subgraph Backend["FastAPI backend (uvicorn, :8000)"]
        API["38 API routers; /chat + /chat/stream"]
        ORCH["AssistantPlatformRouter.orchestrate (Gen-3 entry)"]
        CS["ConversationService (legacy core, 8.4k LOC)"]
        PLAN["Regex planner (primary tool router)"]
        REG["Capability registry (34 caps)"]
        DEC["MAGI decision engine (9 LLM calls)"]
        VOICE["VoiceService (STT/TTS)"]
        SAFE["SafetyEngine + Workflow/Approval"]
        MEM["Memory: SQLite + sqlite-vec + providers"]
    end

    subgraph Inference["Ollama (:11434)"]
        OCHAT["/api/chat"]
        OEMB["/api/embeddings"]
    end

    subgraph Storage["Storage & external"]
        DB[("data/cmdctr.db (SQLite, WAL)")]
        VAULT["Brain63 Obsidian vault (read-only)"]
        NODES["silvia-agent nodes / SSH / robots"]
    end

    FE -->|REST + WS| API
    TG --> ORCH
    CAP -->|HTTP| API
    MAGI -.->|/api/decide| DEC
    API --> ORCH
    ORCH --> CS
    ORCH --> DEC
    CS --> PLAN
    CS --> REG
    CS --> SAFE
    CS --> MEM
    CS --> OCHAT
    DEC --> OCHAT
    MEM --> OEMB
    MEM --> DB
    MEM -.read-only.-> VAULT
    CS --> NODES
    API --> VOICE
    VOICE --> OCHAT
```

### 4.2 Layered Architecture

```mermaid
flowchart TB
    L1["1 · Communication — React SPA, Telegram, Capri, Voice WS"]
    L2["2 · Input processing — wake-prefix strip, normalization, mode resolve"]
    L3["3 · Agent harness — interceptor cascade in ConversationService.handle"]
    L4["4 · Orchestration — AuthoritativeRoute, TaskExecutor [multi-launch only], Hermes loop [gated]"]
    L5["5 · Context engineering — system prompt + history + memory + Brain63 + node/presence blocks"]
    L6["6 · Memory & retrieval — SQLite, sqlite-vec, 6 providers, provenance facts"]
    L7["7 · Tool calling — regex selection, capability registry + legacy 133-branch dispatch"]
    L8["8 · Verification & recovery — ExecutionOutcome, postcondition verify, regex/LLM fallback"]
    L9["9 · Model & inference — Ollama /api/chat + /api/embeddings (no abstraction layer)"]
    L10["10 · Persistence — data/cmdctr.db, execution_ledger, in-memory trace store"]
    L11["11 · Infrastructure — uvicorn, 6 asyncio loops, WebSockets, SSH, silvia-agent"]

    L1 --> L2 --> L3 --> L4 --> L5 --> L7 --> L8 --> L9
    L3 --> L6
    L5 --> L6
    L8 --> L10
    L3 --> L11
```

### 4.3 Component Dependency Graph (live path)

```mermaid
flowchart LR
    assistant_api["api/assistant.py"] --> aprouter["assistant_router.orchestrate"]
    aprouter --> interp["task_interpreter.interpret_request"]
    aprouter --> cs["conversation_service.handle"]
    aprouter --> ds["decision_service"]
    interp --> cmd["command_router.classify"]
    interp --> er["entity_resolver"]
    cs --> authr["authoritative_router.build_authoritative_route"]
    cs --> planner["planner.plan (regex-first)"]
    cs --> runtool["_run_tool"]
    runtool --> reg["capability_registry (34)"]
    runtool --> impl["_run_tool_impl (133 branches)"]
    impl --> safe["safety_engine.gate"]
    impl --> tools["tools/*.py"]
    reg --> tools
    cs --> ee["execution_engine [gated]"]
    ee --> hermes["hermes_service"]
    cs --> verify["verification"]
    cs --> mem["memory: enrich + persist"]
    mem --> emb["embedding_service"]
    mem --> sem["semantic_memory_service"]
    mem --> prov["memory_provenance"]
    cs --> ledger["execution_ledger + tracing"]
    ds --> magi["modes/decision/orchestrator.run_pipeline"]
```

### 4.4 Agent Execution Flowchart (`ConversationService.handle`)

```mermaid
flowchart TD
    A["handle(request)"] --> P["set Capri persona"]
    P --> M["memory command?"]
    M -->|yes| RET1["early return"]
    M -->|no| C["command_router.classify (trace + web-gate)"]
    C --> AR["_build_auth_route -> AuthoritativeRoute"]
    AR --> FP["presence / SSH / capability / project / Brain63 / approval / workflow fast-paths"]
    FP -->|match| RET2["early return"]
    FP -->|none| REGX["regex fast-paths (board/memory/planner/mission...)"]
    REGX -->|match| EXE1["_execute_plan"]
    REGX -->|none| GUARD["capability_verification.intercept_unverified_query"]
    GUARD -->|infra bare-cmd| RET3["refuse + redirect"]
    GUARD -->|ok| SOC{"auth_route.is_operational?"}
    SOC -->|no| SOCIAL["route_social -> quick reply or LLM chat"]
    SOC -->|yes| OPS["_handle_local_command"]
    OPS --> AOP["_authoritative_operational (owns desktop_control)"]
    AOP -->|owned, >1 launch| TEXE["task_executor.execute_task_plan"]
    AOP -->|owned, single| EXE2["_execute_plan"]
    AOP -->|not owned| MS{"is_multistep & >8 words?"}
    MS -->|yes| HER["execution_engine.run (Hermes loop)"]
    MS -->|no| PLN["planner.plan (regex-first, LLM web-gated)"]
    PLN --> EXE3["_execute_plan -> _run_tool"]
    HER --> RUN["_run_tool"]
    EXE1 --> RUN
    EXE2 --> RUN
    EXE3 --> RUN
    TEXE --> RUN
    PLN -->|final/no tool| WEBLLM["web-grounded answer or direct LLM (guarded)"]
```

### 4.5 Tool-Calling Sequence (lifecycle of one tool call)

```mermaid
sequenceDiagram
    participant CS as ConversationService
    participant RT as _run_tool (:1221)
    participant REG as CapabilityRegistry
    participant V as validate (Pydantic)
    participant IMPL as _run_tool_impl (:1399)
    participant SG as SafetyEngine.gate
    participant TOOL as tools/*.py fn
    participant VER as verification

    CS->>RT: _run_tool(name, args)
    RT->>REG: resolve(name) (+ aliases)
    alt capability known (registry path)
        RT->>V: input_model.model_validate(args)
        V-->>RT: ok / ValidationError -> "Invalid Tool Arguments"
        RT->>REG: execute(self, name, args)
        REG->>TOOL: import_module + fn(**values)
        TOOL-->>REG: {ok, summary, data, error}
        Note over RT,SG: SAFETY GATE SKIPPED on this path
        RT->>VER: verify_execution + apply_verification_language
        VER-->>RT: VerificationOutcome (launch => UNKNOWN in prod)
    else capability unknown (legacy path)
        RT->>IMPL: _run_tool_impl(name, args)
        IMPL->>SG: gate(name, args, query)
        alt blocked
            SG-->>IMPL: "Action Blocked"
        else requires_approval (level >= HIGH)
            SG-->>IMPL: create WF-NNN workflow -> approval card
        else allowed
            IMPL->>TOOL: if name == ... : fn(args)
            TOOL-->>IMPL: {ok, summary, data, error}
        end
    end
    RT->>CS: AssistantResponse + ExecutionOutcome (attached to task step)
```

### 4.6 Memory Read/Write Flow

```mermaid
flowchart TD
    subgraph Write["Every turn (write)"]
        T["turn (user, assistant)"] --> SV["memory_service.save_turn"]
        SV --> MSGS[("messages table")]
        T -. fire-and-forget .-> EMB["embed_and_store"]
        EMB --> VEC[("semantic_entries + vec0 vectors")]
    end
    subgraph Explicit["On 'remember / my X is Y'"]
        R["_handle_memory_command"] --> PF["provenance.record_fact"]
        PF --> MF[("memory_facts (provenance)")]
        R --> FF[("facts (flat kv)")]
    end
    subgraph Read["Operational prompt build (read)"]
        Q["query"] --> ENR["_enrich_with_memory (semantic top-3, >=0.60)"]
        Q --> HIST["get_ollama_messages (last 4-10 turns)"]
        Q --> B63["Brain63 keyword block [if vault set]"]
        ENR --> PROMPT["system prompt"]
        HIST --> PROMPT
        B63 --> PROMPT
    end
    MF -. recall command only .-> Q
    VEC -. KNN .-> ENR
    BC["build_bounded_context [tested, UNWIRED]"]:::dormant
    MM["MemoryManager 6-provider search [REST/boards only]"]:::dormant
    classDef dormant stroke-dasharray: 5 5;
```

### 4.7 Context Construction Pipeline

```mermaid
flowchart LR
    GOAL{"conversational goal?"}
    GOAL -->|yes| CMIN["minimal prompt + few-shots + history[-6:] + Brain63 + node"]
    GOAL -->|no, operational| COP["build_system_prompt"]
    COP --> E1["+ _enrich_with_memory (semantic top-3)"]
    E1 --> E2["+ Brain63 block"]
    E2 --> E3["+ node context block"]
    E3 --> E4["+ presence block"]
    E4 --> E5["+ full history (get_ollama_messages)"]
    CMIN --> SEND["messages -> Ollama /api/chat (num_ctx=4096, fixed)"]
    E5 --> SEND
```

### 4.8 Model Inference Sequence

```mermaid
sequenceDiagram
    participant CS as caller (CS / planner / hermes / embed)
    participant HX as httpx.AsyncClient (per call)
    participant OLL as Ollama :11434

    Note over CS,OLL: No shared client, no retry, per-call timeout, model = per-module config constant
    CS->>HX: build payload {model, messages, options{temp,num_ctx,num_predict}, keep_alive}
    HX->>OLL: POST /api/chat (stream:False)  [embeddings: POST /api/embeddings]
    OLL-->>HX: {message.content} or {embedding}
    HX-->>CS: text / vector
    Note over CS: chat qwen2.5:3b temp0.7 num_ctx4096 num_predict400 (60 if voice)
    Note over CS: planner qwen2.5:3b format=json (only if regex=final & allow_web)
    Note over CS: hermes hermes3/qwen2.5:7b/qwen2.5:3b temp0.1 (tool-calls)
    Note over CS: embeddings nomic-embed-text keep_alive=30m
```

### 4.9 Verification / Error Recovery Flow

```mermaid
flowchart TD
    TOOL["tool executes"] --> OUT{"_last_tool_ok"}
    OUT -->|None| UNK["ExecutionOutcome = UNKNOWN (no success inferred)"]
    OUT -->|False| FAIL["ExecutionOutcome = FAILED; payload.execution_failed=true"]
    OUT -->|True| OK["ExecutionOutcome = SUCCEEDED"]
    RAISE["tool raises"] --> TRUTH["truthful _failure_response (never silent)"]
    OK --> POLICY{"verification policy"}
    POLICY -->|required (launch)| PROC{"process checker installed?"}
    PROC -->|no (prod default)| UNKV["VERIFIED? -> UNKNOWN + 'could not verify running' + cap confidence 0.6"]
    PROC -->|yes (tests only)| CONF["VERIFIED / FAILED"]
    POLICY -->|not_required / optional| DONE["report as-is"]
    PLANNER["planner LLM fails"] --> REGEX["fall back to regex"]
    LLMGUARD["chat LLM infra answer"] --> GUARD["guard_llm_fallback refuses fabricated host/IP/uptime"]
```

### 4.10 Deployment & Networking

```mermaid
flowchart TB
    subgraph Host["User's Windows 11 machine (local-first)"]
        UV["uvicorn backend.app.main:app :8000 (reload)"]
        LOOPS["6 asyncio loops: agent-poll 30s, node-probe 60s, watch-officer, reminder, escalation, scheduled-task"]
        DB[("data/cmdctr.db WAL")]
        OLL["Ollama :11434"]
        VS["VoiceStudio :3900 / Speaches (optional)"]
        FED["Vite dev :5173 / built SPA :8001"]
    end
    subgraph LAN["LAN / Tailscale"]
        N1["silvia-agent node: GET /telemetry /services /capabilities"]
        N2["passive node: DNS + Tailscale + ping"]
        ROBO["robot/SSH targets"]
    end
    TG["Telegram (python-telegram-bot, long-poll)"]
    UV --- DB
    UV --- OLL
    UV --- VS
    FED -->|REST + WS :8001->proxy| UV
    LOOPS -->|poll| N1
    LOOPS -->|probe| N2
    UV -->|SSH / capability HTTP| ROBO
    TG <--> UV
```

---

## 5. Layer-by-Layer Breakdown

Each sub-section answers: **purpose → how it's implemented → files/classes/functions → inputs/outputs → how it talks to other layers → dependencies → limitations/failure modes**, with a classification.

### 5.1 Input & Communication Layer

**Purpose.** Accept user requests from several surfaces (browser, Telegram, Capri, voice), normalize them, and hand a uniform `AssistantRequest` to the orchestrator.

**App construction & DI.** `backend/app/main.py` is a one-liner: `app = create_app()`. `create_app()` (`backend/app/core/application.py:679-737`) builds `FastAPI(title="SILVIA — AI Operating System", version="4.0.0", lifespan=lifespan)`, adds `AuthMiddleware` **only if** `API_KEY` is set (`:686-687`), `CORSMiddleware` (`:688-694`), `GZipMiddleware` (`:695`), an inline `/health` (`:697-699`), then registers **38 routers** under `/api` (`:701-736`). The `lifespan` context manager (`:604-609`) builds **exactly one** `AssistantPlatformRouter` and stores it on `app.state.router`. **There is no DI container**: every endpoint that declares `Depends(get_router)` (`backend/app/api/deps.py:6-7`) receives that *same singleton* — one `ConversationService`, one `ExecutionEngine`, one of every service, process-wide.

**HTTP chat entry.** `backend/app/api/assistant.py`:
- `POST /api/chat` (`:14-37`) → `platform_router.orchestrate(request)`.
- `POST /api/chat/stream` (`:39-63`) → *also* `orchestrate(request)`, then emits **one** SSE frame via `as_sse_full` (`:49`). (See §5.7 "Streaming" — this is not token streaming.)

**Telegram.** `backend/app/services/telegram_bridge.py` — fully implemented, optional (`TELEGRAM_ENABLED`, default `false` in code but **`true` in the live `.env`**). It long-polls via `python-telegram-bot>=21`, enforces an allow-list (`:253-255`), guards against double-start with a PID lock at `.runtime/telegram.lock` (`:36-37, 87-115`), and routes inbound text through the **same** `AssistantPlatformRouter` with `session_id=f"telegram_{user_id}"` (`:262-275`). So Telegram is a first-class peer of the web UI, not a separate pipeline.

**Capri companion.** `capri-silvia/` (separate repo) is an HTTP client: `AssistantTransport.cs:130 SilviaClient` posts to `http://127.0.0.1:8000`, health-checks `{status:"ok", service:"silvia"}`, and reads a `payload.presentation.expression` cue to animate. It sends its own `SessionId` and a `CapriPersonaSpec`. Its own speech uses ElevenLabs — independent of SILVIA's voice service.

**Frontend.** `frontend/` (React 18 + Vite 5, package `magi-frontend`). `frontend/src/lib/api.js:1-5` builds the base URL from the browser host: `http://${window.location.hostname}:8001/api` (+ WS on `:8001`), which transparently supports localhost and Tailscale/LAN. One hardcoded `sessionId = "default-session"` flows into every call (`useCommandCenterData.js:74`). WebSockets: `/api/ws/events` (telemetry/alerts/reminders push) and `/api/ws/wake` (wake-word audio).

**Voice.** Covered in §5.1b below (it is both input and output). Default `VOICE_MODE=stt_only`.

**Session & conversation management.** A "session" is just a `session_id` string used to scope conversation history in SQLite. Each surface namespaces its own: SPA → `default-session`; Telegram → `telegram_{user_id}`; Capri → its own. There is **no multi-user auth model** by default (localhost bypasses auth entirely, `auth_middleware.py:30-32`).

**Limitations / failure modes.** Single global `default-session` on the SPA means all browser conversations share one history. CORS is `allow_credentials=False`; the only credential that ever rides a URL is the WS `?api_key=` query param. Auth is **open by default** (local-first posture).

**Classification:** Fully implemented. API surface, Telegram, Capri integration, and the SPA are all live.

#### 5.1b Voice sub-system

**Purpose.** Local wake-word → STT → (chat) → TTS, no cloud.

**Engines (`backend/voice/implementations/`, all fully implemented):** STT = faster-whisper (`whisper_stt.py`, CPU int8, beam 5, aggressive short-audio hallucination filter `:276-310`) or **Speaches** (OpenAI-compatible server). TTS = **Piper** (subprocess), **Speaches/Kokoro**, or **VoiceStudio** (local HTTP `:3900`, AGPL, integrated by HTTP only). VAD = **Silero** ONNX (`vad/silero_vad_runner.py`, 32 ms frames, EMA smoothing). Wake word = **OpenWakeWord** "hey_silvia" ONNX (`wakeword/detector.py`).

**Two pipeline modules — mind the gap.** `backend/voice/pipeline.py` (abstract `VoicePipeline`) is the one `VoiceService` actually uses; its docstring is stale ("pyttsx3", "Phase 2"). `backend/app/voice/pipeline_fast.py` holds a 9-state `VoiceStateMachine` and a server-side `SentenceChunker` — but **only `VoiceLatencyLogger` is imported anywhere**; the server-side streaming state machine is **designed-but-dormant**. The live streaming TTS is implemented **on the frontend** (`frontend/src/voice/SentenceStreamTTS.js` — the V3.8 chunked-playback work), gated to `presence_experimental` + autoSpeak.

**Provider selection** (`voice_service.py:142-226`): STT prefers Speaches if reachable else faster-whisper; TTS `voicestudio` → VoiceStudio, else Speaches, else Piper. `_check_speaches` (`:85-131`) actively refuses a Speaches URL that resolves to SILVIA's own backend. `_recheck_tts` (`:313-335`) is the V3.5.1 "stale TTS-readiness latch" fix. `synthesize` speaks the **whole** reply (`VOICE_MAX_SENTENCES=0`, the V3.5.2 change).

**Modes (`config.py:77-110`):** `VOICE_MODE` default `stt_only` (capture one utterance → transcribe → send as text; speech only on manual replay). The conversational pipeline (auto-TTS, follow-up, barge-in) is gated behind `presence_experimental`, documented **UNSTABLE — disabled by default**. The live `.env` = faster-whisper STT + VoiceStudio TTS, `stt_only`.

**Speech sanitization** (`speech_sanitizer.py`): strips JSON/code/markdown/URLs before TTS so SILVIA never reads code blocks aloud.

**Limitations.** The elaborate server-side streaming state machine is dormant; frontend `SentenceStreamTTS` only runs in the experimental mode; and because the backend emits one `full` SSE frame (§5.7), even that client sentence-chunks the whole reply rather than true token streaming.

**Classification:** Core voice (engines, `stt_only`, wake/VAD, sanitizer) Fully implemented; conversational presence mode Experimental/disabled; `pipeline_fast` state machine Partial/dormant.

---

### 5.2 Orchestration & Planning

This is the heart of the harness and the place where Gen-2 and Gen-3 meet.

#### 5.2.1 The live entry: `orchestrate()`

`AssistantPlatformRouter.orchestrate` (`assistant_router.py:52-73`) does three things then delegates:
1. `interpret_request(request)` → a typed `TaskRequest` (`:54`).
2. `set_current_task(task)` binds it to a `ContextVar` so the whole legacy call chain can see the typed task (`:55`, `task_context.py`).
3. `_resolve_mode` picks `conversation` vs `decision` (`:79-109`), then calls either `conversation_service.handle(request)` (`:71`) or `decision_service.handle(...)` (`:65-69`).

**Important:** `orchestrate` does **not** itself call the authoritative router, task executor, or capability registry. That wiring lives *inside* `ConversationService`. The Gen-3 layer is therefore best understood as a typed-task + routing *skin* threaded through the legacy controller, not a replacement for it.

#### 5.2.2 Request interpretation (`task_interpreter.py`)

`interpret_request` (`:79-140`) is explicitly a **compatibility shim** (docstring `:2-5`: "Phase 5 will make this stage authoritative"). It strips the wake prefix, calls the legacy `command_router.classify`, maps category→`IntentName` (`_CATEGORY_INTENTS`), applies regex overrides for explicit web/launch syntax (confidence floored to 0.9), resolves entities, and emits a `TaskRequest` carrying a `TaskPlan(goal, intent, entities, steps, ambiguity)`. The typed plan is **recorded in traces**; the actual work is still done by `ConversationService`.

#### 5.2.3 Authoritative routing (`authoritative_router.py`)

`build_authoritative_route` (`:41-85`) produces exactly **one** `AuthoritativeRoute` per request with: `intent, confidence, entities, eligible_capabilities, selected_capability, selected_plan, ambiguity, clarification_required, clarification_prompt, reason, legacy_fallback_required, legacy_family, force_web`.

- **Owned intents:** `_OWNED_INTENTS = {DESKTOP_CONTROL}` (`:38`). **Operational intents:** `{DESKTOP_CONTROL, WEB_RESEARCH}` (`:35`).
- `DESKTOP_CONTROL`: if a genuinely ambiguous entity (≥2 concrete candidates) → a **typed clarification** ("Which one?") rather than a guess; else build a `launch_application` plan (`reason="authoritative_desktop_control"`).
- `WEB_RESEARCH`: **not owned** — `legacy_fallback_required=True, force_web=True, selected_capability="search_web"`. Web is "forced" but executed by the legacy search adapter.
- Everything else: `legacy_fallback_required=True`.

Eligibility (`eligible_capabilities_for`) enumerates the registry; a capability is eligible only if it tags the intent in `eligible_intents`. **This is the "refuse to guess" / safety core** that gives the 0% false-success property, combined with verification.

**How it's consulted in the legacy core:** `ConversationService.handle` calls `_build_auth_route` (`conversation_service.py:487`), then uses the route to (a) **skip the social/chat engine for operational intents** (`:850`, so a command can't be stolen by small-talk), and (b) run `_authoritative_operational` (`:1042`) which owns `desktop_control` execution and the clarification path.

#### 5.2.4 Entity resolution (`entity_resolver.py`)

`EntityResolver` (singleton, 60 s TTL cache) resolves four entity types against the **legacy registries** (apps via `DesktopService`, projects via `PROJECT_REGISTRY`, nodes via `NodeService`, services via `ServiceRegistry`). It resolves deictic references ("it"/"that") from `session_context["last_entity"]`, and surfaces **ambiguity** (via a top-2 confidence gap ≥0.15 rule) rather than guessing. Note a couple of **hardcoded canonical aliases** (Fusion 360, Windows Terminal, `ddm-mcts`) short-circuit before the registry scan.

#### 5.2.5 Decision mode (MAGI engine)

`backend/modes/decision/orchestrator.py:38-76 run_pipeline(user_input)` is the real entry (the `DecisionEngine` class in `engine.py` is **orphaned/dead** — no importers). The pipeline is **9 local Ollama calls**:

1. **World model** (1 call, `phi4-mini-reasoning`, temp 0.2) → `SituationModel{problem, goal, constraints, risks, unknowns}`.
2. **Action generation** (1 call, `qwen2.5:3b`) → 3–5 candidate actions (`MIN/MAX_ACTIONS`).
3. **First debate round** (3 calls) — SARASWATI (`phi4`, 0.2), LAKSHMI (`gemma2:2b`, 0.4), DURGA (`qwen2.5:3b`, 0.8) each pick an action or `ABSTAIN`.
4. **Revision round** (3 calls) — each brain sees peers' positions and may flip.
5. **Voting** (pure Python) — **strict >50% majority** or `UNDECIDED`.
6. **Chair summary** (1 call, VIVEKA `phi3:mini`) — but `final_decision` is **overwritten by the Python vote** (the tally, not the LLM, is authoritative).

Transport: `models.py:28-60 ask_ollama_structured()` uses Ollama **structured-output / JSON-schema mode** (`format=model.model_json_schema()`). Prompts are **file-based** (`backend/modes/decision/prompts/*.txt`; chair at repo-root `prompts/chair.txt` — a path gotcha, with duplicate copies on disk). Wired both via `POST /api/decision` and **auto-routed from plain chat** when the query contains deliberation keywords (`should/decide/compare/best/tradeoff/pros/cons/evaluate`, `assistant_router.py:97`). 180 s timeout with honest degradation messaging.

**Classification:** decision engine Fully implemented & active; `engine.py` class Deprecated/orphaned. "phi4-mini-reasoning" powers only 2 of 6 model slots.

#### 5.2.6 Multi-step execution (`task_executor.py`) & the Hermes loop

**Deterministic `TaskExecutor`** (`task_executor.py`): `validate_plan` enforces non-empty, **unique IDs, existing deps, cycle detection, known capability, valid args, known verification policy**; `execute` is a **ready-set, dependency-aware scheduler** that blocks dependents of failed/blocked steps, propagates skips, and retries per policy. Execution is **sequential** (a `for`-loop of `await`s, not `asyncio.gather`). It aggregates into a `TaskExecutionResult` with truthful per-step prose. **Runtime reach:** only from `_authoritative_operational` and **only when there is >1 launch step** (multi-app desktop launch). Single-launch and all non-desktop intents never touch it in production. → **Fully built but dormant for all but multi-launch desktop_control.**

**Hermes agentic loop** (`execution_engine.py` + `hermes_service.py`): the real autonomous loop. `ExecutionEngine.run` runs ≤5 iterations of Ollama **function-calling** (`hermes_service.call_with_tools`), executing selected tools back through `conversation_service._run_tool`, then synthesizes a final answer (`finish_with_results`) — with a truthful "couldn't confirm" fallback rather than a fabricated success. `hermes_service` itself is a **stateless helper** (tool-call + synthesis), not a state machine. **Reached only** when `self.execution_engine is not None`, `is_multistep(query)` is true (a multi-step signal word **and** >8 words), and an execution model (`hermes3`/`qwen2.5:7b`/`qwen2.5:3b`) is available; otherwise it returns `None` → legacy path. → **Experimental / narrowly gated fallback.**

**Classification:** AuthoritativeRoute, EntityResolver, task models, tracing = Fully implemented & wired. TaskExecutor = Partial (dormant except multi-launch). Hermes = Experimental/gated.

---

### 5.3 Tool Calling

**Purpose.** Turn an intent into a concrete, structured action with validated arguments, then execute it and return a structured result.

**Two parallel tool systems.**
- **Legacy tools** — plain functions in `backend/app/tools/*.py` (desktop/node/hardware/system/personal/mission/productivity/service/stock/time/weather/geo/memory), each returning a dict `{ok, tool, node, summary, data, error}`. No registry object; invoked by a giant `if name == "...":` chain in `_run_tool_impl`.
- **Capability registry** — `capability_registry.py` registers **34** `Capability` dataclasses at import from five spec modules. Each carries `name, input_model (Pydantic), executor, risk, aliases, eligible_intents, verifier_policy, renderer, success_contract`, and a `tool_schema()` emitting JSON schema. Executors are **real legacy-tool adapters, not stubs** (verified: every one targets a real module).

**How tools are *selected* — deterministic regex, not LLM tool-calling (in practice).** This is the most mis-documented part of the system. `planner.py` *looks* LLM-driven (it has `SYSTEM_RULES`, few-shot examples, and a docstring claiming "Ollama is the primary strategy. Regex is the fallback"). **The code is the opposite** (`planner.py:5256-5297`): `plan()` runs `_regex_fallback(query)` first; if regex matched a tool it returns immediately; the Ollama planner (`qwen2.5:3b`, `format=json`) is consulted **only when regex found nothing AND `allow_web` is true** (i.e. factual/web disambiguation), and even then falls back to regex on any error. `_regex_fallback` delegates to ~20 domain sub-routers (`_regex_desktop`, `_regex_board`, `_regex_capability`, …). `ConversationService` additionally runs many `_regex_*` matchers *before* `plan()` as fast-paths. **So tool selection is essentially a large hand-written regex router; the LLM is a narrow fallback.**

**Argument validation.** Registry path = strict Pydantic (`model_validate`, `extra="forbid"`, `Field` constraints; `ValidationError` → "Invalid Tool Arguments"). Legacy path = ad-hoc `args.get(...)` per branch.

**Dispatch (`_run_tool` → registry or `_run_tool_impl`).** `_run_tool` (`conversation_service.py:1221`) resolves the name against the registry; if known, it validates + executes via the registry and runs postcondition verification; **if unknown, it falls back to `_run_tool_impl`** (`:1276`). `_run_tool_impl` (`:1399`, ~1,930 lines) is the legacy giant with a **grep-confirmed 133 dispatch branches** spanning time/weather/stock/web, nodes/fleet/SSH, reminders/tasks, calendar/email/Google, Brain63/memory, workflow/approvals, observability, project-intelligence, boards/KG, node-services/launch, scheduled tasks, mission-control, projects/workspace-twin, session-continuity, and engineering-planner families. Every tool result becomes an `ExecutionOutcome` attached to the current typed task step (`None`→`unknown`, `False`→`failed`, else `succeeded`).

**End-to-end example (`open_app`):** regex `_regex_desktop` → `{"action":"call_tool","name":"open_app",...}` → `_execute_plan_impl` → `_run_tool("open_app")` → registry resolves it as an **alias** of `launch_registered_application` → `NameArgs` validation → `desktop_tool.open_app` (snapshots PIDs, spawns) → `_last_tool_ok` set → postcondition verification → response. The success contract is honest: `legacy_ok_means_spawn_attempt_succeeded; running_state_not_verified`.

**Named-capability execution for infra (`capability_executor.py`).** Resolves a capability (e.g. `media.play`) to the best node/service and dispatches over transports: `http` (POST `{endpoint}/capability`), `ssh` (whitelisted `systemctl` map only, `shlex.quote`d), `local` (subprocess). **`mqtt` is an explicit stub** ("Phase 10B"). If `ENABLE_CAPABILITY_EXECUTION=false`, it returns a `[SIMULATION]` result without dispatching. **No retries anywhere** — single attempt, timeouts → structured failure.

**Classification:** Both tool systems Fully implemented and coexisting (migration seam). Regex selection = Active-required; LLM planner = Active-compatibility (rarely reached). `mqtt` transport = Planned/stub.

---

### 5.4 Context Engineering

**Purpose.** Decide exactly what text the model sees on each inference call — the lever with the biggest quality/latency impact.

**What is sent on a normal operational chat turn** (`_generate_response`, `conversation_service.py:7871-7916`):
- A **system prompt** (`build_system_prompt`) — SILVIA's identity/persona + behavioral rules.
- **`_enrich_with_memory(query)`** — semantic search (`top_k=3`, `min_similarity=0.60`) injected as *"Relevant past conversations (for context only — do not cite directly)."*
- A **Brain63 block** (keyword-retrieved Obsidian chunks, only if `BRAIN63_VAULT_PATH` is set).
- A **node context block** and a **presence block**.
- **History** via `MemoryService.get_ollama_messages(limit=10)` (last ~10 turns, current turn excluded).

**Conversational (small-talk) turns** take a *different* branch: a minimal prompt + character few-shots + `history[-6:]` + Brain63 + node — **no semantic-memory enrichment**. So casual turns are cheaper but get no long-term recall.

**Context window management.** `num_ctx` is **fixed at 4096** on every chat call — there is **no dynamic context sizing** and **no summarization/compaction** of long conversations; history is simply sliced to the last 4–10 turns. The Gen-3 `build_bounded_context` + `ContextBudget` (per-category caps, "never a blind concat", `memory_provenance.py:180-205`) exists and is tested **but has no production callers** — so the live prompt build uses ad-hoc slicing, not the budgeted assembler.

**Tool descriptions in context.** The capability registry's JSON schemas are injected into the planner's system prompt **only in the `allow_web` LLM branch** (`planner.py:5270-5276`) — i.e. the model sees tool schemas only in the rare fallback, consistent with deterministic selection being the norm.

**Token consumption & timing.** `num_predict=400` for chat (60 for voice). The streaming path records `ttft`/`gen_ms`/`tok_s` into `_LLM_TIMING`. Keep-alive is `-1m` for chat (unload quickly) vs `30m` for embeddings (stay resident), a deliberate VRAM-thrash avoidance.

**Classification:** Fully implemented for the live slice-based approach; summarization/compaction and bounded-context budgeting = Planned/unwired.

---

### 5.5 Memory & Knowledge

**Purpose.** Persist conversation, user facts, structured engineering knowledge, and provide retrieval for grounding.

**One physical database.** Everything lives in **`data/cmdctr.db`** (~30 MB, WAL). No other `*.db` exists (the README's "nodes.db · hardware.db · missions.db" diagram is **stale**). Each module independently recomputes the path and opens its own `check_same_thread=False` connection — **no shared pool**.

**Base schema (`backend/memory/database.py`):** `messages` (role/content/ts), `sessions`, `facts` (flat key/value prefs), and **`memory_facts`** (Phase-9 provenance table: `subject/relation/object/source/confidence/ttl`, with a comment that assistant-authored content must never mix into high-trust facts). Other subsystems add their own tables in the same file: `project_memories`, `kg_entities`/`kg_relationships`, `semantic_entries` + a `vec0` virtual table.

**The 6-provider abstraction (Phase 18A).** `backend/app/memory/provider.py` defines a `MemoryProvider` ABC (search/get/timeline/health, with opt-in store/update/delete). Six adapters: `brain63`, `project_memory` (only one with real CRUD), `knowledge_graph`, `workflow_history`, `session_memory`, `sqlite`. `MemoryManager` fans out search across them. **Critical nuance:** `MemoryManager` (and its `build_context`) is **only used by the REST API and the `/memory`-style chat boards — it is NOT on the chat prompt-building hot path.** The hot path uses `ConversationService`'s own `_enrich_with_memory` + history slice.

**Semantic memory.** `embedding_service.py` calls Ollama `/api/embeddings` with `nomic-embed-text` (768-dim, `keep_alive=30m`). `semantic_memory_service.py` uses **sqlite-vec** (`vec0`), stores unit-normalized vectors (so L2 ≈ cosine), and searches KNN with a cosine floor (default 0.55; 0.60 in enrichment). **Forward indexing works** (per-turn `embed_and_store`, fire-and-forget). **`index_existing` is broken** — it queries columns (`user_message`, `assistant_response`, `created_at`) that don't exist in the real `messages` schema, so the startup backfill (`application.py:624`) silently indexes **0** turns every boot.

**Brain63 (Obsidian vault).** `brain63_service.py` — **strictly read-only** (verified: no write/create/delete anywhere; docstring enforces it). Deterministic keyword retrieval over markdown chunks (split by `##`/`###`), 5-min cached index, source-attributed answers ("According to Brain63 (…)"). **Inert by default** — `BRAIN63_VAULT_PATH` defaults to `""`.

**Structured knowledge.** `project_memory.py` records 11 memory types (decision/lesson/milestone/failure/…) and auto-links them into the `knowledge_graph.py` (9 entity types, 12 relationship types; rebuildable from the hardware/nodes/tasks tables).

**Provenance & hygiene (`memory_provenance.py`).** `FACTUAL_SOURCES` deliberately **excludes `assistant_response`** (the model's own words can be searched but never ground facts). `record_fact` is truthful (`saved=True` only after the DB write). `recall` **distinguishes provider failure (`provider_failed`) from empty (`no_result`)**, isolates facts by session, and honors TTL. The remember/recall command path is **wired** (`_handle_memory_command`, dual-writing to `memory_facts` + `facts`). But `build_bounded_context`, `record_assistant_reply`, and `record_tool_observation` have **no production callers** (tested only) — so assistant/tool provenance isn't actually captured live.

**Does SILVIA learn? (the key conceptual answer.)** **No weight updates anywhere** — there is no fine-tuning, LoRA, or gradient code. All "learning" is **external memory / retrieval-augmentation**: (a) conversation embeddings retrieved as context, (b) durable user facts (written only on explicit "remember"), (c) accumulated `project_memories`/KG. User-preference learning is explicit-only (one live consumer: `user_timezone` applied at startup). There is **no procedural/skill memory** in the learning sense — `workflow_history` is an audit trail of past `WF-NNN` runs, not reusable learned skills.

**KOSINE.** The Phase-19 memory note describes KOSINE as the structured-memory backend. **It is not present in `main`** — only orphaned `.pyc` in `backend/app/integrations/kosine/`, no source, no config flags, no wiring. (It lives on the `feature/kosine-memory-provider` branch.) Treat KOSINE as **absent** in this tree. (The `mcp__kos__*` tools in some sessions are an unrelated external MCP server.)

**Classification:** base store, providers, Brain63, embeddings, forward semantic indexing, provenance remember/recall = Fully implemented. `index_existing` backfill = **Broken/dead**. bounded-context + auto-provenance = Partial/unwired. KOSINE = Removed in `main`.

---

### 5.6 Verification, Repair & Error Recovery

**Purpose.** Never report a failed/unverified action as success; recover gracefully when a tool or the model fails.

**Verification is a combination of deterministic and advisory-language mechanisms:**
- **Truthful outcomes (deterministic).** `_run_tool` classifies each result from `_last_tool_ok`: `None`→`UNKNOWN` (no success inferred), `False`→`FAILED` (+ `payload.execution_failed=true`), `True`→`SUCCEEDED`. A tool that *raises* becomes a truthful `_failure_response`, never silently swallowed into chat. This is the backbone of the **0% false-success** property.
- **Postcondition verification (`verification.py`).** Each registry capability has a policy (`required`/`optional`/`not_required`/`not_supported`). For `required` launches it runs an active check — **but `_PROCESS_CHECKER` is `None` in production** (only tests install one), so `_verify_launch` **always returns `UNKNOWN`** ("Spawn accepted; running process not confirmed"). `apply_verification_language` then appends "I couldn't verify that it's actually running, though." and caps confidence at 0.6. So launches are *honestly uncertain*, never falsely confirmed — but also never positively confirmed live.
- **Anti-hallucination guard (`capability_verification.py`).** A separate layer that **intercepts bare infrastructure commands/state queries** (`hostname`, `uptime`, `df`, `docker ps`, …) and **refuses to answer from inference**, redirecting the user to actually run them; and `guard_llm_fallback` stops the chat LLM from fabricating hostnames/IPs/OS/uptime. It tracks every infra claim against a real `CapabilityExecutionResult` (note: *same class name* as the registry's result dataclass — a naming collision).

**Repair / fallback (deterministic chains):** planner LLM failure → regex fallback; `_execute_plan` returns `None` → web/LLM guard; Hermes returns `None` (no model) → legacy path. **Loop prevention:** Hermes caps at 5 iterations; the task executor has a bounded `max_iterations` guard and blocks unreachable steps. **Retries:** per-step retry only in the `TaskExecutor` (policy-gated); **tool execution itself has no automatic retries**.

**Is verification LLM-based or deterministic?** Predominantly **deterministic** (outcome classification, process/`ok` checks, regex guards). The only LLM involvement is *synthesizing truthful language* around an already-deterministic outcome.

**Failure modes to flag:** the safety gate is **fail-open** (an exception in the gate → proceed, `conversation_service.py:1432`); launch verification can never reach `VERIFIED` in prod; and the `handle` vs `handle_stream` cascades have **diverged** (e.g. the projects branch), so recovery behavior isn't identical across transports.

**Classification:** Fully implemented and genuinely load-bearing (the project's benchmark confirms 0% false-success, 100% verification correctness in the deterministic harness). Active launch confirmation = effectively disabled in prod.

---

### 5.7 Model & Inference

**Providers & locality.** 100% **local inference via Ollama** (`http://localhost:11434`). The only cloud model referenced anywhere is `claude-haiku-4-5` behind the **disabled** vision flag. Models (per `config.py:188-216`):

| Role | Model | Temp | Endpoint |
|---|---|---|---|
| Conversation / chat | `qwen2.5:3b` | 0.7 | `/api/chat` |
| Tool planner (fallback) | `qwen2.5:3b` (`format=json`) | 0.1 | `/api/chat` |
| Hermes execution | `hermes3` → `qwen2.5:7b` → `qwen2.5:3b` (first available) | 0.1 | `/api/chat` |
| World model (decision) | `phi4-mini-reasoning:latest` | 0.2 | `/api/chat` |
| SARASWATI / LAKSHMI / DURGA | `phi4` / `gemma2:2b` / `qwen2.5:3b` | 0.2 / 0.4 / 0.8 | `/api/chat` |
| Chair (VIVEKA) | `phi3:mini` | 0.3 | `/api/chat` |
| Embeddings | `nomic-embed-text` (768-d) | — | `/api/embeddings` |

> **Doc drift:** `docs/ARCHITECTURE.md` still lists `gemma3:4b` as the conversation model; it was switched to `qwen2.5:3b` for latency (config comment `:189-192`, matching the project's latency work).

**No abstraction layer.** There is **no shared LLM client**. Every call site constructs its own `httpx.AsyncClient`, POSTs JSON to `OLLAMA_CHAT_URL`, and reads `message.content`. No retry, no pooling, no circuit breaker, per-call literal timeouts (chat 30 s, grounded/planner/hermes 20 s/10 s/30 s). Model choice is a **per-module config constant**, not a router. (`config.TIMEOUT_SECONDS` and `VIVEKA_MODEL`/`VIVEKA_TEMPERATURE` are **defined but unused** by the live call sites.)

**Streaming — the key caveat.** `ConversationService.handle_stream` (`:8068`) *is* a real token-streaming generator (the only `stream:True` call, `:8012`). **But the HTTP `/chat/stream` endpoint does not use it** — it calls `orchestrate` → the non-streaming `handle` → emits one `as_sse_full` `full` frame (`api/assistant.py:44-51`). A repo-wide search finds **no caller of `handle_stream`**. So **token streaming is effectively disabled for end users today**; the real generator is orphaned, and the SSE contract documented in its docstring (`token`/`full`/`done`) doesn't match what the endpoint emits (`full` only). (The V3.8 "speech latency" work is a *frontend* playback optimization, a different layer.)

**Tool calling at the model level.** Only the Hermes path uses Ollama's native function-calling (`tools` key, `message.tool_calls`). The decision engine uses Ollama **structured outputs** (`format=<json schema>`). The main chat path uses neither — tools are chosen deterministically before the model is called.

**Coupling & portability (descriptive — no migration performed).** SILVIA is **tightly coupled to Ollama's HTTP shapes**: `/api/chat` message+`tool_calls` format, `/api/embeddings`, `keep_alive`, structured-output `format`, and the model-probe at `/api/tags`. Swapping to **llama.cpp / vLLM / SGLang** is **moderate, not trivial**: there's no seam, so you'd touch ~5 call sites in `conversation_service.py`, all of `hermes_service.py`, `embedding_service.py`, `planner.py`, plus the `/api/tags` probe and the NDJSON streaming parser. vLLM's OpenAI-compatible API would still require rewriting tool-call parsing and the embeddings call shape. The clean first step would be a thin client-adapter module that centralizes `OLLAMA_CHAT_URL` usage; today that abstraction does not exist.

**Classification:** Fully implemented and live, but un-abstracted and Ollama-coupled; HTTP token-streaming = orphaned/disabled; vision inference = Planned/paused.

---

### 5.8 Infrastructure & Deployment

**Actual deployment** (vs configs that merely *could* deploy): a **single-process, local-first** app. `python main.py` runs `uvicorn backend.app.main:app` on `:8000` with `reload=True` (a dev configuration, not production). The React SPA runs on Vite `:5173` (dev) or built and served on `:8001` (what the live frontend talks to — note the **8000/8001 port drift** between the README/`magi_ui` and reality).

**Background work (6 asyncio loops, `core/application.py`):** agent-poll (30 s, pulls node telemetry/services/capabilities), node-probe (60 s, DNS/Tailscale/ping for passive nodes), watch-officer (threshold alerting → WebSocket push), reminder (due reminders), reminder-escalation (24 h/72 h tiers), scheduled-task (runs due Hermes tasks). Several gate on `SILVIA_SAFE_MODE`. Startup also pre-warms the wake-word model, re-indexes the last 200 turns (the broken backfill, §5.5), and pre-warms the chat + embed models, then prints a long health banner (DB/Ollama/Gmail/Telegram/SSH/nodes/voice).

**IPC / distributed components.** WebSockets for events (`/api/ws/events`) and wake audio (`/api/ws/wake`). SSH to nodes/robots. HTTP to silvia-agent nodes and to VoiceStudio/Speaches. Telegram long-polling. The "fleet" is a set of registered nodes, some active (agent with `/telemetry`), some passive (probed).

**Storage.** One SQLite file (`data/cmdctr.db`, WAL) holds everything: conversation, facts, memory, semantic vectors, nodes/services/capabilities, hardware inventory/projects/orders/imports, tasks/reminders/calendar, projects, scheduled tasks, app registry, launch preferences, approvals, workflows, safety policy, and the execution ledger. Migrations are additive (`ALTER TABLE ADD COLUMN`).

**Logging & monitoring.** `execution_ledger.py` persists a durable audit trail (`execution_log`, `planner_log`, `failure_log`). `tracing.py` keeps an **in-memory ring buffer (200 traces)** with a `trace_id` injected into every response; `api/observability.py` exposes `/observability/traces`, `/failures`, `/planner`, `/health`, etc.

**Environment / config.** All in `backend/config.py` + `backend/.env`. Notable env/flags: `OLLAMA_BASE_URL` (hardcoded default), `API_KEY` (empty → auth off), `BRAIN63_VAULT_PATH` (empty → Brain63 off), `VOICE_MODE=stt_only`, `ENABLE_CAPABILITY_EXECUTION=true`, `ENABLE_VISION_INVENTORY=false`, `SILVIA_SAFE_MODE=false`, `TELEGRAM_ENABLED`, `SSH_REQUIRES_APPROVAL=false`.

**Classification:** Fully implemented single-host deployment. Multi-node is real but limited (telemetry + whitelisted systemctl + simulation-gated capability dispatch). No containerization/orchestration; `reload=True` indicates a dev-first runtime.

---

## 6. End-to-End Execution Walkthroughs

> These trace the **actual** code paths from the evidence above. Where a step is illustrative (not a captured runtime trace), it's labeled.

### 6.1 Simple conversational question — "how are you?"

1. `POST /api/chat` → `orchestrate` → `interpret_request` (intent `conversation`) → `conversation_service.handle`.
2. `_build_auth_route` → `is_operational=False` → **social engine not skipped**.
3. `route_social` returns a `_social_goal`; `_generate_response` uses the **conversational** branch (minimal prompt + few-shots + `history[-6:]`, *no* semantic enrichment) → Ollama `/api/chat` (`qwen2.5:3b`, temp 0.7).
4. Response returned; `_persist` writes 2 `messages` rows + fires async `embed_and_store`.

```mermaid
sequenceDiagram
    participant U as User
    participant API as /api/chat
    participant CS as ConversationService.handle
    participant AR as AuthoritativeRoute
    participant SOC as route_social
    participant OLL as Ollama
    U->>API: "how are you?"
    API->>CS: orchestrate->handle
    CS->>AR: _build_auth_route (is_operational=false)
    CS->>SOC: route_social
    SOC->>OLL: /api/chat (conversational prompt)
    OLL-->>CS: reply text
    CS-->>U: AssistantResponse (+ trace_id); async embed
```

### 6.2 One tool call — "open Fusion"

1. `handle` → classify `application_control`; `_build_auth_route` → intent `DESKTOP_CONTROL`, **owned**, single launch step.
2. Social engine **skipped** (`is_operational=True`, trace `social.skipped`).
3. `_authoritative_operational` → single launch → `_execute_plan` → `_run_tool("open_app", {name:"Fusion"})`.
4. Registry resolves alias → `launch_registered_application` → Pydantic validate → `desktop_tool.open_app` spawns.
5. Postcondition verification → `UNKNOWN` (no process checker) → reply appends "couldn't verify it's actually running."

*(Sequence diagram: the general tool-call lifecycle in §4.5 applies directly.)*

### 6.3 Multi-step planning — "open Fusion and terminal, then list my tasks"

1. `DESKTOP_CONTROL` with **>1 launch step** → `_authoritative_operational` routes to **`task_executor.execute_task_plan`** (the only production trigger for the deterministic executor).
2. `validate_plan` (unique IDs, deps, no cycles, known caps/args) → ready-set scheduler runs the two launches sequentially, each → `_run_tool` → registry → verification.
3. "list my tasks" would be a separate productivity tool; if combined via "then" it becomes a dependent step. Aggregated `TaskExecutionResult` renders truthful per-step status.

> Illustrative caveat: whether "then list my tasks" is folded into the *same* typed plan or handled as a follow-up depends on `_desktop_parts` splitting and the interpreter's step construction; the multi-launch desktop case is the verified trigger.

```mermaid
sequenceDiagram
    participant CS as handle
    participant AOP as _authoritative_operational
    participant TE as TaskExecutor
    participant RT as _run_tool
    CS->>AOP: route owned, launch_steps=2
    AOP->>TE: execute_task_plan(plan)
    TE->>TE: validate_plan (ids/deps/cycles/args)
    loop ready steps (sequential)
        TE->>RT: _run_tool(launch_application, step.args)
        RT-->>TE: ExecutionOutcome + VerificationOutcome
    end
    TE-->>CS: TaskExecutionResult (truthful per-step)
```

### 6.4 A task requiring memory — "what did I decide about the drone frame?"

1. Operational intent → `_generate_response` operational branch.
2. `_enrich_with_memory` runs semantic KNN (`top_k=3`, ≥0.60) over `semantic_entries`; Brain63 block added **if** the vault path is set (keyword chunks like `Decisions.md`).
3. If the user previously ran "remember…", `recall` can surface a `memory_facts` row (session-isolated). Assistant replies are **never** used as factual sources.
4. Model synthesizes grounded answer; if nothing is retrieved, grounding guards push toward "I don't have that recorded" rather than invention.

```mermaid
sequenceDiagram
    participant CS as _generate_response
    participant SEM as semantic_memory (sqlite-vec)
    participant B63 as Brain63 (if set)
    participant OLL as Ollama
    CS->>SEM: search(query, top_k=3, >=0.60)
    SEM-->>CS: past-conversation snippets (context only)
    CS->>B63: keyword chunk search
    B63-->>CS: "According to Brain63 (...)" block
    CS->>OLL: system prompt + memory + history
    OLL-->>CS: grounded answer
```

### 6.5 A tool that fails — "SSH run `df -h` on the Pi"

Two honest outcomes depending on path:
- The **anti-hallucination guard** may intercept a bare infra command and **refuse to answer from inference**, redirecting the user ("To run on this machine: run `df -h`") — because SILVIA opens SSH terminals but cannot always read command output back (`has_command_channel=False`).
- If dispatched (legacy path, high-risk tool), the **safety gate** runs first: `run_command` is HIGH / can escalate to CRITICAL (`rm -rf`/`dd`/`shutdown` patterns) → it creates a **`WF-NNN` workflow / approval card** instead of executing. If the tool runs and fails, the result is `ok=False` → `ExecutionOutcome=FAILED` → truthful failure response (never a fabricated success).

```mermaid
sequenceDiagram
    participant CS as handle
    participant G as capability_verification guard
    participant SG as SafetyEngine.gate
    participant WF as WorkflowEngine
    CS->>G: intercept_unverified_query("df -h on Pi")
    alt bare infra command
        G-->>CS: refuse + redirect (no inference)
    else dispatched (legacy)
        CS->>SG: gate(run_command, ...)
        SG->>WF: level>=HIGH -> create WF-NNN
        WF-->>CS: approval card (not executed)
    end
```

### 6.6 A voice request — "Hey SILVIA, what's on my calendar?"

1. OpenWakeWord detects "hey_silvia" on the `/api/ws/wake` stream (≥0.65) → frontend arms recording.
2. Browser records one utterance (RMS-VAD), uploads to `POST /api/voice/transcribe` → faster-whisper (or Speaches) → text.
3. Text is sent as a normal chat request (`stt_only` mode) → `handle` → productivity tool (`get_calendar_today`).
4. Reply returns; in `stt_only` the user hears it only via the manual **replay** button → `POST /api/voice/synthesize` (VoiceStudio/Piper), which plays the whole buffer. (Auto-TTS/streaming only in `presence_experimental`.)

```mermaid
sequenceDiagram
    participant MIC as Mic
    participant WS as /api/ws/wake (OpenWakeWord)
    participant STT as /api/voice/transcribe
    participant CS as handle
    participant TTS as /api/voice/synthesize
    MIC->>WS: int16 PCM stream
    WS-->>MIC: wake accepted -> record one utterance
    MIC->>STT: audio bytes
    STT-->>CS: transcribed text (as chat)
    CS-->>MIC: reply text (stt_only: shown, not auto-spoken)
    MIC->>TTS: manual replay -> whole-buffer audio
```

---

## 7. SILVIA as an Agent Harness

**What constitutes SILVIA's harness.**

| Harness element | SILVIA's implementation | Style |
|---|---|---|
| Prompts | `build_system_prompt` + conversational few-shots + file-based decision prompts | Static + file-editable |
| Tool interfaces | 34-cap Pydantic registry (schemas) + legacy dict-returning functions | Hybrid |
| Context construction | System prompt + semantic top-3 + Brain63 + node/presence + last ~10 turns | Slice-based, fixed `num_ctx` |
| Control flow | Ordered interceptor cascade in `handle`; AuthoritativeRoute; gated Hermes loop | **Mostly fixed workflow** |
| Memory | SQLite + sqlite-vec + 6 providers + provenance facts | External memory (RAG) |
| Planning | Regex-first router; LLM planner (web-gated); deterministic `TaskExecutor` (multi-launch) | Deterministic-first |
| Verification | Truthful outcomes + postcondition policies + anti-hallucination guards | Deterministic |
| Error recovery | Regex/LLM/legacy fallbacks; workflow approvals; truthful failures | Deterministic |
| Routing | `command_router` (demoted) + `authoritative_router` (owns desktop) | Hybrid |
| Termination | Early-return cascade; Hermes ≤5 iters; executor bounded + dependency blocking | Bounded |

**Fixed workflow, autonomous loop, or hybrid?** **Hybrid, strongly weighted toward a fixed deterministic workflow.** The default path is a hand-ordered interceptor cascade with deterministic (regex) tool selection — closer to a *router/dispatcher* than an agent. An **autonomous ReAct-style loop exists** (Hermes/`ExecutionEngine`, LLM function-calling with tool feedback, ≤5 iterations) but is **narrowly gated** (multi-step signal + >8 words + an execution model present) and most requests never reach it.

**Conceptual comparison (architecture only — no performance claims):**

- **ReAct-style agents** (reason→act→observe loop): SILVIA's Hermes path *is* a bounded ReAct loop, but it's the exception, not the rule. The common path pre-selects the tool deterministically, so there's no model "reasoning" step for most actions.
- **Planner–executor architectures** (a planner emits a plan; an executor runs it): SILVIA has an explicit version — `authoritative_router`/interpreter produce a typed `TaskPlan`, and `TaskExecutor` runs it with dependency/condition/retry semantics. But the "planner" is mostly regex, and the executor is only reached for multi-launch desktop plans.
- **Pi / OpenCode / Hermes Agent** (LLM-centric coding/agent harnesses that lean on a strong model emitting tool calls into a loop): SILVIA is the inverse philosophy — small local models, **correctness pushed into deterministic harness code** (regex routing, Pydantic validation, postcondition verification, provenance). It trades model generality for predictability, auditability, and speed on commodity hardware. Its Hermes loop is the component most similar to those harnesses, but it's a fallback.
- The MAGI decision engine is a distinct **structured multi-agent debate** pattern (fixed stages, fixed personas, deterministic vote) — not an open-ended agent.

**Why it's architected this way.** The stated goal (`AGENT.md`, `GROUNDING_POLICY.md`) is *truthful, grounded, fast* assistance on local hardware. Deterministic routing + structured tools + the Gen-3 truthful-outcome/verification spine deliver the headline property (0% false-success) that an LLM-tool-calling loop on a 3B model would struggle to guarantee. The cost is a very large, hand-ordered legacy controller (§9).

---

## 8. Meta-Harness Readiness Assessment

**Meta-harness optimization** means an automated system that searches over harness *configurations* (prompts, tool sets, context policies, control-flow parameters) to improve an objective, treating the harness as the thing under test. Here's what SILVIA already offers, and what would complicate it.

### 8.1 Three distinct optimization targets (keep them separate)

1. **Optimize the harness** — change prompts, tool schemas, routing thresholds, context budgets, retry/verification policy. *No model retraining.* This is where SILVIA is most ready.
2. **Optimize the inference engine** — Ollama settings, quantization, `num_ctx`, `keep_alive`, or swapping to vLLM/llama.cpp/SGLang for throughput/latency. Affects speed/cost, not logic — but SILVIA has **no inference abstraction**, so this is code-invasive today (§5.7).
3. **Fine-tune the model** — update weights (LoRA/SFT). SILVIA does **none** of this and has no training code; it would require a dataset + pipeline entirely outside the current system. This is categorically different from (1) and (2): it changes the LLM, not the harness around it.

### 8.2 Existing evaluation & observability assets (the prime enablers)

| Asset | Where | Optimizer value |
|---|---|---|
| **493-case reliability benchmark** + multi-metric scorer | `backend/tests/evaluation/` (`silvia_reliability_benchmark.jsonl`, `scorer.py`, `run_benchmark.py`) | Labeled dataset run through the **real** stack; deterministic metrics incl. the hard **`false_success==0`** objective, per-category/difficulty accuracy, adversarial-pair divergence, paraphrase invariance, and failure **clustering**. **Regenerable** (`generate_benchmark.py`). This is the natural fitness function. |
| **25-case live QA suite** + rule evaluator | `agent/` (`run_tests.py`, `evaluate_results.py`, `test_cases/*.json`) | Second fitness signal against the *running* backend: latency, grounding, hallucination, tool routing, voice. Data-driven JSON. |
| **Autopilot closed loop** | `agent/run_silvia_autopilot.py` | A ready-made optimization driver: test→report→prompt→**swap-able coding-agent CLI**→git keep/rollback, with score-regression and protected-file guards. |
| **Execution traces + ledger** | `orchestration/tracing.py` (ring buffer, `trace_id` on every response), `services/execution_ledger.py` (persistent SQLite: execution/planner/failure logs) | Per-step, per-capability outcome/duration/verification data for reward shaping and offline analysis. |
| **136+ deterministic regression tests** | `backend/tests/test_orchestration_phase*.py` (17 files, ~3,021 LOC) | Guardrail to catch optimizer-induced regressions. |

### 8.3 Optimization surfaces, by level

1. **Prompt-level** — *Configurable:* MAGI persona/stage prompts are **file-based** (`modes/decision/prompts/*.txt`, chair at repo-root). *Hardcoded in Python:* the main `build_system_prompt`, conversational few-shots, and `SYSTEM_RULES`/`FEW_SHOTS` in `planner.py` (string constants — editable but in code).
2. **Tool-level** — the capability registry is a clean, declarative surface (names, schemas, risk, eligibility, verification policy, aliases) that an optimizer could add/remove/retag. The legacy 133-branch dispatcher is not declarative and is hostile to automated manipulation.
3. **Context-level** — `top_k`, `min_similarity` (0.60), history window (10/6/4), and `num_ctx` (4096) are tunable but **hardcoded at call sites**; the `ContextBudget` assembler exists but is unwired (a ready place to centralize this).
4. **Memory-level** — provider priority list, embedding model, cosine floors, TTLs — mostly constants; the provider abstraction makes adding/reordering providers feasible.
5. **Control-flow-level** — the decision-mode keyword list (`assistant_router.py:97`), `is_multistep` heuristics, interceptor ordering, `_MAX_ITERATIONS=5`, retry policies — the richest behavioral surface, but much of it is hardcoded and order-sensitive.
6. **Inference-level** — model names + temperatures (`config.py:188-241`), `keep_alive`, timeouts — all hardcoded constants; no router.
7. **Full-architectural** — swapping the legacy cascade for the typed authoritative pipeline end-to-end (the stated Gen-3 goal) is the biggest lever and the most invasive.

### 8.4 What should stay outside an optimizer's control

The evaluation infrastructure and safety controls must be **immutable to the optimizer**, and SILVIA already encodes this instinct: the autopilot's `PROTECTED_PATHS` forbid edits to test cases, the evaluator, the runner, and the policy docs (editing them to raise a score is treated as cheating → rollback + hard stop); the Obsidian vault is byte-fingerprinted; `AGENT.md`/`GROUNDING_POLICY.md` are off-limits. For meta-harness work, add to that list: the **SafetyEngine risk registry / policy profiles**, the **approval/workflow gating**, and the **verification policies** — an optimizer tuning toward "task success" must not be allowed to relax safety or verification to get there.

### 8.5 Dependencies that complicate experimentation

- **No inference abstraction** → inference-level experiments are code edits across ~8 sites.
- **8.4k-line `ConversationService` + order-sensitive interceptor cascade** → control-flow experiments risk wide blast radius; the hand-maintained precedence comments are fragile.
- **`handle` vs `handle_stream` duplication** → changes must be mirrored or transports diverge.
- **Single global mutable services + one SQLite file** → parallel experiment isolation needs care (the harnesses already use temp DBs and mocked effect boundaries — a good pattern to extend).
- **Benchmark registries are empty in the deterministic harness** (clarification recall is low by design) → some behaviors only manifest with seeded live registries.

**Bottom line:** SILVIA is **unusually ready for prompt-, tool-, and especially evaluation-driven meta-harness work** — it has a real benchmark, a real scorer, a closed-loop driver, traces, and safety-aware protected surfaces. It is **not ready for inference-level or full-architectural optimization** without first introducing an inference-client abstraction and decomposing the legacy controller.

---

## 9. Technical Assessment

An honest appraisal. **Complexity is not treated as quality.** Verified issues are separated from suspected ones.

### 9.1 Strengths

- **Truthfulness spine (verified).** The Gen-3 outcome model + verification + anti-hallucination guards deliver a benchmarked **0% false-success rate** and refuse-to-guess clarification. For a local-assistant that controls real systems, this is the right north star and it is actually implemented, not aspirational.
- **Deterministic, auditable routing.** Regex-first selection + Pydantic-validated capabilities + a persistent execution ledger + per-request traces make behavior inspectable and reproducible — rare in LLM apps.
- **Declarative capability registry.** A genuine single-source-of-truth for 34 tools (schema, risk, eligibility, verification, renderer) — a clean migration target.
- **Safety framework depth.** 177-entry risk registry, 5 levels, dangerous-pattern + contextual escalation, approval + workflow lifecycle, policy profiles.
- **Strong evaluation culture.** 493-case regenerable benchmark + 25-case live QA + 136 regression tests + an autopilot with anti-cheating guards.
- **Local-first privacy.** All inference and data stay on the machine.

### 9.2 Weaknesses & technical debt (verified)

- **The legacy monolith.** `conversation_service.py` is **8,434 lines in one class** (~150 methods, ~90 of them renderers); `_run_tool_impl` alone is ~1,930 lines / **133 branches**; `planner.py` is 5,297 lines. Single-responsibility is heavily violated (routing + dispatch + LLM + view rendering in one object).
- **Duplicated, order-sensitive control flow.** `handle` and `handle_stream` re-implement the interceptor cascade independently and **have already diverged** (projects branch). Regex fast-paths appear multiple times; correctness depends on hand-written precedence comments ("MUST run before…").
- **Safety gate asymmetry + fail-open (important).** The gate lives only in `_run_tool_impl`, so **every registry-migrated capability bypasses it** (including SSH/`execute_capability`), and gate exceptions are swallowed → **proceed** (fail-open).
- **Verification can't confirm launches in prod.** No `_PROCESS_CHECKER` is installed, so launch verification always returns `UNKNOWN` (honest, but never positively confirmed).
- **Broken semantic backfill.** `index_existing` queries non-existent columns → indexes 0 at every boot (dead code on the startup path).
- **Orphaned token streaming.** `/chat/stream` emits one `full` frame; the real `handle_stream` generator is unreachable.
- **Stale docs/comments.** `planner.py` docstring (claims LLM-primary), `pipeline.py` (pyttsx3/Phase-2), README DB diagram (multiple DBs), `docs/ARCHITECTURE.md` (gemma3:4b, `/api/assistant/chat`, port 8000), MEMORY note (KOSINE present, auto-repair stubbed) — all contradicted by code.
- **Dead/dormant code.** `DecisionEngine` class, `pipeline_fast` state machine, `build_bounded_context`/auto-provenance, `TaskExecutor` (except multi-launch), capabilities 31–34's `("workflows",)` eligibility (no such `IntentName`), `TIMEOUT_SECONDS`/`VIVEKA_*` constants.
- **No inference abstraction.** ~8 ad-hoc `httpx` call sites, no retry/pooling/circuit-breaker.

### 9.3 Quality attributes

| Attribute | Assessment |
|---|---|
| **Modularity / separation** | *Mixed.* Gen-3 (`orchestration/`, memory providers, capabilities) is clean and layered; Gen-2 (`ConversationService`, `planner`) is a monolith. The seam between them is explicit but incomplete. |
| **Scalability** | Single-process, single SQLite file, global mutable singletons, `reload=True`. Fine for one user / light LAN fleet; not built for concurrency or horizontal scale (suspected contention under load — would need profiling). |
| **Reliability** | High on the *truthfulness* axis (benchmarked). Operational reliability depends on Ollama being up (graceful degradation exists) and on the hand-ordered cascade staying correct. |
| **Extensibility** | Good via the capability registry + memory providers + file-based decision prompts + JSON test/benchmark cases. Poor via the 133-branch legacy dispatcher. |
| **Testability** | Strong: deterministic harness, mocked effect boundaries, temp DBs, 136+ tests + 493 benchmark. |
| **Observability** | Strong: per-request traces (`trace_id` on every response) + persistent execution/planner/failure ledger + observability API. Weakness: trace store is in-memory/bounded (200). |
| **Computational efficiency** | Deliberately tuned (small models, `keep_alive` split, regex-first to avoid LLM calls, `num_predict` caps). Fixed `num_ctx=4096` and no summarization cap long-context cost but also quality on long histories. |

### 9.4 Suspected (needs experiments/profiling, not asserted)

- Concurrency behavior of one WAL SQLite opened from ≥4 modules with `check_same_thread=False` under simultaneous requests.
- Real end-user latency of the non-streaming `/chat/stream` vs a restored token stream.
- Whether the regex-first router's accuracy on colloquial phrasing (benchmarked ~41% on "natural" category) materially hurts day-to-day use, or is masked by the explicit-command habit.
- Memory-growth/eviction behavior of `semantic_entries` over months (no eviction logic found beyond per-fact TTL).

---

## 10. Technical Glossary

- **Agent harness** — the code around an LLM (prompts, tools, context, control flow, memory, verification) that turns a text-completion model into a useful system. SILVIA's harness is `backend/app/**`.
- **Inference engine** — the server that loads model weights and generates tokens (here, **Ollama** at `:11434`).
- **LLM / model** — the trained weights (`qwen2.5:3b`, etc.). Stateless; no learning between calls.
- **Ollama** — local model server; SILVIA uses `/api/chat`, `/api/embeddings`, `/api/tags`, plus `keep_alive` and structured-output `format`.
- **ReAct loop** — reason → act (tool) → observe → repeat. SILVIA's Hermes/`ExecutionEngine` is a bounded ReAct loop (≤5 iters), used as a fallback.
- **Planner–executor** — a planner produces a plan; an executor runs it. SILVIA: typed `TaskPlan` + `TaskExecutor` (dependency/condition/retry).
- **AuthoritativeRoute** — the single routing decision per request (intent, eligible capabilities, selected plan, clarification, legacy fallback).
- **Capability** — a declarative tool definition (schema + risk + eligibility + verification + renderer) in the registry; the Gen-3 replacement for a legacy `if name==` branch.
- **ExecutionOutcome** — truth-preserving result status (`succeeded`/`failed`/`unknown`/`blocked`/`requires_approval`/`not_attempted`); `None` never means success.
- **Verification policy** — per-capability postcondition rule (`required`/`optional`/`not_required`/`not_supported`); a `required` launch verifies only if a process checker is installed (not in prod).
- **False-success rate** — fraction of failed/blocked/unverified actions reported as success. SILVIA's benchmark: **0.0%**.
- **Provenance (memory)** — tagging each fact with its source; assistant replies are excluded from factual recall so the model can't "learn" its own hallucinations.
- **Semantic memory** — past conversations embedded (`nomic-embed-text`, 768-d) and KNN-searched via sqlite-vec for retrieval-augmentation.
- **Brain63** — the user's Obsidian vault, read-only keyword-retrieved for grounding; off unless `BRAIN63_VAULT_PATH` is set.
- **MAGI / decision mode** — the 3-brain (SARASWATI/LAKSHMI/DURGA) debate+vote engine; 9 Ollama calls; strict-majority vote overrides the chair.
- **Hermes** — the stateless LLM tool-calling + synthesis helper; the loop that drives it is `ExecutionEngine`.
- **Safety gate** — pre-execution risk check in `_run_tool_impl`; blocks or converts high-risk tools into approval workflows. Bypassed by registry path; fail-open.
- **Workflow (`WF-NNN`) / Approval (`APR-NNN`)** — structured, expiring, audited gates for high-risk actions.
- **Trace / execution ledger** — per-request in-memory trace (bounded 200, `trace_id` on every response) and the persistent SQLite audit of executions/planner-decisions/failures.
- **`stt_only` / `presence_experimental`** — the stable default voice mode (one utterance, manual replay) vs the gated conversational mode (auto-TTS/barge-in).

---

## 11. Current Limitations & Unanswered Questions

### 11.1 Verified limitations (fix-ready facts)

1. **HTTP token streaming is off** — `/chat/stream` returns one `full` SSE frame; `handle_stream` is orphaned (`api/assistant.py:44-51` vs `conversation_service.py:8068`).
2. **Safety gate bypass + fail-open** — registry-migrated capabilities skip the gate; gate exceptions proceed (`conversation_service.py:1403-1434`).
3. **Launch verification never confirms** — `_PROCESS_CHECKER=None` in prod (`verification.py:64`).
4. **Semantic backfill broken** — `index_existing` column mismatch (`semantic_memory_service.py:152-188`).
5. **Authoritative ownership is narrow** — only `desktop_control` is owned; `web_research` is "forced" to the legacy adapter; all other intents are `legacy_fallback`. The deterministic `TaskExecutor` runs only for multi-launch desktop.
6. **KOSINE absent in `main`**; **vision inventory disabled** (`ENABLE_VISION_INVENTORY=false`); **mqtt transport is a stub**.
7. **Doc/code drift** across README, `docs/ARCHITECTURE.md`, several docstrings, and the project memory notes (details in §9.2).
8. **Port drift** 8000 vs 8001 between docs/`magi_ui` and the live frontend.
9. **Single global `default-session`** on the SPA; **auth off by default** (localhost bypass).

### 11.2 Open questions (need runtime data or a decision — not answerable from source alone)

- **Will Gen-3 actually retire Gen-2?** The rebuild deliberately stopped at "retire only when the replacement is proven" (133 legacy branches remain). What is the migration plan/sequence for the remaining capabilities, and the acceptance bar per family?
- **Is the orchestration rebuild intended to be committed as-is?** It's entirely uncommitted on `main`; the relationship to the `feature/kosine-memory-provider` branch (which still carries KOSINE) is unclear.
- **Should token streaming be restored** by wiring `/chat/stream` back to `handle_stream`, or is the single-frame + frontend sentence-chunking the intended UX?
- **Production runtime profile** — real concurrency behavior of the single SQLite file, actual per-request latency distribution, and memory growth of `semantic_entries` over time all require profiling the running system (the benchmark mocks the effect boundary and empties registries).
- **Should the registry path gain a safety gate** (closing the bypass) before more high-risk capabilities migrate?

### 11.3 What this document did *not* verify

- The bodies of all 133 legacy dispatch branches and all ~90 renderers individually (branch counts/families are from verified grep line numbers, not line-by-line reads).
- The `capri-silvia` C# app beyond its README and `AssistantTransport.cs` (scope-limited).
- Live runtime behavior — this was a **static** source analysis; dynamic claims (latency, concurrency) are marked as suspected and would need profiling.

---

*End of guide. Prepared as a read-only architecture reference and self-study companion. No SILVIA source was modified.*
