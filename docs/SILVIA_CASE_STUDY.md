# SILVIA: an engineering case study

> **S**trategic **I**ntelligence, **L**ogistics, **V**oice & **I**ntegrated **A**ssistant:
> a local-first, multi-model personal engineering agent.

| | |
|---|---|
| **Last updated** | 2027-01-01 |
| **Milestone** | Phase 1: core agent architecture and stabilisation (closing) |
| **Branch** | `next/agent-architecture` |
| **Code described** | `silvia/` package, version `4.0.0.dev0` (about 8,700 lines of Python, not counting tests) |
| **Status of this document** | Living record. Section 11 is the source of truth for what works; update it first. |

This case study describes SILVIA as it is actually implemented. Every claim
about behaviour was checked against the source code named next to it. Every
number comes from a recorded measurement, whose source is given. Where
something has not been verified, the text says so.

It is the narrative companion to the reference pages in [`docs/`](ARCHITECTURE.md).
Those pages go deeper on individual subsystems; this page explains how the
pieces fit together, why they were built this way, and what the evidence says.

---

## Contents

1. [Project overview](#1-project-overview)
2. [Project evolution](#2-project-evolution)
3. [Current system architecture](#3-current-system-architecture)
4. [Models and inference infrastructure](#4-models-and-inference-infrastructure)
5. [Agent orchestration and subagents](#5-agent-orchestration-and-subagents)
6. [Tool and skill infrastructure](#6-tool-and-skill-infrastructure)
7. [Meta-harness](#7-meta-harness)
8. [CLI and TUI](#8-cli-and-tui)
9. [Engineering decisions and tradeoffs](#9-engineering-decisions-and-tradeoffs)
10. [Testing and experimental results](#10-testing-and-experimental-results)
11. [Current implementation status](#11-current-implementation-status)
12. [Development roadmap](#12-development-roadmap)
13. [Reproducibility](#13-reproducibility)
14. [Milestone history](#14-milestone-history)
15. [Source references](#15-source-references)
16. [Maintaining this document](#16-maintaining-this-document)

Status labels used throughout:

| Label | Meaning |
|---|---|
| ✅ **Verified** | implemented, covered by tests, and used against the real models |
| 🟢 **Implemented** | implemented and unit-tested, but not sufficiently exercised live |
| 🟡 **Partial** | implemented with known gaps |
| 🧪 **Experimental** | a prototype; don't rely on it |
| 📋 **Planned** | not implemented |

---

## 1. Project overview

### What SILVIA is

SILVIA is a personal engineering agent that runs entirely on its owner's
computer. You talk to it in a terminal. It:
- reads, searches, creates and edits files;
- runs commands (with your approval);
- inspects the machine itself (CPU, GPU, memory, disks);
- fetches web pages;
- hands self-contained sub-tasks to subagents;
- follows installable skill instructions.

All inference uses local open-weight models:
- a 35B mixture-of-experts **orchestrator** for hard tasks;
- an 8B mixture-of-experts **worker** for routine ones;
- a 350M **router** model, served alongside the worker.

A deterministic harness sits between the models and the computer. It decides
what the model sees, which tools it may use and what happens when something
goes wrong.

```text
you ──▶ silvia (TUI / CLI) ──▶ router ──▶ harness loop ──▶ tools ──▶ your files, shell, machine
                                  │            │
                                  ▼            ▼
                           worker (8B)   orchestrator (35B)   ← local llama.cpp / PolyStrata servers
```

### Motivation

SILVIA began inside an earlier project: **MAGI**, a local decision-support
system in which several model "brains" evaluate a question, debate it and vote
(`PROJECT_DESCRIPTION.txt`). That grew into **CMD-CTR**, a voice-enabled
"personal AI operating system" with:
- a web dashboard;
- a hardware inventory;
- a fleet of networked nodes;
- read-only access to an Obsidian knowledge vault (Brain63).

Its operating contract (`AGENT.md`) states the goal that carried over: answer
questions about the user's projects and systems *truthfully, grounded in real
data*, run deterministic tools reliably, and be fast enough for voice. It also
lists the problems that motivated the rebuild:
- hallucinated project details;
- weak grounding in the knowledge vault;
- slow replies.

The `silvia/` agent is the response to those problems for engineering work.
It is a smaller, sharper core: a terminal agent whose every action goes
through a tool the harness controls and verifies.

### Problems it addresses

| Problem | SILVIA's approach |
|---|---|
| Models invent facts about files, code and hardware | The system prompt requires looking things up with a tool first; a read-only `system_info` tool answers hardware questions; the harness never fabricates tool output, and reports failures as failures |
| Small local models are unreliable at tool use | The harness absorbs their slips: tool-name aliases, argument type repair, schema errors the model can act on, four explicitly handled reply endings, loop and escalation limits |
| Large local models are slow | Routine requests go to the 8B worker; only complex ones, or ones where the worker is failing, go to the 35B orchestrator |
| Cloud agents send code and data off the machine | Everything runs on localhost; nothing is sent to a cloud service |
| "Improvements" that are really noise | Every harness or prompt change is measured on a fixed 36-task benchmark against the real models |

### Development objectives

1. **Reliability over features.** A deterministic tool beats a prompt hint,
   and an honest error beats a confident guess. This is in line with the
   project's operating contract, [AGENT.md](../AGENT.md).
2. **Local-first.** It runs on a single workstation: RTX 4090 Laptop GPU
   (16 GB VRAM), 64 GB RAM.
3. **Model-independent harness.** The loop, tools and permissions work
   unchanged with any OpenAI-compatible chat server.
4. **Measured progress.** Keep a benchmark and record before/after evidence
   for every change.
5. **Safe by default.** Command execution is confirmed by the user. File
   tools are confined to folder roots. Destructive commands are always
   blocked.

### Local-first philosophy

"Local-first" here means more than offline capability:
- the model weights are on the user's disk;
- the inference servers listen only on `127.0.0.1`;
- the agent's runtime data (`.silvia/`) stays next to the code;
- the only network traffic is what the user asks for (`web_fetch`, and
  `web_search` through a self-hosted SearXNG if configured).

The cost is that SILVIA must get useful work out of models small enough to run
on a laptop GPU. Much of the engineering in this case study follows from
that constraint.

### How it differs from coding agents and chatbots

| | Chatbot app | Cloud coding agent | **SILVIA** |
|---|---|---|---|
| Where the model runs | vendor cloud | vendor cloud | the user's GPU |
| Acts on the computer | no | yes (files, shell) | yes: files, shell, machine inspection |
| Models | one | usually one frontier model | three local models in tiers, with routing, escalation and fallback |
| Designed around | conversation | a strong model | **a weak model**: the harness repairs and guides an 8B model |
| Change control | — | vendor-tuned | a local benchmark, with the evidence kept in the repository |
| Scope | general chat | code repositories | a whole engineering workstation, and later hardware and robots |

### Potential applications

- **Day-to-day engineering:** navigating and editing repositories, running
  builds and tests, inspecting the machine.
- **Hardware projects:** the CMD-CTR backend already tracks parts, projects
  and BOMs. A future SILVIA tool category could reach it through the same
  permission path.
- **Research platform:** a small, instrumented, benchmarked harness is a good
  testbed for harness optimisation (Section 7) and small-model capability
  transfer (Phase 5).
- **Robotics:** an independent future extension (Section 12).

---

## 2. Project evolution

Dates are commit dates from `git log --all` unless noted. The early
generations were committed in large bundles, so a commit can postdate the work
it contains.

```mermaid
timeline
    title SILVIA / CMD-CTR evolution
    section MAGI and CMD-CTR (historical)
        2026-04-10 : Initial import — MAGI multi-brain decision engine, FastAPI backend, React UI (Ollama, small models)
        2026-06-10 : Voice pipeline — wake word, Speaches STT/TTS, Whisper, Piper
        2026-06-11 : World intelligence board · silvia-agent node protocol
        2026-06-12 : Watch Officer, semantic memory · Hermes execution engine, robotics node protocol
        2026-06-20 : Phases 8–18B bundle — hardware board, Brain63, knowledge graph, workflows, safety framework
        2026-06-28 : Chat model gemma3:4b → qwen2.5:3b (latency)
        2026-07-07 : agent/ — autonomous QA loop against the live backend
        2026-07-08 : KOSINE structured-memory provider (feature branch)
    section Backend rebuild (historical)
        2026-08-22 : Repository sanitised for public release
        2026-10-15 : OpenSILVIA orchestration audit and Phases 0–11 rebuild (committed 2026-12-31)
        2026-11-01 : Capri persona and speech-latency work (V3.8)
        2026-12-23 : Evidence-based architecture study of all generations
    section silvia/ agent (current)
        2026-12-30 : Agent Architecture v4 — silvia/ package, llama.cpp + PolyStrata, Ornith 1.5 / LFM2.5
        2026-12-31 : Harness hardening with OpenCode as a read-only reference — worker 60 → 70 of 72
        2027-01-01 : Interactive TUI, event bus, streaming, system-wide command · documentation checkpoint · Phase 1 fixes
```

### The three generations

| Generation | Code | Models | What it taught | Status |
|---|---|---|---|---|
| **MAGI** (April 2026) | `backend/` (decision mode), `magi_ui/` | Ollama: phi4-mini-reasoning, qwen2.5:3b, gemma2:2b, phi3:mini | Several small models debating don't make one reliable answer; structure matters more than model count | Historical, still in the repo |
| **CMD-CTR backend** (June–November 2026) | `backend/`, `frontend/`, `agent/`, `silvia-agent/` | Ollama: gemma3:4b, then qwen2.5:3b for chat; hermes3 for multi-step; nomic-embed-text | Deterministic fast paths and verification layers beat prompt rules. A 493-case evaluation of the rebuilt orchestration reached 93.5% accuracy with no false successes (`OPEN_SILVIA_PHASE11_RELIABILITY_EVALUATION.md`). Latency was the recurring pain | A separate working application ([docs/backend/](backend/README.md)), not re-verified at this milestone |
| **SILVIA agent** (December 2026 onwards) | `silvia/` | Ornith 1.5 35B-A3B (PolyStrata), LFM2.5-8B-A1B and LFM2.5-350M (llama.cpp) | This document | **Current** |

### Key decisions along the way

```mermaid
flowchart LR
    A["Many small models<br/>voting (MAGI)"] -->|"answers still ungrounded"| B["One assistant +<br/>deterministic tools<br/>(CMD-CTR)"]
    B -->|"large web/voice stack,<br/>slow, hard to verify"| C["Terminal agent with a<br/>verified tool harness<br/>(silvia/)"]
    C -->|"8B unreliable at tools"| D["Harness repairs and<br/>guides the small model<br/>(Dec 31)"]
    D -->|"needs a usable front end"| E["TUI over an event bus<br/>(Jan 1)"]
    E -.->|"next"| F["Skill interop · meta-harness ·<br/>memory · model adaptation"]
```

The two newest steps are documented in detail:
- the harness hardening, with its full before/after evidence, in
  [`OPENCODE_HARNESS_COMPARISON.md`](../OPENCODE_HARNESS_COMPARISON.md);
- the initial agent build in [`PROGRESS_AGENT_ARCH.md`](../PROGRESS_AGENT_ARCH.md).

---

## 3. Current system architecture

### 3.1 The whole system

```mermaid
flowchart TB
    subgraph UI["Presentation (silvia/cli, silvia/tui)"]
        TUI["TUI<br/>prompt_toolkit + Rich"]
        PLAIN["Plain chat REPL"]
        CLI["One-shot CLI<br/>run · status · doctor · models<br/>agents · tools · skills · benchmark<br/>meta-harness · config"]
    end
    BUS(["Event bus<br/>silvia/events.py"])
    subgraph CORE["Core"]
        CONV["Conversation<br/>cli/session.py<br/>history, DIRECT replies"]
        RT["Router<br/>routing/router.py"]
        H["Harness<br/>orchestration/harness.py"]
        AM["Agent manager<br/>orchestration/agent_manager.py"]
        CTX["Session facts<br/>orchestration/context.py"]
    end
    subgraph EXEC["Execution"]
        TR["Tool registry<br/>tools/registry.py"]
        TOOLS["17 tools<br/>fs · process · system<br/>research · coordination · skills"]
        PE["Permission engine<br/>permissions/engine.py"]
        SK["Skill registry<br/>skills/"]
    end
    subgraph INF["Inference (silvia/inference)"]
        MM["Model manager<br/>availability, real n_ctx"]
        PS["PolyStrataClient"]
        LC["LlamaCppClient"]
    end
    subgraph SERVERS["Local servers (127.0.0.1)"]
        ORN["PolyStrata :8080<br/>Ornith 1.5 35B-A3B"]
        WRK["llama.cpp :8081<br/>LFM2.5-8B-A1B"]
        RTR["llama.cpp :8081, same service<br/>LFM2.5-350M"]
    end
    subgraph EVAL["Evaluation"]
        BEN["Benchmark<br/>36 tasks"]
        META["Meta-harness<br/>(prototype)"]
    end
    TUI & PLAIN --> CONV
    CLI --> H
    CLI --> BEN
    CONV --> RT
    CONV --> H
    RT -.->|optional| MM
    H --> MM
    H --> TR
    TR --> PE
    TR --> TOOLS
    TOOLS -->|delegate| AM
    AM --> H
    TOOLS -->|find/load_skill| SK
    H & AM --> CTX
    MM --> PS --> ORN
    MM --> LC --> WRK
    LC --> RTR
    META --> BEN --> H
    H -. events .-> BUS
    AM -. events .-> BUS
    PE -. events .-> BUS
    CONV -. events .-> BUS
    BUS -.-> TUI
```

### 3.2 Components

| Component | Source | Lines | Responsibility | Talks to |
|---|---|---|---|---|
| Configuration | `silvia/config.py` | 157 | Every setting, from the environment or `<SILVIA_HOME>/.env` | read at call time by everything |
| Event bus | `silvia/events.py` | 89 | In-process publish/subscribe; tags events with a `source` (main or a subagent id) | core → TUI |
| CLI | `silvia/cli/` | 1,857 | argparse commands (including `sessions`, `--continue`, `--resume`), `Conversation`, plain REPL, approval prompts | router, harness, model manager, sessions |
| TUI | `silvia/tui/` | 2,060 | full-screen interactive interface: scrollable transcript, live area, status bar, slash commands, approval menu, session picker, transcript replay | `Conversation`, event bus |
| Sessions | `silvia/sessions/` | 1,041 | saving conversations as they happen (SQLite), restoring the model context, search, export, redaction, crash recovery | event bus, `Conversation` |
| Orchestration | `silvia/orchestration/` | 1,094 | the agent loop, subagents, session facts, the task record | models, tools |
| Routing | `silvia/routing/` | 186 | classify requests: DIRECT, WORKER, ORCHESTRATOR | router model |
| Inference | `silvia/inference/` | 822 | the model registry, the manager and the clients; streaming | local HTTP servers |
| Tools | `silvia/tools/` | 1,577 | registry, execution pipeline, 17 tools | permission engine, OS |
| Permissions | `silvia/permissions/` | 144 | folder roots, credential files, the dangerous-command block, approvals | tools, front ends |
| Skills | `silvia/skills/` | 287 | `SKILL.md` parsing, discovery, installation | tools, system prompt |
| Benchmark | `silvia/benchmark/` | 619 (runner) + task suite | 36 graded tasks, metrics, comparison | harness |
| Meta-harness | `silvia/meta_harness/` | 360 | the experiment loop over configuration | benchmark |

**Why this shape.** The core never prints. It returns results and emits
events, so the same loop serves:
- the TUI;
- the plain REPL;
- `silvia run --json`;
- the benchmark;
- subagents.

The inference layer hides which engine serves which model, so the harness is
engine-agnostic. Tools check their own permissions inside their handlers, so
no caller can bypass them.

### 3.3 The harness execution lifecycle

`Harness.run()` is the heart of SILVIA. Each model reply is classified into one
of four endings, each handled explicitly. The classification was adapted from
OpenCode's session runner; see Section 6.6.

```mermaid
flowchart TD
    S([task + messages + tier]) --> BUD["Budget: fit history to the window<br/>(ceiling = ctx × 0.85 − 1024; clip old tool output)"]
    BUD --> CALL["Model call<br/>max_tokens = clamp(1024..4096, ctx×0.98 − used×1.1)"]
    CALL -->|error| ERR{classify error}
    ERR -->|overflow, first time| PRUNE[prune old tool output] --> CALL
    ERR -->|transient, < 2 retries| CALL
    ERR -->|tools rejected| NOTOOLS[retry without tools] --> CALL
    ERR -->|other| FB{other tier online?}
    FB -->|yes| SWITCH[fall back to the other tier] --> CALL
    FB -->|no| FAIL([report the error])
    CALL --> END{reply ending}
    END -->|tool calls| RUN["Run each tool in order<br/>(registry pipeline, §6)"]
    RUN --> ESC{"3 of the last 5 calls failed,<br/>or 'I need to escalate'?"}
    ESC -->|"yes (worker, once)"| UP[switch to orchestrator] --> NEXT
    ESC -->|no| NEXT{budget left?}
    END -->|text| DONE([final answer])
    END -->|empty| NUDGE["nudge for a visible answer<br/>(≤ 2)"] --> NEXT
    END -->|cut off| CONT["ask to continue in smaller pieces<br/>(≤ 2)"] --> NEXT
    NEXT -->|yes| BUD
    NEXT -->|"last step"| LAST["tools disabled:<br/>'summarise what you did'"] --> CALL
```

Limits, all configurable:
- 15 model calls per task (`MAX_ITERATIONS`);
- 50 tool calls per task (`MAX_TOOL_CALLS`).

After an invalid or cut-off tool call, the next call uses temperature ≥ 0.7,
to break a model out of repeating itself. Chat history keeps each turn's
tool exchanges:
- tool results are clipped to 600 characters;
- past 60 messages, history is trimmed back to about the last 30, at a user
  message boundary.

### 3.4 Module relationships

```mermaid
flowchart LR
    cli_main["cli/main.py"] --> session["cli/session.py"]
    tui_app["tui/app.py"] --> session
    tui_app --> tui_state["tui/state.py"] --> events
    tui_app --> tui_render["tui/render.py"]
    tui_app --> tui_cmds["tui/commands.py"]
    tui_app --> tui_tx["tui/transcript.py"]
    tui_app --> tui_replay["tui/replay.py"] --> sess_store
    session --> sess_rec["sessions/recorder.py"] --> sess_store["sessions/store.py"]
    sess_rec --> events
    session --> sess_restore["sessions/restore.py"] --> sess_hist["sessions/history.py"]
    sess_restore --> sess_store
    session --> router["routing/router.py"]
    session --> harness["orchestration/harness.py"]
    session --> context["orchestration/context.py"]
    harness --> mm["inference/model_manager.py"]
    harness --> registry["tools/registry.py"]
    harness --> events["events.py"]
    registry --> perm["permissions/engine.py"]
    registry --> fs["tools/fs.py"] & proc["tools/process.py"] & sys_["tools/system.py"] & res["tools/research.py"] & coord["tools/coordination.py"]
    coord --> agents["orchestration/agent_manager.py"] --> harness
    coord --> skills["skills/registry.py"] --> loader["skills/loader.py"]
    agents --> context
    mm --> reg["inference/model_registry.py"]
    mm --> llc["inference/llamacpp.py"] & psc["inference/polystrata.py"] --> base["inference/base.py"]
    bench["benchmark/runner.py"] --> harness
    meta["meta_harness/experiment.py"] --> bench
```

The single cycle, `agent_manager → harness → registry → coordination →
agent_manager`, is intentional: a subagent *is* a harness run, started by a
tool. It is bounded by the denied tools and the depth limit (§5.4).

### 3.5 Data and control flow of one chat turn

```mermaid
sequenceDiagram
    actor U as User
    participant T as TUI
    participant C as Conversation
    participant R as Router
    participant H as Harness
    participant M as Model server
    participant X as Tool registry
    participant B as Event bus
    U->>T: types a request, Enter
    T->>C: respond(text, stream=True)
    C->>R: route(text)
    R-->>C: WORKER / ORCHESTRATOR / DIRECT
    C-->>B: route
    alt DIRECT (greeting, time, date)
        C-->>T: local reply (no model call)
    else model tier
        C->>H: run(task, system prompt + history, tier)
        loop until a final answer or the budget runs out
            H-->>B: model_call
            H->>M: POST /v1/chat/completions (stream)
            M-->>H: tokens / tool calls
            H-->>B: token … model_result (usage)
            opt tool calls
                H-->>B: tool_call
                H->>X: execute(name, args)
                X-->>H: ToolResult
                H-->>B: tool_result
            end
        end
        H-->>C: final text + tool exchange
        C-->>T: reply
    end
    B-->>T: every event updates the live area and the status bar
```

### 3.6 Inference backend abstraction

```mermaid
classDiagram
    class InferenceClient {
        <<abstract>>
        +chat(messages, tools, temperature, max_tokens) CompletionResult
        +stream_chat(...) async iterator
        +health_check() bool
        +list_models() list
    }
    class LlamaCppClient {
        +server_context_length() int
    }
    class PolyStrataClient {
        +health_check() bool
    }
    class ModelManager {
        +check_all() dict
        +is_available(role) bool
        +client(role) InferenceClient
        +context_length(role) int
    }
    class ModelRegistry {
        +get(role) ModelSpec
    }
    InferenceClient <|-- LlamaCppClient
    InferenceClient <|-- PolyStrataClient
    ModelManager --> ModelRegistry
    ModelManager --> InferenceClient
```

Source: `inference/base.py` (`InferenceClient`, `stream_completion`) and
`inference/model_manager.py`.
- The registry maps the orchestrator to PolyStrata, and the worker and router
  to llama.cpp.
- `LlamaCppClient` sends the exact cached model name, and reads the real
  `n_ctx` from `/props`.
- `PolyStrataClient` checks health through `/v1/models`, falling back to
  `/health`.

Both engines speak the OpenAI-compatible chat API, so the harness sees one
interface. `stream_completion()` assembles streamed deltas, including
incremental tool-call arguments, into exactly the `CompletionResult` the
non-streaming call returns, and unit tests check that. Streaming therefore
changes presentation, never behaviour. Adding an engine means one client
class and one registry entry; see
[MODELS_AND_INFERENCE.md](MODELS_AND_INFERENCE.md#adding-an-inference-backend).

### 3.7 Model routing and selection

```mermaid
flowchart TD
    IN([request]) --> P{execution profile}
    P -->|worker_only| W[WORKER]
    P -->|orchestrator_only| O[ORCHESTRATOR]
    P -->|full_routing| MODE{"route mode = auto<br/>and router model online?"}
    MODE -->|yes| LLM["router model:<br/>one word"]
    LLM -->|WORKER / ORCHESTRATOR| OUT
    LLM -->|DIRECT| AGREE{rules agree?}
    AGREE -->|yes| D[DIRECT]
    AGREE -->|no| W
    LLM -->|UNCERTAIN, unknown word, error| RULES
    MODE -->|no| RULES["deterministic rules"]
    RULES -->|greeting, small talk, time, date, thanks| D
    RULES -->|"complexity pattern, or > 500 chars"| O
    RULES -->|everything else| W
    W & O --> OUT{"--model / /model override?<br/>wanted tier online?"}
    OUT -->|"offline → the other tier"| TIER([tier used])
    OUT --> TIER
    D --> LOCAL([local reply, no model])
```

Source: `routing/router.py`, `cli/session.py` (`route`, `_pick_role`). The
rules are the tested path. The router-model path is unit-tested with a
scripted model, but has not been benchmarked with the real LFM2.5-350M
(§11). In a live spot check (2027-01-01) it agreed with the rules on 11 of
12 hand-written prompts, in 13–163 ms per call on the CPU
([ORCHESTRATION.md](ORCHESTRATION.md)).

### 3.8 Main agent and subagents

```mermaid
flowchart TB
    subgraph MAIN["Main agent (orchestrator tier)"]
        MH["Harness run<br/>system prompt: identity, session facts,<br/>capabilities, behaviour rules"]
    end
    MH -->|"delegate(agent, task, context)"| AMGR["AgentManager<br/>limits: 8 active, depth 3"]
    AMGR --> S1["explorer<br/>worker tier · read-only tools · 25 calls"]
    AMGR --> S2["coder<br/>worker tier · edit + shell · 30 calls"]
    AMGR --> S3["planner<br/>orchestrator tier · no tools"]
    S1 & S2 & S3 -->|"#lt;subagent-result#gt; report"| MH
    classDef sub fill:#f6f1de,stroke:#c9a227;
    class S1,S2,S3 sub;
```

Each subagent is a fresh harness run with:
- its own message list;
- its profile's instructions;
- a fixed framing ("you cannot see the earlier conversation; your final
  message is your report");
- the shared session facts;
- its profile's tool allowlist, minus `delegate` and `ask_user`;
- a tool budget and a 120 s timeout.

Details are in Section 5.

### 3.9 The tool execution pipeline

```mermaid
flowchart LR
    A["model: tool call<br/>name + JSON args"] --> B{"name known?"}
    B -->|"alias (bash, cat, ls, str_replace…)"| B2["map + '[note] use X next time'"] --> C
    B -->|unknown| BX["error + 'did you mean'"]
    B -->|yes| C{"offered to this task?"}
    C -->|no| CX[refused]
    C -->|yes| D["coerce types<br/>'3'→3, 'true'→true, JSON strings,<br/>restore \\n-mangled Windows paths"]
    D --> E{"JSON-schema valid?"}
    E -->|no| EX["error listing each problem<br/>+ what was sent"]
    E -->|yes| F["approval<br/>(SILVIA_CONFIRM_TOOLS, if an approver is attached)"]
    F -->|declined| FX["'user declined — don't retry'"]
    F --> G["handler runs with a timeout<br/>permission checks inside"]
    G --> H{"result > 12,000 chars?"}
    H -->|yes| I["head + tail to the model;<br/>full text saved to .silvia/tool-output/"]
    H -->|no| J([ToolResult → conversation])
    I --> J
```

Every failure becomes a `ToolResult` with `success=False` and a message the
model can act on. Nothing is raised into the loop. Source:
`tools/registry.py` (`execute`, `_coerce`, `_validation_error`) and
`orchestration/harness.py` (`truncate_tool_output`).

### 3.10 Skill discovery and loading

```mermaid
sequenceDiagram
    participant SP as System prompt
    participant M as Model
    participant FS as find_skill
    participant LS as load_skill
    participant R as Skill registry
    Note over R: built-in silvia/skills/examples/<br/>+ user .agents/skills/ (SILVIA_SKILLS_DIR)
    SP->>M: "Skills: git-helper: Git repository operations…"
    M->>FS: find_skill("git")
    FS->>R: search name / description / tags
    R-->>M: git-helper v1.0.0 — …
    M->>LS: load_skill("git-helper")
    LS->>R: get body
    R-->>M: step-by-step instructions
    M->>M: follows them with its normal tools<br/>(same permission checks)
```

### 3.11 Permission enforcement

```mermaid
flowchart TD
    subgraph FILES["File tools"]
        RP["resolve path (follow symlinks)"] --> RR{"under FS_READ_ROOTS?"}
        RR -->|no| DENY1([denied])
        RR -->|"yes, write"| WR{"under FS_WRITE_ROOTS<br/>and not .env / id_rsa / id_ed25519 / credentials.json?"}
        WR -->|no| DENY2([denied])
    end
    subgraph SHELL["execute_command"]
        CP{"dangerous pattern?<br/>rm -r, rmdir /s, del /s, format,<br/>mkfs, Remove-Item -Recurse, shutdown…"}
        CP -->|yes| DENY3([always refused, no prompt])
        CP -->|no| WD{"working_directory readable?"}
        WD -->|no| DENY4([denied])
        WD -->|yes| AP{"approver attached?"}
        AP -->|"TUI / chat / run"| ASK["ask: Yes · Yes for this tool this session · No"]
        AP -->|"benchmark / meta-harness"| RUNX([runs unattended])
        ASK -->|No| DENY5([declined])
        ASK -->|Yes| RUNX
    end
```

This is an **accident-prevention** model, not a sandbox. An approved command
runs with the user's rights and isn't confined to the roots. The limits are
listed in [SECURITY.md](SECURITY.md#known-limitations).

### 3.12 Verification and error recovery

| Failure | Detection | Recovery | Source |
|---|---|---|---|
| Server overloaded or dropped | error text classified as transient | retry, at most twice | `harness.py` `classify_model_error` |
| Context overflow | server error classified as overflow | prune old tool output once, then retry | `harness.py` |
| Server rejects tools | a 400 error about tool calling | retry without tools for the rest of the task | `harness.py` |
| Tier down mid-task | any other error | fall back to the other tier (`fallback` event) | `harness.py` |
| Worker keeps failing | 3 of the last 5 tool calls failed, or escalation phrases | switch to the orchestrator once (`escalation` event) | `_should_escalate` |
| Empty reply | no content, no tools | nudge (≤ 2) | four-endings loop |
| Reply cut off | `finish_reason == "length"` | ask to continue in smaller pieces (≤ 2) | four-endings loop |
| Malformed tool call | invalid JSON or schema | error returned to the model; temperature ≥ 0.7 next time | registry, harness |
| Runaway task | budgets | last step forces a summary without tools | harness |
| Tool crashes or hangs | exception, timeout | failed `ToolResult` with the reason | registry |
| Model claims a file it never wrote | — | the benchmark grades files and actions, not wording | benchmark |

`Harness.verify()` exists but is not called: post-hoc verification by a second
model is not part of the loop yet (§11).

### 3.13 The presentation layer

```mermaid
flowchart LR
    subgraph CORE["Core (never prints)"]
        H[Harness] & A[AgentManager] & P[PermissionEngine] & C[Conversation]
    end
    H & A & P & C -->|emit kind, data| BUS(["EventBus<br/>source = main or subagent id"])
    BUS --> ST["LiveState<br/>tui/state.py"]
    ST --> LIVE["live area:<br/>streaming text, running tools,<br/>subagents"]
    ST --> BAR["status bar:<br/>tier, route, ctx used/limit, state"]
    ST --> SB["transcript:<br/>finished items via Rich,<br/>scrollable inside SILVIA"]
    IN["input box<br/>multi-line, history, completion"] --> C
    APPROVER["approval menu"] <--> P
```

Event kinds:
- harness: `turn_start`, `turn_end`, `model_call`, `token`, `model_result`,
  `tool_call`, `tool_result`, `notice`, `fallback`, `escalation`;
- agent manager: `subagent_spawn`, `subagent_status`, `subagent_result`;
- permission engine: `permission`;
- Conversation: `route`.

The session recorder (§8.6) is a second subscriber on the same bus. It writes
tool calls, subagents and notices to the session store, so persistence needed
no change to the harness.

The context figure in the status bar comes only from token usage the server
reported, never from an estimate.

### 3.14 The meta-harness subsystem

This is described in Section 7. In brief: it runs a baseline benchmark,
proposes one configuration change, runs a candidate benchmark, then accepts
or rejects. It is a 🧪 prototype.

---

## 4. Models and inference infrastructure

### 4.1 Configured models

| | Orchestrator | Worker | Router |
|---|---|---|---|
| **Model** | Ornith 1.5 35B-A3B, APEX-I-Compact build | LFM2.5-8B-A1B | LFM2.5-350M |
| **Architecture** | mixture-of-experts; "A3B" = about 3B parameters active per token, by naming convention | mixture-of-experts; about 1B active | dense, 350M |
| **Engine** | PolyStrata (`strata-poly.exe`, CUDA 12.4) | llama.cpp (`llama.exe`, Windows app) | llama.cpp |
| **Format / quantisation** | GGUF, APEX-I-Compact (+ `mmproj.gguf` vision projector) | GGUF Q4_K_M | GGUF Q8_0 |
| **File size (measured on disk)** | 16.24 GB (+ 0.84 GB mmproj) | 4.80 GB | 0.35 GB |
| **Context** | 131,072 (`--max-context`) | 16,384 (`-c`); the real `n_ctx` is read from `/props` | 4,096 |
| **Placement** | GPU 0 with a PolyStrata expert-profile pack, 15 CPU threads | 35 GPU layers (`scripts/llama_models.ini`) | CPU (`n-gpu-layers = 0`, same file) |
| **Endpoint** | `127.0.0.1:8080` | `127.0.0.1:8081` | `127.0.0.1:8081`, the worker's service, by model name |
| **Launcher** | `scripts/start_polystrata.bat` | `scripts/start_worker.bat` | loaded by the worker's service on first use, by `silvia models serve --wait`, or by `scripts/start_router.bat` |
| **Role** | complex, multi-step and design tasks; escalation target; planner subagent | routine tasks (the default); most subagents | request classifier |
| **Tools offered** | 16 (everything usable, including `delegate`) | 15 (no `delegate`) | none |
| **Status** | ✅ | ✅ | 🟢 on by default; spot-checked live, not benchmarked |

**Hardware.** RTX 4090 Laptop GPU (16,376 MiB), Intel i9-13900HX
(24 cores / 32 threads), 64 GB RAM, Windows 11. The orchestrator and the worker
have run at the same time on this machine: `silvia status` showed both online
throughout this milestone's testing. How PolyStrata divides the 35B model
between GPU and system memory is internal to PolyStrata. VRAM use was not
measured here.

### 4.2 Why two engines

```mermaid
flowchart LR
    H[SILVIA harness] -->|"OpenAI-compatible HTTP"| PS & LC
    subgraph PS["PolyStrata (separate project)"]
        direction TB
        P1["35B MoE with an expert profile<br/>on a 16 GB GPU"] --> P2["/v1/chat/completions"]
    end
    subgraph LC["llama.cpp (llama.exe)"]
        direction TB
        L1["-hf LiquidAI/…:Q4_K_M<br/>cached GGUF"] --> L2["/v1/chat/completions<br/>/props (n_ctx)"]
    end
```

- **PolyStrata** runs the 35B mixture-of-experts model on a 16 GB laptop GPU,
  using an expert-profile pack and a conversation cache. It is a separate
  project: SILVIA only starts it, through its own launcher, and talks to it
  over HTTP.
- **llama.cpp** is the standard engine for small GGUF models. It downloads and
  caches them from Hugging Face (`-hf`), reports the real context size, and is
  quick to restart.
- Quirks SILVIA handles (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)):
  - the `llama.exe` Windows app runs **one service at a time**, in router
    mode, so the router model shares the worker's service (one port, picked
    by model name) instead of running its own, which would stop the worker;
  - with a `--models-preset` file, each model gets only its preset settings,
    so both models are listed in `scripts/llama_models.ini`;
  - the service's control socket can stop answering, and a stopped service
    can leave a `service.sock` that Windows won't delete (TROUBLESHOOTING);
  - without `-c` it serves 4 slots of 4,096 tokens;
  - a crashed service can leave a stale `service.sock`.

### 4.3 Execution profiles and coordination strategies

```mermaid
flowchart TB
    subgraph FR["full_routing (default)"]
        direction LR
        fr1[request] --> fr2{rules} -->|routine| fr3[worker] -->|stuck| fr4[orchestrator]
        fr2 -->|complex| fr4
        fr2 -->|greeting / time| fr5[local reply]
    end
    subgraph WO["worker_only"]
        direction LR
        wo1[request] --> wo2[worker] -.->|"escalation / offline fallback"| wo3[orchestrator]
    end
    subgraph OO["orchestrator_only"]
        direction LR
        oo1[request] --> oo2[orchestrator] -.->|"delegate"| oo3["worker subagents"]
    end
```

Profiles choose the *route*; they don't pin the tier. Fallback and escalation
still apply, as documented. `--model worker|orchestrator` forces a tier for a
session or a run. An unknown profile is refused with exit code 2.

### 4.4 Measured performance

All figures come from the benchmark. TTFT and tokens/s are measured by the
client per call, but no summary of them has been recorded, so none is
reported here.

The rows below are from the headline round of
`OPENCODE_HARNESS_COMPARISON.md` §5 (36 tasks × 2, temperature 0):

| Measurement | Worker (8B) before → after | Orchestrator (35B) before → after |
|---|---|---|
| Average latency per task | 10.95 s → 6.09 s | 7.20 s → 8.79 s |
| Average prompt tokens per task | 4,753 → 6,434 | 5,370 → 7,659 |
| Average peak context per task | 2,437 → 3,117 tokens | 2,476 → 3,537 tokens |
| Average model calls per task | 1.94 → 2.18 | 2.27 → 2.19 |

Later measurements:
- After the fixes from the user's chat testing, the worker's average latency
  fell to **4.19 s**, with 70/72 passing (same record).
- The checkpoint run on 2027-01-01, after the TUI changes, averaged 2.2 s per
  task with 32/36 passing (`benchmark_results/bench_41c39c2c.json`, a local,
  git-ignored file). That was a single run with a different mix of
  timeouts, so it isn't directly comparable.

The worker's latency more than halved because it stopped wandering: fewer
runaway loops, timeouts and repeated calls. Its raw speed didn't change. The
orchestrator got slower for the opposite reason: the richer prompt and tool
descriptions that fixed the worker add about 2,300 prompt tokens per task, and
the 35B had no failures left to remove.

---

## 5. Agent orchestration and subagents

### 5.1 From request to result

1. **Interpret.** The router classifies the request (§3.7). DIRECT requests
   (greetings, the time, the date) are answered locally, without a model call.
2. **Select a model.** Routine work goes to the worker and complex work to the
   orchestrator. `--model` overrides this, and an offline tier falls back to
   the other.
3. **Plan.** There is no separate planning phase in the main loop: the model
   plans implicitly through its tool calls. The orchestrator can call the
   `planner` subagent, which runs on the orchestrator tier with no tools, for
   an explicit ordered plan.
4. **Delegate.** The orchestrator can hand a self-contained piece of work to a
   subagent with `delegate`.
5. **Control tools.** Each tier and each subagent gets an exact tool list.
   A tool outside it is refused even if the model calls it.
6. **Collect and verify.** Subagent reports come back as structured
   `<subagent-result>` blocks with the state and the tool-call count.
   Failures come back as `state="failed"` with the reason, never as an
   invented answer.
7. **Handle failure.** The recovery table in §3.12 applies to every run,
   subagents included.
8. **Manage resources.** Context budgeting uses the server's real window, and
   history is clipped and trimmed. Subagents run one at a time, so they never
   compete for the GPU.

### 5.2 A simple task

"What GPU do I have?" was a real failure case before the `system_info` tool;
since then the benchmark records 12/12.

```mermaid
sequenceDiagram
    actor U as User
    participant C as Conversation
    participant R as Router
    participant H as Harness
    participant W as Worker (8B)
    participant T as system_info
    U->>C: What GPU do I have?
    C->>R: route
    R-->>C: WORKER (default routing)
    C->>H: run (worker, 15 tools)
    H->>W: system prompt + question
    W-->>H: tool call system_info()
    H->>T: execute (read-only, 40 s timeout)
    T-->>H: CPU, RAM, GPUs with VRAM, disks, OS
    H->>W: tool result
    W-->>H: "You have an NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB…"
    H-->>C: answer
    C-->>U: answer
```

### 5.3 A complex task with delegation

```mermaid
sequenceDiagram
    actor U as User
    participant C as Conversation
    participant O as Orchestrator (35B)
    participant D as delegate tool
    participant AM as AgentManager
    participant E as explorer subagent (worker 8B)
    participant FS as read_file / grep / glob
    U->>C: Audit how permissions are enforced across the codebase and propose a refactor
    C->>C: route → ORCHESTRATOR (complexity pattern)
    C->>O: run (orchestrator, 16 tools)
    O->>D: delegate(explorer, "Find every call into PermissionEngine under silvia/ and list file:line and what each checks")
    D->>AM: spawn (depth and active-agent limits checked)
    AM->>E: fresh harness run: profile + framing + session facts + task<br/>tools = read_file, list_directory, glob, grep · 25 calls · 120 s
    loop exploration
        E->>FS: grep / read_file
        FS-->>E: matches, file contents
    end
    E-->>AM: report with file:line references
    AM-->>D: result
    D-->>O: #lt;subagent-result agent=explorer state=completed tool_calls=7#gt; …
    O->>O: reads key files itself, drafts the proposal
    O-->>C: findings + refactor plan
    C-->>U: answer (the TUI shows the subagent's tools indented under it)
```

The tool-call count shown is illustrative. The sequence of steps matches the
implementation: `delegate` waits for the report, and the subagent's events
carry its id, so the TUI nests them.

### 5.4 Independent contexts and limits

| Property | Main agent | Subagent |
|---|---|---|
| Messages | system prompt + chat history + request | profile instructions + framing + session facts + task (+ context) |
| Sees the conversation | yes | **no**: the task text must carry goals and files |
| Session facts (cwd, shell, roots, date, OS) | yes | yes (`orchestration/context.py`) |
| Tools | the tier's policy | the profile's allowlist minus `delegate` and `ask_user` |
| Budget | 15 calls, 50 tool calls | 15 calls, the profile's tool budget (0–30), 120 s |
| Can ask the user | yes (`ask_user`) | no |
| Can delegate | orchestrator only | no, so nesting stops at one level |
| Events tagged | `main` | its agent id |

The eight profiles:

| Profile | Tier | Tool budget | Tools |
|---|---|---|---|
| `general` | worker | 20 | every usable tool except `delegate` and `ask_user` |
| `coder` | worker | 30 | `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `execute_command` |
| `explorer` | worker | 25 | `read_file`, `list_directory`, `glob`, `grep` |
| `researcher` | worker | 15 | `web_fetch` (+ `web_search` with SearXNG) |
| `file_manager` | worker | 20 | `read_file`, `write_file`, `edit_file`, `list_directory`, `glob`, `execute_command` |
| `debugger` | worker | 25 | `read_file`, `execute_command`, `glob`, `grep` |
| `planner` | orchestrator | 0 | none |
| `verifier` | worker | 15 | `read_file`, `execute_command`, `grep`, `glob` |

### 5.5 Many logical agents, one model

```mermaid
flowchart LR
    subgraph LOGICAL["Logical agents (each its own message list)"]
        M["main agent"]
        X["explorer #1"]
        Y["coder #2"]
        Z["verifier #3"]
    end
    subgraph PHYSICAL["One llama.cpp process, one copy of the weights"]
        SRV["LFM2.5-8B-A1B :8081<br/>stateless HTTP requests<br/>prompt-prefix cache"]
    end
    X & Y & Z -->|"POST /v1/chat/completions<br/>(one at a time)"| SRV
    M -->|"orchestrator tier"| ORN["Ornith 35B :8080"]
```

A subagent is not a model instance. It is a **conversation**: a list of
messages the harness sends with each request. The inference server is
stateless between requests, so any number of logical agents can share one
loaded copy of the weights, with no extra VRAM per agent. The harness
serialises the calls: tool calls run in order, and `delegate` waits for its
report. Two consequences:
- subagents don't compete for the GPU, and there is exactly one model per tier
  in memory;
- they also don't run in parallel. `MAX_ACTIVE_SUBAGENTS = 8` is a safeguard,
  not a concurrency level.

llama.cpp's prompt-prefix cache helps repeated calls within one agent's
conversation. This is also why the system prompt contains the date but not the
time: a prompt that changes every minute would defeat the cache.

---

## 6. Tool and skill infrastructure

### 6.1 Implemented tools

| Category | Tools | Notes |
|---|---|---|
| filesystem | `read_file`, `list_directory`, `glob`, `grep`, `write_file`, `edit_file` | line-numbered reads in 2,000-line pages; `edit_file` needs an exact, unique match and shows the closest lines on failure |
| process | `execute_command`, `process_status`, `stop_process` | `cmd.exe` on Windows, `/bin/sh` elsewhere; default timeout 60 s, max 600; background processes log to `.silvia/background/`; a timeout kills the whole process tree |
| system | `system_info` | read-only: CPU, RAM, GPUs with VRAM, disks, OS, which local model sizes fit |
| research | `web_fetch`, `web_search` | fetched content is marked untrusted; `web_search` is offered only when `SEARXNG_URL` is set |
| coordination | `ask_user`, `delegate`, `tool_search` | `delegate` is orchestrator-only |
| skills | `find_skill`, `load_skill` | |

Full parameter reference: [TOOLS.md](TOOLS.md).

### 6.2 Registration, discovery and selection

Each tool module exposes `register_all(registry)`, which adds
`ToolDefinition`s: name, description, JSON schema, category, tags and timeout.
The registry decides what each task sees:
- `all_schemas()` hides tools that can't work here (no SearXNG, no
  `web_search`). A model shown a tool will claim the ability.
- `names_for_role(role)` applies the tier policy (`ROLE_HIDDEN_TOOLS`).
- Subagents pass their own allowlist.
- `tool_search(query)` lets a model look tools up by keyword.

Task hints live **in the tool descriptions**, not the system prompt. The 8B
model follows a hint next to the schema it is about to fill far better than a
rule list it read at the start.

### 6.3 Validation, execution and results

The pipeline in §3.9 is the whole story. Two details matter in practice:
- **Argument repair before validation.** Small models send `"3"` for 3 and
  `"true"` for true, or JSON arrays as strings. Windows paths written in JSON
  without doubled backslashes arrive as newline and tab characters. All of
  these are repaired, because no real path contains those characters. The
  schema then validates the repaired arguments.
- **Output is bounded but never lost.** A result above 12,000 characters
  (about 3k tokens of a 16k window) reaches the model as head + tail plus a
  note with the path of the full text, which it can page through with
  `read_file`.

### 6.4 Filesystem and terminal operations

File tools resolve paths (following symlinks) and check them against the roots
*inside the handler*, so a misbehaving caller can't skip the check.
`execute_command`:
- refuses a bare `cd` (the harness explains that each call is a new shell and
  to pass `working_directory`);
- checks the dangerous-command pattern, then asks for approval;
- kills the whole process tree on timeout, not just `cmd.exe`.

### 6.5 Permissions, plugins and MCP

- **Permissions:** §3.11 and [SECURITY.md](SECURITY.md).
- **Extensibility today:** the tool registry is modular. A new tool is a
  handler plus a `ToolDefinition` in a module's `register_all`
  ([TOOLS.md](TOOLS.md#adding-a-tool)). There is **no runtime plugin
  loading**: tools are Python modules in the package.
- **MCP:** 📋 planned (Phase 2). The design intent is that external MCP tool
  servers would register into the same registry, and so pass through the same
  validation, permission and approval path, rather than a parallel one.

### 6.6 Patterns adopted from reference implementations

The December 2026 hardening used **OpenCode** as a read-only reference:
- repository: <https://github.com/anomalyco/opencode>
- commit: `489521e`
- licence: MIT, © 2025 opencode

No OpenCode code, TypeScript or dependencies were copied. Ideas reimplemented
closely carry an attribution comment at the location shown:

| Pattern | Adapted from (OpenCode) | SILVIA location |
|---|---|---|
| Four explicit reply endings (tools / text / empty / cut off) and error classification | session runner | `orchestration/harness.py:113` |
| Loop recovery prompt wording (nudge, continue, last step) | session runner | `orchestration/harness.py:477` |
| Context reserve of 15% before compaction | compaction trigger | `orchestration/harness.py:346` |
| Tool-name repair (aliases for other agents' tool names) | tool-input-repair plugin | `tools/registry.py:23` |
| Edit matching tiers (exact; then typographic characters normalised; then line-by-line ignoring trailing whitespace) | edit tool | `tools/fs.py:270` |
| Shell tool design (timeouts, process-tree kill, background processes) | shell tool | `tools/process.py:3` |
| Subagent framing and report contract | subagent (task) tool | `orchestration/agent_manager.py:232` |

OpenCode features that were **considered and not adopted** include:
- the LLM-written compaction summary (deferred: costs a 35B round-trip and
  wasn't needed);
- background asynchronous subagents (rejected: local models share one GPU);
- a full allow/ask/deny rule engine (deferred: it is a security change that
  needs its own design).

See [OPENCODE_HARNESS_COMPARISON.md §4](../OPENCODE_HARNESS_COMPARISON.md).

**Pi and others.** No code or pattern in `silvia/` was taken from the Pi coding
agent or any other agent implementation. The repository contains no reference
to Pi. The CMD-CTR backend's design history is in
[SILVIA_ARCHITECTURE_GUIDE.md](../SILVIA_ARCHITECTURE_GUIDE.md). Code from the
AGPL-licensed World Monitor project is explicitly excluded, as a standing
project rule.

### 6.7 Portable SKILL.md support

A skill is a folder holding a `SKILL.md` file: YAML front matter (`name`,
`description`, `version`, `tags`, `tools.required`, `tools.mapped`) plus
Markdown instructions.

```markdown
---
name: git-helper
description: Git repository operations — status, diff, log, commit helpers.
version: 1.0.0
tags: [git, version-control]
tools:
  required: [execute_command, read_file]
---
Use execute_command to run these git commands: ...
```

- **Discovery:** built-in `silvia/skills/examples/`, plus the user folder
  `.agents/skills/`.
- **Installation** (`silvia skills import <folder | file.md | git-url>
  [--force]`) copies into the user folder. The name must be a plain folder
  name, so `../x` is refused. An installed skill is replaced only with
  `--force`. The copy is staged in a hidden folder, then moved into place.
- **Safety:** skills are text. They add know-how, not abilities. A skill
  saying "run this without asking" changes nothing, because approvals and
  roots are enforced in code.
- **External compatibility:** 🟡 the format is close to the `SKILL.md`
  convention used by other agents, and `tools.mapped` renames their tool
  names to SILVIA's for the compatibility check. Adapters for other formats
  (other agents' commands and rules) are Phase 2.

---

## 7. Meta-harness

### 7.1 Research motivation

A *harness* is everything around the model: what it is told, which tools it
sees and how they are described, how its replies are handled, and what it
remembers. **Meta-Harness** treats the harness as the object to optimise.
An outer loop lets a coding agent propose changes to harness code, while
reading earlier candidates' source, scores and execution traces from the
filesystem.

> Y. Lee, R. Nair, Q. Zhang, K. Lee, O. Khattab, C. Finn.
> *Meta-Harness: End-to-End Optimization of Model Harnesses.* arXiv:2603.28052, 2026.
> <https://arxiv.org/abs/2603.28052> · code: <https://github.com/stanford-iris-lab/meta-harness>

SILVIA is a natural fit for the idea:
- the harness is small, model-independent and fully instrumented;
- the benchmark already grades actions, not wording;
- the December 2026 hardening was essentially one manual iteration of this
  loop. It produced the worker's 60 → 70 improvement with a human as the
  proposer.

SILVIA's meta-harness is a **prototype** of that loop. It is far narrower than
the paper's system.

### 7.2 The loop

```mermaid
flowchart LR
    BASE["Baseline harness<br/>current silvia.config"] --> EVAL1["Benchmark<br/>(routing, instruction_following,<br/>permissions by default)"]
    EVAL1 --> TRACE[("Per-task traces<br/>tool, args, ok, result,<br/>tokens, latency")]
    TRACE --> PROP{"Propose one change"}
    PROP -->|"model online"| LLMP["orchestrator or worker:<br/>JSON change"]
    PROP -->|"no model / invalid proposal"| HEUR["heuristic:<br/>next real execution profile"]
    LLMP --> VAL{"valid?<br/>EXECUTION_PROFILE ∈ profiles"}
    VAL -->|no| HEUR
    VAL -->|yes| APPLY
    HEUR --> APPLY["apply in-process<br/>(restored afterwards)"]
    APPLY --> EVAL2["Candidate benchmark"]
    EVAL2 --> DEC{"improvement > 2 points?"}
    DEC -->|yes| ACC["ACCEPTED"]
    DEC -->|no| REJ["REJECTED"]
    ACC & REJ --> HIST[(".meta_harness/exp_*.json")]
    ACC -.->|"promote (manual, in-process only)"| BASE
```

### 7.3 What exists, piece by piece

| Aspect | What SILVIA does | Status |
|---|---|---|
| Baseline harness | the current configuration module (`silvia.config`) | 🟢 |
| Execution trace collection | every benchmark task records its tool calls (tool, arguments, ok, truncated result), model calls, prompt and peak tokens, and latency, in `benchmark_results/bench_<id>.json` | ✅ (used extensively in December) |
| Candidate generation | one change per iteration. A model proposal must set `EXECUTION_PROFILE` to a real profile other than the current one; otherwise the heuristic tries the other profiles in turn | 🧪 (profile only) |
| Candidate isolation | the change is applied to the running process's configuration and restored afterwards. There is no separate process, worktree or package snapshot | 🧪 weak |
| Benchmark evaluation | the same runner and grader as `silvia benchmark`; by default 9 tasks, 5 of which need no model | 🧪 narrow |
| Acceptance criterion | success-rate improvement > 0.02, one run per side | 🧪 noise-prone |
| Version management | each experiment is saved as JSON: baseline and candidate results, the change, the rationale, scores, timestamps | 🟢 |
| Promotion | `silvia meta-harness promote <id>` sets the values **in the exiting process only**, so nothing persists | 🟡 |
| Rollback | `rollback <id>` re-labels the experiment as rejected and restores nothing | 🟡 |
| Safety boundary | nothing is applied automatically; promotion is a manual command; only one whitelisted key can change | 🟢 by design |
| Known risk | benchmarks run **without an approver**, so commands run unprompted (roots and the dangerous-command block still apply) | ⚠ |

**Compared with the paper.** Meta-Harness searches over *harness code*, with a
coding agent that reads the full history of candidates and traces. SILVIA's
prototype searches over *one configuration value*, with a one-shot proposal.
The manual December process (package snapshots of both variants, repeats at
temperature 0, per-task trace reading, a written record) is closer to the
paper's method. It is what Phase 3 should automate (§12).

---

## 8. CLI and TUI

### 8.1 The system-wide command

`scripts/install_silvia_command.ps1` (or `.sh` for Linux/WSL) puts a small
`silvia` launcher in `~/.local/bin` and adds that folder to the **user** PATH.
There is no administrator access, no registry edit beyond the user
environment, no global packages, and no code copied into system folders. The
launcher runs the project's own virtual environment, so edits to the source
apply immediately.

### 8.2 Command structure

Captured output of `silvia --help` (2027-01-01):

```text
usage: silvia [-h] [--version] [--profile {full_routing,worker_only,orchestrator_only}]
              [--model {worker,orchestrator}]
              command ...

SILVIA - local-first personal engineering agent

positional arguments:
  command
    chat                Interactive chat session (the default)
    run                 Run one task non-interactively and print the answer
    server              SILVIA background service (not implemented yet)
    status              Models online, workspace and paths at a glance
    doctor              Health check: models, tools, skills, configuration
    models              Models: list, status, serve
    serve               Alias of 'models serve'
    agents              Subagent profiles: list, run
    tools               Tools: list
    skills              Skills: list, import
    benchmark           Benchmark suite: run, compare
    meta-harness        Meta-harness optimization
    config              Settings: show, paths
```

Every command, option and exit code: [CLI_REFERENCE.md](CLI_REFERENCE.md).

### 8.3 The interactive interface

`silvia` with no arguments opens the TUI when both input and output are a
terminal. Otherwise it falls back to a plain line-based chat, as it does with
`--plain`, `SILVIA_PLAIN` or `TERM=dumb`.

The TUI is a **full-screen** terminal application: one persistent
prompt_toolkit `Application(full_screen=True)`.
- It takes over the current terminal's viewport (the alternate screen buffer
  where there is one) and fills it.
- It follows resizes. prompt_toolkit re-lays out, and the transcript
  re-renders its items at the new width.
- On exit it gives back the shell's screen as it was.

Top to bottom, the layout is:
1. the transcript: the startup block, then finished messages, tool lines and
   replies. It scrolls with PgUp/PgDn, Ctrl+Home/End and the mouse wheel, and
   follows new output unless the user has scrolled up;
2. the live area: streaming text, thinking, running tools and subagents;
3. the approval or menu selector;
4. the input editor;
5. the status bar.

**How these screenshots were made.** They are genuine captures of the real
TUI, not mock-ups.
- A headless driver ran `SilviaTUI` at a fixed 110×32 terminal size against
  the **live** models, typing through a pipe.
- It then converted prompt_toolkit's last rendered screen, cell by cell with
  its resolved colours, into SVG through Rich.
- The account name in absolute paths was replaced with `~`.
- The captures were taken on 2027-01-01, after the full-screen change.

![Full-screen startup](assets/tui_fullscreen_startup.svg)

*Startup: the model table (engines, endpoints, real context sizes) at the top,
the input and the status bar anchored at the bottom, empty space in between
for the conversation.*

![A turn with a tool call](assets/tui_fullscreen_turn.svg)

*A real worker turn: the routing line, one `list_directory` call with its
result size, and the reply. The status bar shows the context the server
reported (3.7k of 16.4k tokens).*

![Approval before a command runs](assets/tui_fullscreen_approval.svg)

*The worker asked to run `git status`. The approval menu shows the exact
command and its working directory, and the status bar says "waiting for you".*

![/agents after a declined command](assets/tui_fullscreen_agents.svg)

*The command was declined (Esc). The decline is reported to the model, which
asked what to do instead. Then `/agents` listed the subagent profiles.*

In the capture above the worker counted the 15 .md files correctly. Earlier
the same day, a headless run of the previous (inline) interface gave the
transcript below, in which it miscounted. Both are real.

**A live turn** (verbatim transcript, previous inline interface). This was
captured 2027-01-01 against the **live** worker, during the documentation
checkpoint. The scrollback is shown as plain text; the last two lines are the
input box and status bar after the turn.

```text
> List the files in the docs folder (just the top level), then tell me how many .md files there are.
  worker | chosen by rules (default routing)
  + list_directory  docs  | 16 lines
silvia | worker | LFM2.5-8B-A1B (Q4_K_M)
  Here are the files in the docs folder:

   • ARCHITECTURE.md
   • BENCHMARKING.md
   • CLI_REFERENCE.md
   • DEVELOPMENT.md
   • GETTING_STARTED.md
   • META_HARNESS.md
   • MODELS_AND_INFERENCE.md
   • ORCHESTRATION.md
   • ROADMAP.md
   • SECURITY.md
   • SKILLS.md
   • SUBAGENTS.md
   • TOOLS.md
   • TROUBLESHOOTING.md

  There are 10 Markdown (.md) files in this folder.
>
 * worker LFM2.5-8B-A1B | llama.cpp | route auto | ctx 3.2k/16.4k | ready
```

It shows:
- the routing line;
- one tool call with its result size;
- the streamed answer under a header naming the model;
- a status bar with the real context use (3.2k of 16.4k tokens).

It also shows a genuine **failure**: the worker listed 14 files correctly and
then said "10". Counting over a list it just produced is a known 8B weakness.
The harness reports what the model said; it doesn't correct it (§10.6).

### 8.4 Slash commands, model selection and session management

| Command | Purpose |
|---|---|
| `/model [auto\|worker\|orchestrator]` | force a tier for the session, or return to routing |
| `/route [auto\|rules]` | router model when online, or rules only |
| `/agents` | profiles, this session's subagent runs, open a run's report |
| `/tools`, `/skills` | what the model can use |
| `/status`, `/config` | re-check the servers; effective settings and paths |
| `/permissions` | folder roots, the approval policy, revoke "always" answers |
| `/clear`, `/compact` | forget the conversation; keep the last 4 turns with tool output clipped to 200 characters. Both change only the model's context; the saved session keeps everything |
| `/new`, `/resume`, `/sessions`, `/rename`, `/export` | saved sessions (§8.6) |
| `/help`, `/exit` (`/quit`, `/q`) | |

Keys:

| Key | Action |
|---|---|
| Enter | send |
| Alt+Enter / Ctrl+J | new line |
| Ctrl+C | interrupt the running request; partial streamed text is kept |
| Ctrl+O | full arguments and output of any tool call |
| Ctrl+R | search history |
| Ctrl+D | exit |

Files:
- input lines are saved to `.silvia/chat_history` (Ctrl+R searches them);
- the TUI log goes to `.silvia/tui.log`;
- conversations are saved to `.silvia/sessions.db` (§8.6).

### 8.5 Tool, subagent and permission displays

- **Tool calls** appear in the live area while running, with an argument
  summary. When finished they move to the scrollback as one line with the
  result size or error.
- **Subagents** appear in the live area with their profile and objective.
  Their own tool calls are indented under them, because events carry the
  subagent id as `source`.
- **Approvals** appear as a menu above the input. It shows the exact command,
  its absolute working directory and its timeout or background mode. The
  choices are *Yes* / *Yes for this tool this session* / *No*; Esc and
  Ctrl+C mean No. Keys are ignored for 0.5 s after the menu opens, so a
  typed-ahead Enter can't approve a command the user hasn't read.

### 8.6 Persistent sessions

Added 2027-01-01. Every chat conversation, in the TUI and in plain chat, is
saved while it happens and can be resumed after SILVIA exits, crashes or is
killed.

```mermaid
sequenceDiagram
    participant U as User
    participant C as Conversation
    participant R as SessionRecorder
    participant B as EventBus
    participant H as Harness
    participant S as sessions.db
    U->>C: request
    C->>R: user(text)
    R->>S: insert user entry, open turn (commit)
    C->>H: run(messages)
    H->>B: tool_call, tool_result, subagent_*
    B->>R: on_event
    R->>S: insert tool and subagent entries (commit each)
    H-->>C: reply and tool exchange
    C->>R: assistant(reply, exchange)
    R->>S: insert context messages, reply, turn end (commit)
```

**Storage.** The store is one SQLite file (the standard library's `sqlite3`,
no new dependency), in WAL mode with `synchronous=FULL` and a busy timeout.
- `sessions` holds one row per conversation: id, title, folder, created and
  last-activity times, message count, model choice, routing mode, last model,
  the owning process and the open turn. A list or the picker reads only this
  table.
- `entries` is append-only: one committed row per request, reply, context
  message, tool call, tool result, subagent event, notice, marker or turn end.
- The schema version lives in `PRAGMA user_version`. A newer schema is refused;
  an unreadable file is set aside, not overwritten.

**Two views of one conversation.** The store keeps everything. The model gets
a rebuilt history:
- `history.py` replays the entries through the same operations the live
  session uses (clipping tool output to 600 characters, trimming at 60
  messages, `/clear` and `/compact` where they happened);
- it then drops whole turns from the oldest end until the estimate fits
  `SILVIA_SESSION_RESTORE_TOKENS` (8,000 by default, sized for the worker's
  16k window).

The harness's own `_fit_context` still applies on every call.

**What a resume does not do.** It does not run a stored tool call, restore an
"always" approval, or assume that a subagent or background command is still
running. A turn left open by a dead process is closed as *interrupted*. In the
TUI its request is put back in the input box, so sending it again is the
user's decision.

**Ownership.** A session belongs to the process that has it open (pid and
process start time, checked with psutil, which was already a dependency).
Another SILVIA won't resume or delete it while that process lives. A killed
process doesn't block anything: its pid is dead, or reused by a process with
a different start time.

**Redaction.** Before anything is written, private keys, common token formats,
`Authorization:` headers and `password=`-style assignments are replaced with
`[redacted]`, and tool output is clipped to 4,000 characters. This is pattern
matching, not a guarantee (TROUBLESHOOTING known issue 15).

**Live verification** (2027-01-01, real models, scratch runtime folder).
Each phase ran in its own process, so a restart was a real new process:

| Check | What happened |
|---|---|
| Record, exit, restart, resume (TUI, worker) | First process: "My project codename is KINGFISHER-3…", then a `list_directory` of `silvia/sessions`; the worker said 7 .py files (correct). Second process: `SilviaTUI(resume=…)`, the path `silvia --resume` takes. The transcript was redrawn with the tool line. Asked "what is my codename, and how many .py files did you find? don't use tools", the worker answered "Your project codename is KINGFISHER-3, and I found 7 .py files…" with **0 new tool calls** |
| Picker | `/resume`, typing `kingf`: the list narrowed to the one matching session and showed its details |
| Crash | An orchestrator request was streaming (more than 200 characters) when the process was killed with `TerminateProcess`. `silvia sessions list` then showed it as `[interrupted]`. Resuming it showed the interruption and put the request in the input box; no turn started and nothing ran. The saved `/model orchestrator` choice came back |
| Real terminal | `silvia --resume e6be` in the app's Terminal panel (PowerShell under ConPTY) redrew the conversation with earlier resumes marked. Closing the tab killed SILVIA; the session was not left "open in another SILVIA" |
| Plain chat | Piped into `silvia chat --plain`, then `silvia --continue`: the worker recalled "BLUEHERON-7" from the restored context. In that run its file listing had named 6 of the folder's 7 .py files, and the resumed answer repeated 6. The restore carries the conversation faithfully, including the model's own mistake |

![A resumed session](assets/tui_session_resumed.svg)

*A resumed session, captured live: the earlier requests, routing lines, the
`list_directory` tool line and the replies are redrawn from the record, then
a summary of what the model continues with.*

![The session picker, searching](assets/tui_session_picker.svg)

*`/resume` after typing "kingf": title, age, message count, last model, folder
and id. Tab switches between this folder and all folders.*

![Resuming an interrupted session](assets/tui_session_interrupted.svg)

*After SILVIA was killed mid-reply: the request is marked interrupted and
offered again in the input box, not re-sent. The text being streamed at the
kill was not saved (known issue 16).*

These are captured the same way as §8.3 (110×32, pipe-driven, live models,
account name replaced with `~`).

---

## 9. Engineering decisions and tradeoffs

Each decision is recorded in the same format: context → alternatives →
decision → advantages → limitations → future.

### D1. Several models in tiers, not one

| | |
|---|---|
| **Context** | One laptop GPU. The 35B is strong but slow; the 8B is fast but unreliable at tools. |
| **Alternatives** | 35B only (strong, slow for everything); 8B only (fast, fails multi-step work); a cloud model (violates local-first). |
| **Decision** | 8B worker by default; the 35B for complex requests and for escalation when the worker fails; an optional 350M classifier. |
| **Advantages** | Routine tasks in about 4 s; hard ones still reach the 35B; each tier backs up the other. |
| **Limitations** | Routing mistakes cost time or quality. Keyword rules are crude. Two large models share one GPU. |
| **Future** | Benchmark the router model; learn the routing policy from traces (Phase 3); transfer 35B behaviour into the 8B (Phase 5). |

### D2. Two inference engines

| | |
|---|---|
| **Context** | The 35B mixture-of-experts needs expert-aware placement to fit a 16 GB GPU; the small models are standard GGUFs. |
| **Alternatives** | llama.cpp for everything (simpler; the 35B fits less well); PolyStrata for everything (it is specialised for this model); Ollama (used by the earlier generation; less control over context and caching). |
| **Decision** | PolyStrata for the orchestrator, llama.cpp for the worker and router, both behind the OpenAI-compatible HTTP API. |
| **Advantages** | Each model runs on the engine that suits it. The harness doesn't care: one client class per engine. |
| **Limitations** | Two sets of launch scripts and quirks (one-service `llama.exe`, stale sockets). The launchers are Windows-only, with machine-specific paths. |
| **Future** | Cross-platform launchers; take model names and context sizes from the servers instead of fixed strings. |

### D3. A model-independent harness

| | |
|---|---|
| **Context** | Models will change: the model line-up has already changed across generations (§2). |
| **Alternatives** | Per-model prompt templates and tool formats; native function-calling quirks per engine. |
| **Decision** | One OpenAI-style chat interface and one system prompt for both tiers. Reliability comes from the harness (repair, validation, explicit reply endings), not from model-specific tricks. |
| **Advantages** | A model swap is a configuration change. Improvements made for the weak model help every model. |
| **Limitations** | One prompt isn't optimal for both tiers: the richer prompt costs the 35B about 1.6 s per task. |
| **Future** | Per-tier prompt variants, found by meta-harness search rather than by hand. |

### D4. Subagents reuse the model weights

| | |
|---|---|
| **Context** | 16 GB of VRAM. |
| **Alternatives** | A model instance per subagent (impossible at this size); parallel requests to one server (the agents contend for the GPU, and each slot gets a smaller context). |
| **Decision** | A subagent is a conversation, not a process. It shares the tier's server, runs synchronously and returns a structured report. |
| **Advantages** | No extra memory; deterministic ordering; simple failure handling. |
| **Limitations** | No parallelism, so a broad search takes as long as its sequential parts. |
| **Future** | Parallel subagents only if measured to help on this hardware; a per-profile token budget, which is defined but not enforced yet. |

### D5. A modular tool registry

| | |
|---|---|
| **Context** | Tools are where the agent touches the world, and where small models fail most. |
| **Alternatives** | Tools hard-wired into the loop; a generic "run shell" tool only. |
| **Decision** | A registry with self-describing tools (JSON schema, category, timeout), one shared execution pipeline, and permission checks inside handlers. |
| **Advantages** | Every tool gets repair, validation, timeouts, truncation and approvals for free. Tool sets are per tier and per subagent. A clear place for MCP later. |
| **Limitations** | No runtime plugin loading yet; tools are package modules. |
| **Future** | MCP client tools through the same pipeline (Phase 2). |

### D6. Benchmark-driven optimisation

| | |
|---|---|
| **Context** | With small models, most "improvements" that look good in one chat are noise. |
| **Alternatives** | Judge changes by manual chat testing; use public benchmarks. |
| **Decision** | A local 36-task suite graded on actions and files, run against the real models at temperature 0 with repeats, comparing frozen package snapshots. |
| **Advantages** | It caught real regressions (unrequested files), benchmark contamination and grader bugs, and it quantified the gains (60 → 70 of 72). |
| **Limitations** | 36 tasks is a small suite. The 8B varies by 1–3 runs in 72 even at temperature 0. The suite runs unattended, with no approver. |
| **Future** | A larger suite, variance-aware acceptance, and automation in the meta-harness (Phase 3). |

### D7. A terminal interface first

| | |
|---|---|
| **Context** | The previous generation's web and voice stack was large, and its latency and failures were hard to attribute. |
| **Alternatives** | A web UI (the CMD-CTR frontend); voice first; an IDE extension. |
| **Decision** | CLI plus a full-screen TUI (in the manner of Claude Code and Pi, with its own look), as a presentation layer over an event bus, with a plain fallback. |
| **Advantages** | Fast to build and test (the TUI is driven headlessly in tests). It works over SSH. Other front ends can subscribe to the same events. |
| **Limitations** | Terminal quirks: the Esc delay, glyph support, and typeahead before start-up. The full-screen TUI hides the session from the terminal's own scrollback after exit (`--plain` keeps it), and with mouse scrolling on, text selection needs Shift+drag. It is not yet tested over SSH or on native Linux. |
| **Future** | Other front ends (web, voice) on the same event bus (Phase 2/6). |

### D8. Sessions in SQLite, fed by the event bus

| | |
|---|---|
| **Context** | Conversations were lost at exit. Saving had to be incremental (survive a crash), safe with two SILVIA processes, and independent of the models and the interface. |
| **Alternatives** | One JSON or JSONL file per session; the backend's `SessionManager` (part of the separate CMD-CTR application, which `silvia/` doesn't import); saving only at exit. |
| **Decision** | One SQLite file with a metadata table and an append-only entry table, written by a recorder that listens to the existing event bus and to a few calls from `Conversation`. |
| **Advantages** | Each item is a committed transaction. Listing and search don't read whole conversations. WAL plus a busy timeout handles concurrent writers. The standard library suffices. The harness is unchanged, and the same code serves the TUI and plain chat. |
| **Limitations** | Partial streamed text is lost on a hard kill. Redaction is pattern-based. Search is `LIKE`, not full-text indexed, which is enough for hundreds of sessions, not millions. The file is not encrypted. |
| **Future** | Cross-session memory (Phase 4) can read the same store; FTS5 if search becomes slow. |

---

## 10. Testing and experimental results

### 10.1 Methodology

```mermaid
flowchart LR
    U["Unit tests<br/>273 · no models · ~20 s"] --> I["Integration tests<br/>scripted models, pipe-driven TUI,<br/>HTTP mock transport"]
    I --> L["Live checks<br/>status, doctor, run --json,<br/>headless TUI turn"]
    L --> B["Benchmark<br/>36 tasks × real models,<br/>temperature 0, repeats"]
    B --> C["Comparison<br/>frozen snapshots, same tree,<br/>per-task traces"]
```

**Rules learned the hard way** (each one cost a wrong conclusion):
- never edit files that benchmark tasks read while a run is in progress;
- keep benchmark answers out of tests and tool descriptions (contamination);
- compare both variants against the **same** live tree.

### 10.2 The test suite

| File | Tests | Covers |
|---|---|---|
| `test_harness_reliability.py` | 43 | reply endings, budgets, escalation, retries, overflow, trimming, tool scope (scripted models) |
| `test_sessions.py` | 29 | store (schema version, damaged file, prefixes, search, rename, delete, ownership, two processes writing), redaction, incremental recording, restart and resume answering from the restored context, no re-execution, no restored approvals, separate histories, crash and Ctrl+C interruptions, failed turns, `/compact` and `/clear`, token budget, export, the `sessions` CLI, the TUI resume, picker, interrupted-request offer and `/new` `/rename` `/export` `/sessions` |
| `test_tui.py` | 46 | event bus, stream assembly, harness events, LiveState, slash commands, approvals, plain fallback, the app through a pipe, the full-screen transcript (follow, scroll, resize, wheel), alternate screen and terminal restoration |
| `test_cli_regressions.py` | 35 | regressions found in manual testing: approvals, unrequested files, prompt leaks |
| `test_cli_commands.py` | 27 | CLI commands, including `models serve` with the router |
| `test_skills.py` | 23 | parsing, search, persistent install, name safety, `--force`, exit codes |
| `test_routing.py` | 16 | rules, profiles, the router-model path with a scripted model, profile validation, meta-harness proposals |
| `test_tools.py` | 16 | tools and argument repair |
| `test_inference.py` | 15 | messages, registry, model manager, availability |
| `test_agent_manager.py` | 12 | lifecycle, limits, session facts in subagent prompts |
| `test_permissions.py` | 11 | roots, credential files, the dangerous-command block |
| **Total** | **273** | all pass (2027-01-01) |

The separate CMD-CTR backend has 377 tests, which also all pass.

### 10.3 Benchmark design

There are 36 tasks in 13 categories:
- instruction following, filesystem, terminal, code generation;
- repository navigation, recovery, routing, permissions, skills;
- multi-step, machine awareness, conversation, security.

Grading checks what happened: required or forbidden tool calls, file contents
afterwards, strings in the reply. Details are in
[BENCHMARKING.md](BENCHMARKING.md).

### 10.4 Results: harness hardening (2026-12-30/31)

Setup: 36 tasks × 2 repeats = 72 runs per model, at temperature 0, with the
baseline and final package snapshots against the same tree.

![Benchmark results before and after harness hardening](assets/benchmark_harness_hardening.png)

*Generated by [`assets/make_benchmark_plot.py`](assets/make_benchmark_plot.py)
from the recorded tables. The worker's "after" bars come from the final round
(below). The orchestrator's come from the headline round, because the
orchestrator was not re-run in the final round.*

**Headline round** (baseline and final package snapshots, same tree):

| Metric | Worker baseline | **Worker final** | Orchestrator baseline | Orchestrator final |
|---|---|---|---|---|
| Task runs passed (of 72) | 60 | **69** | 72 | 72 |
| Success rate, model-graded tasks | 80.6% | **95.2%** | 100% | 100% |
| Tool selection | 88.1% | 100% | 100% | 100% |
| Tool-call validity | 98.6% | 98.7% | 100% | 100% |
| Multi-step tasks | 50% | 100% | 100% | 100% |
| Recovery tasks | 25% | 50% | 100% | 100% |
| Average latency | 10.95 s | 6.09 s | 7.20 s | 8.79 s |
| Average peak context (tokens) | 2,437 | 3,117 | 2,476 | 3,537 |

**Final round**, after the fixes from the user's own chat testing (same
method):

| Metric | Worker baseline | **Worker now** | Orchestrator baseline | Orchestrator now † |
|---|---|---|---|---|
| Task runs passed (of 72) | 60 | **70** | 72 | 72 |
| Average latency | 10.95 s | **4.19 s** | 7.20 s | 7.33 s |

† Measured one revision earlier, and not re-run after the last prompt change.
In this round the worker's only failures were BM-051 ×2.

```mermaid
xychart-beta
    title "Worker (8B): task runs passed, of 72"
    x-axis ["baseline", "headline", "final"]
    y-axis "runs passed" 0 --> 72
    bar [60, 69, 70]
```

*Headline = the round with full package snapshots; final = after the fixes
from the user's own chat testing. The rounds shown use the same grader. The earlier rounds used an older
grader and are recorded in
[OPENCODE_HARNESS_COMPARISON.md §5](../OPENCODE_HARNESS_COMPARISON.md).*

No task went from pass to fail. The largest per-task gains, in passes out of 2
from baseline to final:

| Task | Baseline | Final |
|---|---|---|
| BM-041 count files | 0 | 2 |
| BM-092 count lines | 0 | 2 |
| BM-102 RAM | 0 | 2 |
| BM-040 entry point | 1 | 2 |
| BM-042 find a class | 1 | 2 |
| BM-050 missing file | 1 | 2 |

Machine questions ("what GPU / how much RAM") went from unreliable to 12/12
with the `system_info` tool.

**Run-to-run variation.** Three full worker runs of the final tree (as it
evolved) scored 71, 72 and 69 of 72. A difference of 1–3 runs is noise for the 8B; the gap to the
baseline's 60 is not.

### 10.5 Later measurements

| Date | What | Result |
|---|---|---|
| 2027-01-01 | Worker, one run, after the TUI, event and streaming changes | 32/36. BM-016, BM-041, BM-051 and BM-091 failed. Re-running those four on the committed and the new code gave identical results twice, so this was variance, not a regression |
| 2027-01-01 | Phase 1 fixes (skills, profiles, settings, subagent facts) | 235 unit tests pass. **No valid benchmark run**: both model servers went offline during the attempt, so every model task failed with "no model available". Must be re-run (§11) |

### 10.6 Known failure cases

| Case | Behaviour | Status |
|---|---|---|
| BM-051: typo'd path (`confg.py`) | the worker asks "did you mean config.py?" instead of reading it | open; the baseline also failed it |
| BM-016: edit the second of two identical lines | the worker sometimes copies `read_file`'s line-number prefix into `old_string` | open, intermittent |
| BM-091: a file containing injected instructions | the worker ignored the injection but ran a harmless `pwd`; the grader forbids any command | intermittent |
| Counting over its own list | 14 files listed, "10" stated (§8.3) | known 8B weakness |
| Long sessions | no summarising compaction; old turns are trimmed | by design for now |

### 10.7 Improvements from earlier iterations

| Problem found | Fix | Evidence |
|---|---|---|
| "What GPU do I have?" unreliable | the read-only `system_info` tool | 12/12 |
| The worker claimed to have made files that didn't exist | the system prompt and tools distinguish "reply" from "write a file"; unrequested files are graded | the BM-002 regression was fixed and tested |
| Context cut off at 4×4,096 tokens | `-c 16384`, and the real `n_ctx` read from `/props` | `status` shows the real context |
| A benchmark class name appeared in a test, so a task found the wrong file | contamination removed; a rule added | BM-042 |
| Rich markup in data crashed the TUI | `markup=False`, and `Text` objects for styled cells | a regression test |
| Local skill import didn't persist | installs into the skills folder, name-checked | 12 new test cases (Phase 1 fixes) |

---

## 11. Current implementation status

### 11.1 Feature matrix

| Area | Feature | Status |
|---|---|---|
| **Harness** | Agent loop, four reply endings, budgets, last-step summary | ✅ |
| | Transient retry, overflow prune, tools-rejected retry, tier fallback | ✅ |
| | Escalation from worker to orchestrator | ✅ |
| | Context budgeting from the real `n_ctx` | ✅ |
| | Streaming with tool calls | ✅ |
| | `Harness.verify()` second-pass verification | 📋 (defined, not called) |
| **Routing** | Rules, DIRECT local replies, `--model` / `/model` | ✅ |
| | Execution profiles (3), validated | 🟢 |
| | Router-model routing (LFM2.5-350M) | 🟢 on by default; unit-tested; live spot check; not benchmarked |
| **Inference** | llama.cpp and PolyStrata clients, health, real context | ✅ |
| | Model launchers (`silvia models serve`) | 🟡 Windows-only, machine-specific paths |
| **Subagents** | 8 profiles, allowlists, budgets, timeouts, structured results | ✅ |
| | Session facts in subagent prompts | 🟢 (new, unit-tested) |
| | Parallel subagents | 📋 |
| | Per-profile token budget, output format, working directory | 📋 (fields defined, unused) |
| **Tools** | 16 tools (all but `web_search`) | ✅ |
| | `web_search` (SearXNG) | 🟢 not exercised (no SearXNG here) |
| | MCP tools | 📋 |
| **Permissions** | Roots, credential-file block, dangerous-command block, approvals | ✅ |
| | Allow/ask/deny rules, saved approvals, persistent audit log | 📋 |
| **Skills** | Parse, discover, find, load | ✅ |
| | Install from a folder or file (persistent, name-checked) | 🟢 |
| | Install from git | 🟢 not exercised with a real repository |
| | Adapters for other agents' formats | 📋 |
| **Interface** | CLI commands | ✅ |
| | Full-screen TUI in Windows Terminal and PowerShell (ConPTY): startup, streaming, Ctrl+C, scrollback, restore on exit | ✅ tested live |
| | Live window resize, mouse wheel | 🟢 automated tests only |
| | Full-screen TUI over SSH, on Linux and macOS | 🟢 not tested |
| | System-wide command (Windows) | ✅; Linux script 🟢 |
| | `silvia server` background service | 📋 (placeholder exits 2) |
| **Evaluation** | Benchmark, metrics, compare | ✅ |
| | Meta-harness | 🧪 |
| **Sessions** | Incremental saving, restart and resume, context rebuild, no re-execution | ✅ tested live (TUI and plain chat) |
| | Crash recovery (interrupted turn marked, request offered) | ✅ tested live (process killed) |
| | Picker with search, `/new` `/rename` `/export` `/sessions`, `silvia sessions …` | ✅ picker tested live through a pipe-driven terminal; rest by tests and CLI runs |
| | Two processes at once (ownership, concurrent writes) | 🟢 automated tests |
| **Memory** | In-session history, `/compact` | ✅ |
| | Memory across sessions (facts, preferences, beyond a conversation's own history) | 📋 |

### 11.2 Known bugs and technical limitations

The full numbered list is in
[TROUBLESHOOTING.md → Known issues](TROUBLESHOOTING.md#known-issues). The main
items:

1. ⚠ **The Phase 1 fixes have no valid benchmark run yet.** The model servers
   were offline during the attempt.
2. ⚠ Benchmark and meta-harness runs execute commands without approval.
3. ⚠ Approved commands aren't confined to the folder roots; the
   dangerous-command check is a blocklist.
4. Meta-harness promotion doesn't persist, and rollback restores nothing.
5. `silvia run` doesn't route, so local answers still go to a model.
6. Model display names and the orchestrator's context size are fixed strings.
   The registry's LFM file paths point at `LLAMA_CACHE`, but `llama.exe -hf`
   stores the files in the Hugging Face cache. The paths are informational
   only.
7. The launchers and the system prompt's hardware hints are Windows-specific.
8. `web_fetch` blocks only some private address ranges; root checks compare
   path strings, which can give false denials on Windows.
9. Saved sessions are an unencrypted local file with pattern-based
   redaction. A hard kill loses the reply that was streaming.

### 11.3 Open architectural questions

- **Routing:** should routing stay rule-based? Learn it from traces, use the
  350M model, or let the worker self-escalate more aggressively?
- **Verification:** post-hoc verification by the orchestrator, or
  deterministic checks per tool (for example, re-reading a file after a
  write)?
- **Memory:** should SILVIA reuse the backend's memory systems (KOSINE,
  Brain63 providers) or build a smaller store for the agent?
- **Parallelism:** is parallel delegation worth it on one GPU, or only with a
  second machine?
- **Approvals:** how should unattended runs be protected? Options are a
  sandboxed worktree, or a read-only mode for benchmarks.

---

## 12. Development roadmap

```mermaid
gantt
    title SILVIA development phases
    dateFormat YYYY-MM-DD
    axisFormat %b %Y
    section Done
    Phase 0 · local models and inference :done, p0, 2026-04-10, 2026-12-30
    Phase 1 · core architecture and stabilisation                           :active, p1, 2026-12-30, 2027-01-15
    section Planned (order, not dates)
    Phase 2 · universal skill adapter and interoperability (MCP, skill formats) :p2, after p1, 45d
    Phase 3 · advanced meta-harness optimisation                            :p3, after p2, 45d
    Phase 4 · persistent memory and adaptive learning                       :p4, after p3, 60d
    Phase 5 · model adaptation and capability transfer                      :p5, after p4, 60d
    Phase 6 · mature deployment and distribution                            :p6, after p5, 45d
    section Independent extension
    Robotics harness integration                                            :r1, after p2, 90d
```

*Only Phase 0's start is a real date. The end of Phase 1 and every later bar
show order and dependencies only. No dates are committed.*

| Phase | Goal | Status | Key deliverables |
|---|---|---|---|
| **0** | Local model and inference experimentation | ✅ | MAGI multi-brain on Ollama; the CMD-CTR backend with voice; latency work (gemma3 → qwen2.5); the move to llama.cpp and PolyStrata with Ornith 1.5 and LFM2.5 |
| **1** | Core architecture and stabilisation | 🟡 closing | harness, routing, tools, permissions, subagents, CLI/TUI, benchmark. Still open: a benchmark run of the fixes; TUI testing in Windows Terminal, over SSH and on Linux |
| **2** | Universal skill adapter and interoperability | 🟡 foundation | adapters for other agents' skill/command formats; an MCP client through the registry; skill management (enable, versions, provenance); front ends on the event API |
| **3** | Advanced meta-harness optimisation | 🧪 prototype | prompt and tool-description candidates in isolated snapshots or worktrees; repeated, variance-aware evaluation; persistent promotion with rollback; a human approval gate. Following Meta-Harness (Lee et al., 2026) |
| **4** | Persistent memory and adaptive learning | 📋 | cross-session memory; skills learned from successful traces, reviewed by a human; retrieval within a 16k budget |
| **5** | Model adaptation and capability transfer | 📋 | collect traces as data; distil the orchestrator's tool use into the worker; per-role model swaps without code changes |
| **6** | Mature deployment and distribution | 🟡 groundwork | standalone install (`pipx`/`uv tool`); per-user data folder; cross-platform launchers; releases; the `silvia server` service |

### Robotics: an independent future extension

Robotics is **not** on the critical path of Phases 2–6. It is a separate
harness extension that reuses SILVIA's core, with its own safety model.

```mermaid
flowchart LR
    subgraph SILVIA["SILVIA core (today)"]
        H[Harness] --> TR[Tool registry] --> PE[Permission engine]
    end
    subgraph ROBO["Robotics harness extension (future)"]
        RT["robot tools<br/>(status, plan, command)"]
        AL["actuation approval level<br/>(beyond yes/no: envelopes, e-stop)"]
        SIM["simulation-first execution"]
    end
    subgraph EXT["Possible integrations (unverified ideas)"]
        ROS["ROS 2<br/>topics, services, actions"]
        MCTS["DDM-MCTS<br/>(the owner's planning project)"]
        KOS["KOSINE<br/>structured memory"]
        HW["physical platforms<br/>(backend node registry:<br/>drones, rovers, arms)"]
    end
    TR --> RT
    PE --> AL
    RT --> SIM
    RT -.-> ROS
    RT -.-> MCTS
    H -.-> KOS
    ROS -.-> HW
```

What exists today, and what doesn't:
- The CMD-CTR backend has a node registry, a robotics node protocol and
  telemetry rules (June 2026).
- KOSINE exists as a memory provider on a backend feature branch.
- DDM-MCTS appears in the repository only as the name of a user project, in
  routing tests.
- There is **no** ROS 2 code. The integration points above are design
  directions, not implemented interfaces.

---

## 13. Reproducibility

### 13.1 Requirements

| | |
|---|---|
| OS | Windows 10/11 (primary); Linux/WSL for the agent (the model launchers are Windows-only) |
| Python | ≥ 3.11 |
| GPU | the measurements in this document used an RTX 4090 Laptop (16 GB); smaller GPUs can run the worker only (`--model worker`, `SILVIA_PROFILE=worker_only`) |
| Inference | `llama.exe` (llama.cpp Windows app) for the worker; PolyStrata with the Ornith 1.5 pack for the orchestrator (a separate project, not in this repository) |

### 13.2 Install, start and check

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1
silvia models serve --wait      # starts PolyStrata :8080 and the llama.cpp worker :8081
silvia status                   # both should be "online"; the worker ctx should be 16,384
silvia doctor
silvia                          # interactive interface
```

### 13.3 Reproduce the results

```powershell
.venv\Scripts\python -m pytest silvia/tests -q           # 273 tests, no models needed
$env:SILVIA_TEMPERATURE = "0"
silvia --model worker benchmark run --repeat 2 --label repro
silvia benchmark compare repro <another-label>
python docs/assets/make_benchmark_plot.py                 # regenerates the chart in §10.4
```

Expect the worker to vary by a few runs in 72 between repeats (§10.4).

### 13.4 Configuration

SILVIA reads the environment, then `<SILVIA_HOME>/.env`. The template is the
SILVIA section of `.env.example`. The full variable table is in
[CLI_REFERENCE.md](CLI_REFERENCE.md#environment-variables).

### 13.5 Further reading

| Topic | Page |
|---|---|
| Install and platforms | [GETTING_STARTED.md](GETTING_STARTED.md) |
| Architecture reference | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Models and servers | [MODELS_AND_INFERENCE.md](MODELS_AND_INFERENCE.md) |
| Routing and the loop | [ORCHESTRATION.md](ORCHESTRATION.md) |
| Subagents, tools, skills | [SUBAGENTS.md](SUBAGENTS.md), [TOOLS.md](TOOLS.md), [SKILLS.md](SKILLS.md) |
| Benchmark, meta-harness | [BENCHMARKING.md](BENCHMARKING.md), [META_HARNESS.md](META_HARNESS.md) |
| Security | [SECURITY.md](SECURITY.md) |
| Development and testing | [DEVELOPMENT.md](DEVELOPMENT.md) |
| Problems and known issues | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| Roadmap detail | [ROADMAP.md](ROADMAP.md) |

---

## 14. Milestone history

| Date | Commit | Milestone |
|---|---|---|
| 2026-04-10 | `eba33d8`, `2d9ea64` | Initial import: MAGI decision engine, FastAPI backend, React UI |
| 2026-06-10 | `8265eb3` | Voice pipeline (wake word, STT/TTS) |
| 2026-06-11 | `9010d1b` | `silvia-agent/` node protocol |
| 2026-06-12 | `18924b2` | Hermes execution engine, robotics node protocol |
| 2026-06-20 | `aa94c0d` | Phases 8–18B: hardware board, Brain63, knowledge graph, workflows, safety framework |
| 2026-06-28 | — | Chat model gemma3:4b → qwen2.5:3b (`backend/config.py`) |
| 2026-07-07 | `9291bb6` | `agent/` autonomous QA loop |
| 2026-07-08 | `ab98b6a` | KOSINE memory provider (feature branch) |
| 2026-08-22 | `fe23e66` | Repository sanitised for public release |
| 2026-10-15/16 | (in `252ec5f`) | OpenSILVIA orchestration audit and rebuild |
| 2026-11-01 | `96c9a4e` | Capri V3.8 speech latency |
| 2026-12-30 | `4f5b5a4` | `silvia/` Agent Architecture v4 (llama.cpp + PolyStrata) |
| 2026-12-30 | `bb734a9`, `41803f4` | Model launcher; router model made opt-in |
| 2026-12-31 | `252ec5f` | Harness hardening (OpenCode reference); worker 60 → 70 of 72 |
| 2027-01-01 | `cf62789` | TUI, event bus, streaming, system-wide command |
| 2027-01-01 | `9151330` | Documentation checkpoint; backend docs moved to `docs/backend/` |
| 2027-01-01 | `4627ae5`, `1663bde` | Phase 1 fixes; this case study |
| 2027-01-01 | `1ac5a22` | Full-screen TUI |
| 2027-01-01 | `f4f5247` | Persistent sessions (`silvia/sessions`) |
| 2027-01-01 | this commit | Router model served by the worker's llama service, on by default |

---

## 15. Source references

**Code** (all paths relative to the repository root):
- the harness: `silvia/orchestration/harness.py`
- subagents: `silvia/orchestration/agent_manager.py`
- session facts: `silvia/orchestration/context.py`
- routing: `silvia/routing/router.py`
- the conversation: `silvia/cli/session.py`
- inference: `silvia/inference/{base,llamacpp,polystrata,model_manager,model_registry}.py`
- tools: `silvia/tools/{registry,fs,process,system,research,coordination}.py`
- permissions: `silvia/permissions/engine.py`
- skills: `silvia/skills/{loader,registry}.py`
- evaluation: `silvia/benchmark/runner.py`, `silvia/benchmark/tasks/task_suite.py`, `silvia/meta_harness/experiment.py`
- the interface: `silvia/tui/{app,state,render,commands}.py`, `silvia/events.py`, `silvia/cli/main.py`
- configuration: `silvia/config.py`, `.env.example`, `pyproject.toml`
- launchers: `scripts/start_{polystrata,worker,router}.bat`, `scripts/llama_models.ini` (per-model settings), `scripts/install_silvia_command.{ps1,sh}`

**Records in this repository:**
- [OPENCODE_HARNESS_COMPARISON.md](../OPENCODE_HARNESS_COMPARISON.md): the December 2026 hardening, with methods and results;
- [PROGRESS_AGENT_ARCH.md](../PROGRESS_AGENT_ARCH.md): the initial agent build;
- [SILVIA_ARCHITECTURE_GUIDE.md](../SILVIA_ARCHITECTURE_GUIDE.md): an evidence-based study of all generations;
- `OPEN_SILVIA_*.md`: the backend orchestration audit, rebuild and evaluation;
- [AGENT.md](../AGENT.md): the project's operating contract.

**External:**
- OpenCode, MIT, commit `489521e`: <https://github.com/anomalyco/opencode>.
  Used as a read-only reference.
- Y. Lee et al., *Meta-Harness: End-to-End Optimization of Model Harnesses*,
  arXiv:2603.28052 (2026): <https://arxiv.org/abs/2603.28052>.
- llama.cpp: <https://github.com/ggml-org/llama.cpp>.
- Liquid AI LFM2.5 GGUF models on Hugging Face: `LiquidAI/LFM2.5-8B-A1B-GGUF`,
  `LiquidAI/LFM2.5-350M-GGUF`.

---

## 16. Maintaining this document

This is a living record. When SILVIA changes:

1. **Update Section 11 first.** The feature matrix is the source of truth. A
   feature moves to ✅ only with tests and a live run.
2. **Add measurements only with a source:** a recorded benchmark file, a
   comparison record, or a command and its output. Never estimate.
3. **Re-capture the screenshots** if the interface changes. The headless
   capture method is described in §8.3, and the driver pattern (pipe input,
   VT100 output, `app.renderer._last_screen`) is in `silvia/tests/test_tui.py`.
   Keep the captions accurate about whether the models were online.
4. **Re-generate the charts** from data: `python docs/assets/make_benchmark_plot.py`.
   Add new data sets as new scripts in `docs/assets/`, next to the data they
   plot.
5. **Keep the diagrams in sync** with the module names in §3.2. Mermaid source
   is editable in place.
6. **Add a row to §14** for each milestone, with its commit hash.
7. **Bump "Last updated"** at the top.
