# SILVIA agent: architecture

This describes the **SILVIA agent** in `silvia/` (branch `next/agent-architecture`)
as the code stands at this checkpoint. The older CMD-CTR web/voice system in
`backend/` and `frontend/` is a separate application. It shares the
repository but none of this code (see [backend/README.md](backend/README.md)).

Status labels used across these docs:
- **Working:** implemented, covered by tests, and used live.
- **Partial:** implemented with known gaps.
- **Unverified:** implemented but not exercised against real models or systems.
- **Planned:** not implemented.

## 1. What SILVIA is

SILVIA is a local-first engineering agent: a command-line and terminal-UI
program that answers questions and carries out tasks on your computer with
local language models. It works on files, runs commands and delegates to
subagents. The models run in separate inference servers on the same machine.
SILVIA talks to them over HTTP and never runs model code itself.

```mermaid
flowchart LR
    U[You] -->|terminal| FE["Front ends<br/>TUI · plain chat · silvia run"]
    FE --> CONV[Conversation<br/>routing + history]
    CONV --> R[Router<br/>rules / LFM2.5-350M]
    CONV --> H[Harness<br/>agent loop]
    H --> MM[Model manager]
    MM -->|HTTP /v1| W["Worker<br/>LFM2.5-8B-A1B<br/>llama.cpp :8081"]
    MM -->|HTTP /v1| O["Orchestrator<br/>Ornith 1.5 35B-A3B<br/>PolyStrata :8080"]
    MM -->|HTTP /v1| RT["Router model<br/>LFM2.5-350M<br/>same llama.cpp service :8081"]
    H --> PE[Permission engine]
    PE --> TR[Tool registry<br/>17 tools]
    TR --> SK[Skill registry]
    TR --> AM[Agent manager<br/>8 subagent profiles]
    AM --> H
    H -. events .-> BUS[(Event bus)]
    BUS -.-> FE
```

## 2. Components

| Layer | Package | Responsibility | Status |
|---|---|---|---|
| Front ends | `silvia/cli/`, `silvia/tui/` | Argument parsing, the plain REPL, the interactive TUI, one-shot `run` | Working |
| Conversation | `silvia/cli/session.py` (`Conversation`) | Routing a message, local replies, history, compaction | Working |
| Routing | `silvia/routing/router.py` | Classify a request: DIRECT, WORKER, ORCHESTRATOR | Working (rules); working, spot-checked, not benchmarked (router model) |
| Harness | `silvia/orchestration/harness.py` | The agent loop: model calls, tool execution, retries, escalation, context budget | Working |
| Tasks | `silvia/orchestration/task.py` | Task state, tool-call records, subagent configuration | Working |
| Subagents | `silvia/orchestration/agent_manager.py` | Profiles, spawn, run, limits, results | Working |
| Inference | `silvia/inference/` | Model registry, clients for llama.cpp and PolyStrata, streaming | Working |
| Tools | `silvia/tools/` | 17 tools in 7 categories, argument repair, output limits | Working |
| Permissions | `silvia/permissions/engine.py` | Folder roots, dangerous-command block, approvals, audit list | Working |
| Skills | `silvia/skills/` | SKILL.md loading, search, import | Partial |
| Events | `silvia/events.py` | In-process publish/subscribe of runtime events | Working |
| Sessions | `silvia/sessions/` | Saving chat conversations as they happen (SQLite), resume, search, export, redaction | Working |
| Benchmark | `silvia/benchmark/` | 36 graded tasks, metrics, result files, comparison | Working |
| Meta-harness | `silvia/meta_harness/` | Benchmark-driven configuration experiments | Partial (prototype) |
| Config | `silvia/config.py` | Every setting, from environment variables and `.env` | Working |

## 3. A request, end to end

```mermaid
sequenceDiagram
    participant U as User
    participant F as Front end (TUI / chat)
    participant C as Conversation
    participant R as Router
    participant H as Harness
    participant M as Model server
    participant P as Permission engine
    participant T as Tool

    U->>F: message
    F->>C: respond(text)
    C->>R: route(text)
    R-->>C: DIRECT / WORKER / ORCHESTRATOR
    alt DIRECT (greeting, time, date, thanks)
        C-->>F: local reply (no model call)
    else model task
        C->>H: run(task, system prompt + history + message)
        loop until a text answer (max 15 iterations)
            H->>M: chat(messages, tools)
            M-->>H: text and/or tool calls
            opt tool calls
                H->>P: allowed? approval needed?
                P-->>H: ok / denied / declined
                H->>T: execute(arguments)
                T-->>H: result (truncated for the model)
            end
        end
        H-->>C: final answer
        C->>C: remember (user, tool exchange, answer)
        C-->>F: reply
    end
```

1. **Routing** ([ORCHESTRATION.md](ORCHESTRATION.md)). Deterministic rules
   always run first. Greetings, the time and the date are answered locally.
   Everything else goes to the worker, unless it looks complex or is longer than
   500 characters, in which case it goes to the orchestrator. `--model` or
   `/model` forces a tier. An offline tier falls back to the other.
2. **System prompt.** `build_system_prompt()` (`cli/session.py`) gives the model:
   - the real OS, shell, working directory and date;
   - the folders it may read and write;
   - its tools and the installed skills;
   - which tools ask for approval;
   - rules for honesty and prompt injection.

   The time is left out on purpose: a prompt that changes every minute would
   defeat llama.cpp's prompt cache.
3. **Agent loop** (`Harness._run`). Each model reply ends one of four ways:
   - **tool calls:** execute them and continue;
   - **text:** the final answer;
   - **empty:** nudge for a visible answer, at most twice;
   - **cut off** (`finish_reason=length`): ask it to continue, at most twice.

   On the last iteration tools are switched off and the model is asked for a
   summary, so a long task still ends with an answer.
4. **Tool execution** (`Harness._execute_tool_calls`). Tool calls run **one
   after another**, in the order the model gave them. For each call:
   - a tool not offered to this task is refused, not just hidden;
   - the registry repairs common name and argument mistakes;
   - the permission engine checks it;
   - the result goes back to the model, truncated to `SILVIA_TOOL_RESULT_CHARS`
     (head and tail). The full text is saved under `.silvia/tool-output/`.
5. **Failure handling:**
   - transient server errors are retried;
   - a context overflow prunes old tool output and retries once;
   - a server that rejects tool calling is retried without tools;
   - a model error falls back to the other tier;
   - three failed tool calls among the last five, or the model asking to
     escalate, move a worker task to the orchestrator (**escalation**).
6. **History.** The chat keeps the user message, the tool calls and their
   results (clipped to 600 characters each) and the answer. That way the next
   turn knows what was done. History is trimmed to 60 messages.

## 4. Models and inference

Three model roles are defined in `inference/model_registry.py`. See
[MODELS_AND_INFERENCE.md](MODELS_AND_INFERENCE.md).

| Role | Model | Server | Port | Context |
|---|---|---|---|---|
| orchestrator | Ornith 1.5 35B-A3B (APEX-I-COMPACT GGUF) | PolyStrata | 8080 | 131,072 |
| worker | LFM2.5-8B-A1B Q4_K_M | llama.cpp (`llama.exe`) | 8081 | 16,384 (`CTX_WORKER`) |
| router | LFM2.5-350M Q8_0 | llama.cpp, the worker's service (chosen by model name) | 8081 | 4,096; CPU only |

Both clients speak the OpenAI chat-completions API (`/v1/chat/completions`)
and share one interface (`InferenceClient`: `chat`, `stream_chat`,
`health_check`, `list_models`, `close`). `chat(on_token=...)` streams through
`stream_completion()`. It joins streamed tool-call fragments by index and
returns the same `CompletionResult` as a non-streamed call. So the harness
behaves identically whether the front end streams or not.

## 5. Subagents

The orchestrator (not the worker) is offered the `delegate` tool. Delegating
starts a subagent:
- it uses one of 8 profiles ([SUBAGENTS.md](SUBAGENTS.md));
- it runs its own harness loop with a fresh context, its profile's tool
  allowlist, a tool-call budget and a timeout;
- it reports back in a `<subagent-result>` block.

Subagents cannot delegate further or ask the user anything (`delegate` and
`ask_user` are denied to them). Limits: 8 running at once
(`MAX_ACTIVE_SUBAGENTS`) and a delegation depth of 3.

## 6. Tools, permissions and skills

- **Tools** ([TOOLS.md](TOOLS.md)): 17 in 7 categories:
  - filesystem: read, list, glob, grep, write, edit;
  - process: execute, status, stop;
  - system: `system_info`;
  - research: `web_fetch`, `web_search`;
  - coordination: `ask_user`, `delegate`, `tool_search`;
  - skills: `find_skill`, `load_skill`.

  The tools each model tier is offered come from `ToolRegistry.names_for_role`.
- **Permissions** ([SECURITY.md](SECURITY.md)):
  - the file tools are confined to `FS_READ_ROOTS` / `FS_WRITE_ROOTS`;
  - writes to credential files are refused;
  - recursive deletes, disk formatting and shutdown commands are blocked
    outright;
  - tools in `SILVIA_CONFIRM_TOOLS` (default `execute_command`) need your yes
    whenever an interactive approver is attached.
- **Skills** ([SKILLS.md](SKILLS.md)): `SKILL.md` files (YAML front matter plus
  instructions). They are listed in the system prompt and loaded on demand with
  `load_skill`. A skill is only text for the model: it cannot change tools or
  permissions.

## 7. Front ends: CLI and TUI

```mermaid
flowchart TB
    subgraph core [Core: no UI code]
      H[Harness] -->|emit| B[(EventBus)]
      AM[AgentManager] -->|emit| B
      PE[PermissionEngine] -->|emit| B
      C[Conversation] -->|emit route| B
    end
    B -->|subscribe| LS[tui/state.py LiveState]
    LS --> APP[tui/app.py SilviaTUI]
    APP --> PT[prompt_toolkit full-screen layout<br/>transcript · live area · selector · input · status bar]
    APP --> RICH[Rich rendering → transcript lines]
    PE <-->|set_approver| APP
    C <--> APP
    C <--> PLAIN[cli/session.py ChatSession<br/>plain REPL]
    B -->|subscribe| REC[sessions/recorder.py]
    C -->|request · reply · turn end| REC
    REC --> DB[(sessions.db)]
```

- `silvia/cli/main.py`: the `silvia` command (argparse). It covers every
  subcommand ([CLI_REFERENCE.md](CLI_REFERENCE.md)).
- `Conversation`: shared by both chat front ends. It holds routing, history,
  the model override and compaction.
- **Plain chat** (`ChatSession`): line-based. It is used for pipes,
  `TERM=dumb`, `--plain`, `--stream` and `SILVIA_PLAIN=1`.
- **TUI** (`silvia/tui/`): one persistent prompt_toolkit full-screen
  `Application`.
  - It takes over the terminal's viewport (the alternate screen buffer, where
    the terminal has one) and gives the previous shell screen back on exit.
  - Finished items (startup block, messages, tool lines, replies) go into the
    transcript (`tui/transcript.py`). Each item is rendered by Rich once per
    width and scrolls inside SILVIA. A resize re-renders the items at the new
    width.
  - Below the transcript are the live area, the approval/menu selector, the
    input and the status bar. They are redrawn as events arrive.
  - It is a pure consumer of events. Removing it changes nothing in the core.

**Sessions** (`silvia/sessions/`): the conversation is saved by a
`SessionRecorder`. It is fed from two sides:
- `Conversation` reports requests, replies, the outcome of each turn
  (finished, failed, interrupted), settings changes, `/clear` and `/compact`;
- the event bus supplies everything in between: tool calls and results,
  subagents, routing, notices.

So the harness needed no changes. The store (`store.py`) is a SQLite file
with two tables:
- `sessions`: one row per conversation with its metadata, so listing never
  reads a conversation;
- `entries`: append-only, one committed row per item.

`history.py` rebuilds the model's context from the entries, with the same
trimming the live session uses, and fits it to a token budget. `restore.py`
claims a session and closes a crashed turn as interrupted; it runs nothing.
`tui/replay.py` draws the stored entries as transcript lines. The package
imports no inference client and no interface code. Details in
[CLI_REFERENCE.md](CLI_REFERENCE.md#sessions).

**Event bus** (`silvia/events.py`): synchronous, in-process and best effort.
A failing subscriber is logged and ignored, and with no subscribers `emit` is
a no-op. Every event carries a `source`: `"main"`, or a subagent's id taken
from a context variable. That is how the TUI indents subagent activity.

| Event kinds | Emitted by |
|---|---|
| `turn_start`, `turn_end`, `model_call`, `token`, `model_result`, `tool_call`, `tool_result`, `notice`, `fallback`, `escalation` | harness |
| `subagent_spawn`, `subagent_status`, `subagent_result` | agent manager |
| `permission` | permission engine |
| `route` | Conversation |

## 8. Benchmark and meta-harness

- **Benchmark** ([BENCHMARKING.md](BENCHMARKING.md)): 36 tasks in 13
  categories, run against the live repository and the real model servers.
  - Grading checks what actually happened: the tools called, the files written,
    the tools that must not succeed. Reply text is only part of it.
  - Results are JSON files in `benchmark_results/`, and two runs can be compared.
- **Meta-harness** ([META_HARNESS.md](META_HARNESS.md)): a prototype loop. It
  runs a baseline benchmark, proposes one `config.py` override (with a model,
  or by a heuristic), re-runs the benchmark, and accepts the change at +2
  points. Promotion is in-memory only and does not persist (see that page).

## 9. Data and files

| What | Where (development checkout) | Setting |
|---|---|---|
| Code | `silvia/` | none |
| Home (config, skills, data) | repository root | `SILVIA_HOME` |
| Configuration | `<home>/.env` (shared with the backend) | environment variables |
| User skills | `<home>/.agents/skills/` | `SILVIA_SKILLS_DIR` |
| Built-in skills | `silvia/skills/examples/` | none |
| Runtime data | `<home>/.silvia/`: `tool-output/`, `background/`, `chat_history` (input lines), `tui.log` | `SILVIA_RUNTIME_DIR` |
| Chat sessions | `<home>/.silvia/sessions.db` (SQLite, WAL) | `SILVIA_RUNTIME_DIR`, `SILVIA_SESSIONS` |
| Benchmark results | `<home>/benchmark_results/` | none |
| Meta-harness history | `<home>/.meta_harness/` | none |
| Model files | `~/.cache/llama` (llama.exe) and PolyStrata's data folder | `LLAMA_CACHE`, `POLYSTRATA_DATA` |

## 10. Design decisions

- **Deterministic where possible.** Time, date and greetings are answered
  without a model. Hardware questions use a read-only `system_info` tool
  instead of prompt hints, which the 8B worker followed unreliably.
- **Enforce, don't ask nicely.** Permissions and tool allowlists are checked
  in code at execution time. The system prompt is not the enforcement.
- **Small-model aware.** The worker has a 16k window and is sensitive to
  system-prompt length and layout, so it is not offered `delegate`. Task hints
  live in tool descriptions, and tool output is truncated head and tail. The
  context budget leaves 15% in reserve.
- **UI as a consumer.** Core modules emit events and never import UI code.
  Streaming gives the same result as non-streaming.
- **Ideas from OpenCode, not code.** Several harness behaviours were adapted
  from OpenCode (MIT), used read-only as a reference: reply classification,
  tool-name repair, output truncation, the compaction trigger. The record is
  [OPENCODE_HARNESS_COMPARISON.md](../OPENCODE_HARNESS_COMPARISON.md).
- **Separate processes.** Model servers have their own lifecycle.
  `silvia models serve` only launches them, and SILVIA has no background
  service of its own (`silvia server` says so).
