# OpenSILVIA / SILVIA Orchestration Forensic Audit

Date: 2026-10-15  
Repository: `CMD-CTR`  
Audited checkout: `main` at `fe23e66` (`chore: sanitize repository for public release`)  
Method: static inspection of the repository and safe local tests only. No source code was modified.

## 1. Executive summary

The unreliable behaviour is primarily an orchestration problem, not a raw language-model problem.

The active application has no single authoritative intent-to-execution pipeline. A request can be decided by at least eleven distinct mechanisms: the outer mode router, memory regexes, Command Router v2, presence-aware handlers, numerous bespoke interceptors, the social router, the monolithic local-command dispatcher, the planner's large regex chain, an LLM tool dispatcher, the Hermes multi-step agent, and final free-text LLM fallback. These mechanisms do not share one typed intent representation, one precedence model, one execution result contract, or one verification policy.

The most consequential confirmed defects are:

1. **The normal UI uses a second, divergent orchestration implementation.** The React client always calls `/chat/stream` for conversation mode (`frontend/src/hooks/useCommandCenterData.js:606-608`). `handle_stream()` duplicates, but does not match, `handle()`. It omits important interceptors and both explicit anti-hallucination guards present in the non-streaming path.
2. **Classification is advisory rather than authoritative.** `CommandRouter.classify()` declares one category/owner, but most downstream handlers ignore that owner and independently reclassify the same raw string. A logged route therefore does not prove which handler actually executed.
3. **Routing is dominated by overlapping regular expressions and ordering.** The 5,435-line planner and 8,293-line conversation service contain accumulated fast paths whose comments explicitly say they must run before other handlers to avoid interception. The test suite itself currently proves a precedence collision: `show bom status` selects `generate_bom`, not the expected `list_imports`.
4. **Tool failures can fall through into free-form chat.** `_run_tool()` catches any exception and returns `None` (`conversation_service.py:3333-3338`). Both request paths can then continue toward another planner, web search, or an LLM response, losing the original execution failure.
5. **Multi-step execution does not carry structured success.** Hermes feeds rendered assistant prose back as tool results, substitutes `[tool: no result]` when execution fails, continues, and can synthesize a confident completion. `finish_with_results()` can return the literal `Task completed.` when the synthesis response is empty (`hermes_service.py:184`).
6. **Verification exists, but only as islands.** Shell commands verify exit codes; HTTP/SSH capability execution checks response/return code; node commands return structured `ok`. App and URL launches generally treat a successful spawn API call as success without synchronously proving the intended process/window exists. State-changing service actions are not consistently followed by a state read.
7. **Entity resolution is fragmented.** Static project/device registries, node DB lookups, desktop registries, presence state, Brain63 search, aliases, and LLM inference coexist. There is no universal canonical entity ID or explicit ambiguity object passed through the pipeline.
8. **Observability cannot reconstruct one request end-to-end.** Route logs contain category/owner/confidence but often not the actual winning handler, candidates, normalized entities, arguments, verification, or final-response provenance. In-memory logs are capped and restart-volatile.

Recommendation: **replace the orchestration core, incrementally, behind compatibility adapters; do not continue adding fast paths to the current `ConversationService`.** Keep the working domain services/tools, but introduce one shared pipeline for both streaming and non-streaming calls, a typed task/step model, a single registry, structured execution outcomes, and mandatory verification policies.

## 2. Repository and version confidence

### Confirmed repository state

- `main` points to `fe23e66`, also `origin/main` and the remote default branch.
- A feature branch exists at `6f6b3bd` (`feature/kosine-memory-provider`) and contains later KOSINE/cognition/scheduling work not present on `main`.
- `silvia_v2_ui/` is untracked in this checkout. It was deliberately excluded from behavioural conclusions.
- The tracked repository contains 373 files excluding dependency trees, with a full FastAPI backend, React frontend, node agent, voice pipeline, persistence, diagnostics, documentation, and tests.
- The history shows repeated orchestration phases and repair checkpoints, including “Command Router v2”, “Command Router v3”, stability work, and autopilot repair iterations.

### Assessment

This is a **complete and runnable current `main` implementation**, not merely a partial copy. It is sufficiently complete for a reliable audit of `main`. It is **not demonstrably the newest feature-complete SILVIA variant** because the KOSINE feature branch is ahead in specific subsystems and the checkout contains an untracked v2 UI. The active remote default nevertheless makes `main` the strongest available canonical baseline.

Confidence:

- Completeness for analysing current `main`: **high**.
- Certainty that `main` is the newest intended product version: **medium**.
- Applicability of conclusions to the KOSINE feature branch: **medium**; its core ancestry is shared, but it adds memory/orchestration code.

## 3. Concise repository map

| Path | Purpose | Direct orchestration role | Called by | Calls |
|---|---|---:|---|---|
| `main.py` | Uvicorn entry point | Entry | operator/batch file | `backend.app.main:app` |
| `backend/app/main.py` | Creates FastAPI app | Entry | Uvicorn | `create_app()` |
| `backend/app/core/application.py` | App wiring, lifecycle, background loops | Yes | FastAPI | router, node/service polling, reminders, scheduling, Telegram |
| `backend/app/api/assistant.py` | `/chat` and `/chat/stream` | Yes | frontend/API clients | `AssistantPlatformRouter.handle`, `ConversationService.handle_stream` |
| `backend/app/orchestration/assistant_router.py` | Outer conversation/decision mode router | Yes | assistant API, Telegram | conversation or MAGI decision service |
| `backend/app/services/conversation_service.py` | Main request dispatcher, tool executor, response renderer, context injection | **Central** | platform router/API | nearly every tool/service, Ollama, planner, Hermes |
| `backend/app/services/command_router.py` | Deterministic category/owner classifier | Yes | both conversation paths | regex category functions, in-memory route log |
| `backend/app/tools/planner.py` | Regex tool planner plus web-gated LLM dispatcher | **Central** | conversation service | tool decision JSON, Ollama only when web-enabled and regex misses |
| `backend/app/orchestration/execution_engine.py` | Hermes iterative multi-step loop | Yes | conversation service | Hermes LLM and `_run_tool()` |
| `backend/app/services/hermes_service.py` | Ollama tool-call adapter/synthesis | Yes | execution engine | Ollama `/api/chat` |
| `backend/app/services/conversation_state.py` | Social routing and open-thread state | Yes | conversation service | regex/keyword social goals |
| `backend/app/services/persona.py` | Conversation system prompts and goal/tone overlays | Yes | response generation/Hermes summary | capability map and regex tone selection |
| `backend/app/services/presence_service.py` | Active project/task/node/topic and work-session state | Yes | conversation service | in-memory contextual resolution |
| `backend/app/services/capability_verification.py` | Infrastructure refusal guards and result records | Yes, partial | conversation service | regex guards and process-local result list |
| `backend/app/services/safety_engine.py` | Tool risk classification/approval gate | Yes | `_run_tool()` | workflow/approval policy |
| `backend/app/services/workflow_engine.py` | Persistent approval workflow state | Yes | conversation service/APIs | SQLite-backed workflow execution |
| `backend/app/services/capability_resolver.py` | Maps capability to registered service | Yes | capability APIs/services | service registry |
| `backend/app/services/capability_executor.py` | HTTP/SSH/local capability execution | Yes | conversation service | transport-specific execution and ledger |
| `backend/app/services/execution_ledger.py` | Execution audit records | Observability | tools/guards/executors | SQLite |
| `backend/app/tools/desktop_tool.py` | App/location/file operations | Execution | `_run_tool()` | desktop registry, OS process APIs |
| `backend/app/services/desktop_service.py` | Desktop app/location discovery and matching | Selection/execution support | desktop tool/action service | SQLite, filesystem, Windows discovery |
| `backend/app/services/action_service.py` | Legacy/built-in aliases for apps/sites/media | Competing execution path | conversation service/API | desktop tool, `webbrowser`, OS launch APIs |
| `backend/app/tools/node_tool.py` | Node lookup, probe, SSH terminal, commands | Execution | `_run_tool()` | node registry, HTTP, terminal processes |
| `backend/app/services/node_service.py` | Node registry and probes | Entity/execution support | tools/background loops | SQLite, DNS/ping |
| `backend/app/services/service_registry.py` | Service/capability manifest store | Discovery | executor/polling/API | SQLite |
| `backend/app/tools/system_tool.py` | Local specs/network/process/command tools | Execution | `_run_tool()` | PowerShell/process APIs |
| `backend/app/services/web_service.py` and `backend/app/web/*` | Search/fetch/news | Execution/fallback | conversation service/API | configured SearXNG and fetchers |
| `backend/memory/memory_service.py` | Recent turns and key-value facts | Context | conversation service/router | SQLite database wrapper |
| `backend/app/services/semantic_memory_service.py` | Vector conversation memory | Context | conversation service | embeddings, sqlite-vec |
| `backend/app/services/memory_manager.py` | Multi-provider project/knowledge memory | Separate memory plane | memory APIs/tools | Brain63/project/KG/session providers |
| `backend/app/services/brain63_service.py` | Read-only Obsidian retrieval | Entity/context | conversation service/memory provider | filesystem index/search |
| `backend/app/services/project_registry.py` / `device_registry.py` | Static canonical-ish aliases | Entity resolution | entity handlers/prompts | static dictionaries |
| `backend/app/api/voice.py` | STT/TTS/wake endpoints | Input/output | frontend voice hook | voice service/detector |
| `backend/app/services/voice_service.py` | Selects STT/TTS providers | Input/output | voice API | Speaches, Whisper, Piper |
| `backend/voice/pipeline.py` | STT/TTS interface | Input/output | voice service | provider implementations |
| `frontend/src/hooks/useVoiceLoop.js` | Browser wake/VAD/record/follow-up state | Input | React UI | transcription and chat submit |
| `frontend/src/hooks/useCommandCenterData.js` | Chat submit and streaming response/TTS | **Chooses active API path** | React components | `/chat/stream` for conversation |
| `silvia-agent/*` | Remote node telemetry/services/capabilities | Execution target | central backend polls/commands | host OS/service APIs |
| `backend/modes/decision/*` | MAGI multi-model deliberation | Separate mode | `DecisionService` | world model, candidates, votes, chair |
| `agent/*` | External QA/autopilot harness | Test/repair, not runtime routing | operator | live SILVIA APIs and test cases |

No implemented Home Assistant-specific orchestration was found. `homeassistant` appears as a discoverable service name in documentation, not as a dedicated Home Assistant API/entity integration. A request to restart it can only use generic node/capability/service paths if the service is registered appropriately.

## 4. Current architecture overview

The backend creates one process-wide `AssistantPlatformRouter` at startup (`application.py:604-609`). The browser UI sends all ordinary conversation-mode requests to `/chat/stream`, bypassing the outer `AssistantPlatformRouter.handle()` and calling `conversation_service.handle_stream()` directly (`assistant.py:25-33`). Telegram uses the non-streaming platform router.

The practical architecture is therefore two related but non-identical pipelines:

- **Browser conversation:** `/chat/stream` → `handle_stream()`.
- **Telegram/non-stream API:** `/chat` → `AssistantPlatformRouter.handle()` → `ConversationService.handle()`.
- **Decision UI:** separate decision endpoint/mode → MAGI decision engine.

There is no installed plugin/skill framework analogous to a manifest-driven agent marketplace. “Tools” are a static textual catalogue in `planner.py`, a separate static Hermes schema list, and a very large handwritten `if name == ...` executor. Node “capabilities” are dynamically registered, but they are a separate transport layer, not dynamic assistant tool discovery.

## 5. Complete request lifecycle

### 5.1 Typed browser request

1. `ConversationPanel` calls `submitQuery()`.
2. `useCommandCenterData.js:606-608` POSTs an `AssistantRequest` to `/api/chat/stream`.
3. `api/assistant.py:30-32` iterates `ConversationService.handle_stream()`.
4. The service checks memory regexes before normalisation/routing.
5. It strips a wake prefix and calls `command_router.classify()`.
6. It executes a subset of bespoke early handlers: route log, presence, contextual SSH, capability query, project query, entity correction/query, mission fast path, social router.
7. If not intercepted, `_handle_local_command()` runs another large collection of pending-state handlers and command patterns.
8. If still unresolved and `is_multistep()` matches, Hermes runs.
9. Otherwise `plan()` runs the regex planner. Only if the command router enabled web and regex returned `final` does the planner call its LLM dispatcher.
10. If a tool was selected, `_run_tool()` invokes a statically coded branch and renders an `AssistantResponse`.
11. If no tool result exists, web search or streaming free-text Ollama generation runs.
12. The response/turn is stored in SQLite and asynchronously embedded.
13. SSE tokens/full result reach the UI; optional experimental TTS consumes them.

### 5.2 Voice request

Default `stt_only`/`wake_word` flow:

1. Browser microphone audio streams to `/ws/wake` (`useVoiceLoop.js:246-299`).
2. Wake acceptance starts VAD-gated recording.
3. Audio POSTs to `/api/voice/transcribe`; `VoiceService.transcribe()` selects Speaches or local Whisper and returns text.
4. The frontend rejects empty transcripts and most one-word transcripts using a fixed allowlist (`useVoiceLoop.js:205-210`, `326-328`).
5. Accepted transcript uses the same streaming chat path with `metadata.voice=true`.
6. Backend response logic is therefore the divergent `handle_stream()` pipeline.
7. Stable mode does not auto-speak. `presence_experimental` streams sentences into TTS and may reopen a follow-up microphone window.

Important consequence: speech and typed UI input converge before intent routing. STT can corrupt text, but it is not the main architectural source of routing differences.

### 5.3 Telegram/non-streaming request

1. Authorized Telegram text becomes an `AssistantRequest`.
2. `AssistantPlatformRouter.handle()` chooses decision or conversation.
3. `ConversationService.handle()` runs the fuller interceptor chain, including workflow/memory/planner fast paths and both infrastructure verification guards.
4. The response is persisted and returned to Telegram.

### 5.4 Decision path

Explicit `mode=decision`, or non-streaming auto-mode keywords such as “should”, “compare”, “best”, and “tradeoff”, route to `DecisionService`. The MAGI engine constructs a situation model, candidate actions, multi-model votes/debate, majority result, and chair summary. This is deliberation only; it does not share the operational task executor.

### 5.5 Major operational paths

| Path | Selection | Executor | Failure path |
|---|---|---|---|
| Social chat | `route_social()` regex/length logic | conversation LLM or canned response | local-model unavailable message |
| Local app | Command router + planner desktop regex | `desktop_tool.open_app()` | structured failure, but exceptions in `_run_tool()` can become `None` |
| Web search | explicit web classification/metadata | `WebIntelligenceService` | error response or empty-source summary |
| Memory fact | `_REMEMBER_RE` / `_RECALL_RE` before router | synchronous SQLite fact store | DB exceptions propagate at this early point |
| Semantic recall | planner pattern | embedding search | errors become empty results |
| Brain63/project | bespoke entity/project/decision interceptors | read-only filesystem retrieval | often deterministic “not recorded” |
| Node/SSH | command router/planner/contextual presence | node tool or terminal process | structured failure; terminal launch is not a remote command channel |
| Capability/service | planner regex/LLM | capability executor via HTTP/SSH/local | structured `ok/error`; no universal postcondition check |
| Local shell | planner/Hermes | PowerShell subprocess | exit code/stdout/stderr checked |
| Multi-step | phrase heuristic | Hermes iterative tool calling | silent per-tool failure conversion; may fall back to normal flow |
| Decision | explicit mode/outer keywords | MAGI multi-model engine | separate from task execution |

## 6. Every mechanism deciding “what the user wants”

Priority here means actual approximate execution order, not claimed architecture.

| Priority | Mechanism | File/function | What it can intercept | Conflict risk |
|---:|---|---|---|---|
| 1 | Outer mode router | `assistant_router.py:_resolve_mode` | decision vs conversation; substring web hints | Not used by browser streaming conversation; broad words like “best” can enter decision mode on `/chat` |
| 2 | Raw memory regex | `conversation_service.py:_handle_memory_command` | “my X is Y”, recall patterns | Runs before wake-prefix stripping and every router; stores raw strings with shallow keys |
| 3 | Command category router | `command_router.py:classify` | productivity, infrastructure, knowledge, app, web, conversation | Logged owner is not enforced by most downstream code |
| 4 | Presence/pending state | `_handle_presence_command`, `_handle_contextual_ssh`, pending fields | short replies, active project/node, SSH target | Process-global state can reinterpret ambiguous utterances |
| 5 | Bespoke pre-social interceptors | `ConversationService.handle` / `handle_stream` | projects, capability, approvals, workflows, memory providers, planner, entities, boards, diagnostics | Different between streaming and non-streaming; many ordering comments prove overlap |
| 6 | Social router | `conversation_state.py:route_social` | canned replies and LLM social goals | Short/ambiguous requests can bypass all tools; command router owner does not gate it |
| 7 | Local command dispatcher | `ConversationService._handle_local_command` | pending confirmations and many keyword/regex commands | Another independent intent layer; 700+ lines before tool rendering |
| 8 | Planner regex chain | `planner.py:_regex_fallback` plus domain `_regex_*` functions | nearly all tools | Very large ordered grammar; first match wins; confirmed collision in tests |
| 9 | LLM planner | `planner.py:plan` | tool JSON when web is allowed and regex misses | Sees huge static tool prompt; not used for normal non-web ambiguity despite module comment calling it primary |
| 10 | Multi-step heuristic and Hermes | `is_multistep`, `ExecutionEngine.run` | conditional/sequential requests | Only 16 tools exposed; heuristic requires >8 words and specific connectors |
| 11 | Final free-text LLM | `_generate_response` / stream variant | everything unresolved | Can answer an operational request after tool failure or routing miss |
| 12 | Entity-specific resolvers | device/project/node/desktop registries, Brain63 blocks | names and aliases | Separate namespaces, no shared ambiguity/canonicalization contract |
| 13 | Safety classifier | `SafetyEngine.classify/gate` | reinterprets selected tool as allow/approve/block | Safety exceptions explicitly “proceed” (`conversation_service.py:1032-1033`) |

Confirmed competing decision-makers: **yes**. They are sequential, but they are not composed around a shared decision record. Earlier layers can return immediately; otherwise later layers reinterpret the original string. The command router’s `owner` is used directly only for a few special cases such as routing logs and contextual SSH.

Static scale indicators (not all are routing expressions): 466 `re.compile()` occurrences, 249 direct `re.match/search()` calls, and 342 catch-all `except Exception` sites across backend/agent Python code.

## 7. LLM and prompt analysis

### Tool dispatcher prompt

- Constructed in `backend/app/tools/planner.py:27-~918` as `SYSTEM_RULES`, followed by a very large `FEW_SHOTS` array.
- Requests JSON only: one tool, multiple tools, or `final`.
- Exposes a static prose catalogue of hundreds of operations, not a runtime registry or validated Pydantic schema.
- Arguments are described in prose; parsed JSON is not uniformly schema-validated before `_run_tool()`.
- Contradiction: file header says Ollama is primary and regex fallback (`planner.py:7`), but `plan()` first runs regex and calls Ollama only when web is allowed and regex returns final (`planner.py:5399-5416`).
- The prompt says `search_web` is the default when no tool applies, but the surrounding router gates web. This makes prompt intent and code policy inconsistent.
- The tool catalogue, examples, domain rules, and exceptions are too large for a small 3B dispatcher to reliably disambiguate if it is invoked.

### Conversation/persona prompts

- `persona.py` builds two families: a minimal conversational base with synthetic few-shots, and a larger operational identity prompt.
- Context may include recent messages, semantic memories, Brain63 excerpts, node state, presence context, conversation threads, tone overlay, curiosity instructions, and voice rules.
- Social routing occurs before tool routing, so a conversational goal can prevent operational interpretation rather than merely adjust tone.
- Static `KNOWN_PROJECTS` is embedded in prompts independently of dynamic project registries, creating drift risk.
- Semantic memory injects prior **assistant replies** as context (`conversation_service.py:7716-7719`), so a previous incorrect answer can be reinforced.

### Hermes prompt

- `_HERMES_SYSTEM` in `hermes_service.py:21-31` asks the model to execute in order and never infer system facts.
- It sees only 16 statically enumerated tools (`execution_engine.py:20-37`), far fewer than the main planner/tool executor.
- It gets no typed dependency graph, step postconditions, rollback semantics, or explicit stop-on-failure rule.
- Tool results are truncated rendered prose, not structured outcomes.

### Grounded response prompts

- Mission synthesis uses a strong data fence (`conversation_service.py:7391-7436`) and falls back to raw structured text on LLM failure. This is one of the more reliable prompt paths.
- Grounded web generation supplies sources and falls back to source snippets.
- The final operational LLM receives no tools and can still receive an operational request after upstream failure.

### Decision prompts

- Prompts exist in duplicate directories: `backend/prompts/` and `backend/modes/decision/prompts/`, plus `prompts/chair.txt`.
- They separately ask models to build a world model, generate actions, vote from three perspectives, revise, and summarize a Python-selected majority.
- They do not perform operational tool selection/execution, despite outer keyword routing being capable of sending action-like wording into this mode.

## 8. Tool and skill architecture

### Registration/discovery

- Assistant tools are **static**, described in `planner.py` and executed through handwritten branches in `_run_tool()`.
- Hermes has a separate smaller static list.
- Desktop apps and locations are dynamically discovered into registries, then selected by fuzzy/alias matching.
- Node services/capabilities are dynamically ingested from agent manifests and stored by `ServiceRegistry`.
- There is no single registry that automatically exposes a newly registered implementation, argument schema, risk, executor, verifier, and description to all planners.

### Argument handling

- LLM planner JSON is parsed, but arguments are predominantly retrieved with `.get()` and default empty strings.
- Hermes tool schemas include JSON Schema `required`, but returned calls are not independently validated before dispatch.
- Regex parsers construct arguments directly, often by capturing broad free text.
- Missing arguments commonly produce conversational clarification responses, but behaviour varies per tool.

### Capability matrix

| User intent | Candidate mechanism(s) | Selection | Execution | Verification |
|---|---|---|---|---|
| “Open Fusion” | app router, desktop regex, action aliases | app-control regex then planner/local path | OS launch through desktop tool | launch call succeeds; async tracking may later find process |
| “Search for Fusion” | web router, file search regex | prefix and noun checks | web service or file search | results count/source; no intent confirmation |
| “What’s new in Fusion?” | usually conversation unless “latest/news/search” | command router then social/planner | web only if classified/gated | source-grounded if web path reached |
| “Open Fusion and terminal” | command router multi-target intent and planner | regex may split targets | `call_tools` sequential loop | each rendered response collected; no atomic success |
| “SSH into Pi” | SSH owner, context resolver, planner | static aliases/node lookup/presence | terminal process launch | immediate process survival only; no authenticated session proof |
| “Restart Home Assistant” | capability regex/LLM if service exists | service registry capability match | HTTP/SSH/local transport | command result/exit code; no mandatory follow-up status query |
| “Run X” | app launcher or terminal depending wording | overlapping `run` patterns and order | app launch or PowerShell | spawn vs exit code, respectively |
| “Remember X” | memory regex or project-memory regex | pre-router regex precedence | SQLite fact or provider storage | synchronous fact DB commit; semantic indexing is fire-and-forget |

The local-app/web distinction is better than a pure keyword system because explicit `open/launch/start/run` is checked before explicit web search. It is still brittle: partial alias matching in `ActionService.execute_alias()` can choose a site/app because an alias is merely contained in the phrase (`action_service.py:329-340`), and “run” can mean app launch, shell command, capability, or workflow depending on wording and precedence.

## 9. Execution and verification

| Action type | Execution success condition | Failure detection | Post-action verification | Can claim success too early? |
|---|---|---|---|---|
| Desktop app | `os.startfile`/`Popen` did not throw | launch exception | async lifecycle tracker snapshots PIDs, not awaited | **Yes**; response says “launched successfully” immediately |
| URL | `webbrowser.open()` called | return value ignored; exceptions uncommon | none | **Yes** |
| SSH terminal | terminal child did not immediately exit | immediate exit/launch error | terminal recorded, explicitly no command channel | Partly; proves window process, not SSH authentication |
| Local shell | subprocess return code 0 | timeout, exception, stderr/return code | stdout/stderr captured | Generally no, for command completion |
| HTTP capability | HTTP success and response `ok` (default `True` if absent) | status/transport error | none unless remote response embodies verification | **Yes**, especially if response omits `ok` |
| SSH capability | remote command exit code 0 | timeout/return code | no automatic state read | **Yes** for restart/start postcondition |
| Local capability | local command exit code 0 | timeout/return code | no automatic state read | Possible |
| Node command | remote result `ok` | HTTP/result error | no universal telemetry/state re-query | Possible |
| File/location open | path existence plus OS launch call | missing path/exception | no window/process verification | Yes |
| Reminder/task/calendar DB mutation | service method result/DB commit | service error/result flag | subsequent reads possible but not universal | Lower risk locally |
| Gmail/Google Calendar | provider response/result | exceptions and API result | API response only | Depends on provider response |

### Confirmed failure-loss patterns

- `_run_tool()` catches any exception, logs it, and returns `None` (`3333-3338`). Callers interpret `None` as “no tool response” rather than a typed failure.
- `ExecutionEngine._execute_tool()` also catches any exception and returns `None` (`execution_engine.py:148-155`). Hermes receives `[tool: no result]` and may keep going.
- `finish_with_results()` converts empty LLM synthesis content to `Task completed.` (`hermes_service.py:184`).
- `CapabilityExecutor` treats missing HTTP `ok` as true (`capability_executor.py:170`), which is optimistic.
- `SafetyEngine` failure is fail-open: exception logs at debug and execution proceeds (`conversation_service.py:1032-1033`).
- `_simple_response()` always assigns confidence `0.95` and “Handled by local tool layer,” including many error/clarification responses (`conversation_service.py:7444-7458`). Confidence is therefore not execution confidence.
- `call_tools` combines every non-`None` response without checking success and returns an aggregate response (`conversation_service.py:980-991`).

## 10. Fallback behaviour

| Trigger | Result | Risk |
|---|---|---|
| Tool exception returns `None` | Continue toward later planner/LLM | Original failure is lost; assistant may answer as if it understood |
| Hermes model unavailable | Return `None`; normal flow continues | Multi-step request may be reduced to a single regex tool or chat answer |
| Hermes tool failure | Insert `[tool: no result]`; continue | Dependencies execute after failed prerequisite |
| Planner LLM failure | Run regex fallback again | Safe but repeats same ambiguity |
| No matching planner tool | Free-text conversation LLM | Operational request can receive prose instead of action |
| Web search configured but fails | Tool path reports failure/local-knowledge warning | Some paths can still generate non-live prose |
| Semantic memory/Brain63/provider error | Empty context/results, often silently | Missing evidence looks like no memory rather than subsystem failure |
| Streaming path omits verification guard | Direct LLM streaming fallback | Infrastructure facts may be fabricated on the main UI path |
| Decision keyword match on `/chat` | MAGI deliberation mode | “best”/“compare” can bypass operational executor |
| Social ambiguity rule | Social LLM path before tools | Short commands can be absorbed as chat |

The most dangerous fallback is not “web search always wins”; web is now gated. The bigger problem is **silent loss of the selected tool failure followed by a different response path**.

## 11. Multi-step tasks

Multi-step execution exists but is narrow and not dependable.

- Detection is a phrase heuristic (`then`, `after that`, `check if`, `also`, etc.) plus more than eight words (`execution_engine.py:40-51`). “Open Fusion and terminal” is likely too short and lacks the recognized multi-step signals, although the app router may produce multiple app intents.
- Hermes exposes only 16 tools; app launch, SSH terminal, Home Assistant-specific actions, most project/hardware tools, and many workflows are absent.
- Steps are not represented as a durable plan with IDs, dependencies, preconditions, postconditions, or statuses.
- The model re-plans each iteration from the original task plus truncated prose results.
- Failure does not automatically stop dependent steps.
- No rollback/compensation exists.
- Maximum iterations is five.

Example outcomes:

- **“Open Fusion and terminal.”** May be split as two app targets by `CommandRoute.intents`, but those intents are not generally the executor’s source of truth. Planner regex/LLM must independently produce tool calls.
- **“SSH into the Pi and restart Home Assistant.”** SSH terminal opening is not available in Hermes, and an opened terminal has no command channel. Generic service restart is possible only if a registered capability exists; there is no dedicated HA flow.
- **“Open my ddm-mcts project and run the warehouse demo.”** No typed dependency between opening a project and running within its directory; `run_command` uses the user home directory (`system_tool.py:193`).
- **“Check whether Home Assistant is running, and restart it if it isn’t.”** Hermes can theoretically call a service capability, but Home Assistant is not a dedicated integration, and the exposed tool set/registry must already model it. Post-restart verification is not mandatory.

## 12. Entity resolution

Existing components:

- Static `PROJECT_REGISTRY` and `DEVICE_REGISTRY` aliases.
- SQLite-backed node/service registries with their own matching.
- Desktop app/location registry with normalized names, aliases, fuzzy matches, and launch preferences.
- Brain63 lexical retrieval and entity-specific answer helpers.
- Process-global `PresenceManager` for active project/task/node/topic.
- Recent conversation and semantic-memory context for LLM inference.
- User corrections stored as key-value facts.

Missing components:

- One namespace of canonical IDs across projects, nodes, apps, services, repos, and aliases.
- A structured `ResolvedEntity` with type, candidates, confidence, evidence, and clarification requirement.
- General pronoun/coreference resolution for “that project”, “the one from before”, “the server”, or “the Pi”.
- Session isolation for much of presence/pending state; `ConversationService` and presence are process-wide singletons.

Consequences:

- “Fusion” can resolve via desktop registry; “Fusion project” may also be interpreted by project/file handlers.
- “the server” relies on presence or LLM inference unless an exact alias exists.
- Static prompt project names and live project records can disagree.
- A process-global pending confirmation from one session can potentially affect another session because pending fields are stored on the singleton `ConversationService`, not keyed by `session_id`.

## 13. Memory and context architecture

There are at least four distinct memory planes:

1. **Conversation history:** raw user and assistant messages in SQLite; up to 10 turns (20 messages) are loaded, though social prompt building trims real history to the last six messages.
2. **Key-value facts:** shallow regex extracts `key/value`; exact-key recall.
3. **Semantic conversation memory:** embeds the combined user message and assistant reply; retrieves top three above similarity 0.60 for operational prompts.
4. **Project/knowledge memory:** `MemoryManager` federates Brain63, project memory, knowledge graph, session, workflow, and SQLite providers.

Flow for a fact:

`_REMEMBER_RE` → key/value strings → `MemoryService.remember()` → SQLite `facts` upsert → immediate acknowledgement.

Flow for ordinary turns:

Every response is saved synchronously as raw messages, then `embed_and_store()` is launched via `asyncio.create_task()` without awaiting its boolean result. Therefore the user response can be complete while semantic persistence fails silently.

Risks:

- Regex memory can store deictic/raw values such as “this” without grounding.
- Stored assistant replies can contain earlier hallucinations and are later injected as “relevant past conversations.”
- Semantic retrieval is cross-session; search does not filter by the current session.
- Provider failures often become empty lists or are swallowed, making “no memory” indistinguishable from retrieval failure.
- There is no automatic summary/compaction of the raw history DB.
- Memory affects final LLM context and entity descriptions, but the main command router does not perform explicit memory-based intent classification.
- Acknowledgement of semantic persistence is not tied to successful embedding/storage.

## 14. Error handling

The repository contains 342 catch-all `except Exception` sites. Not all are harmful, but several sit on orchestration boundaries.

Highest-risk examples:

- `conversation_service.py:3333-3338`: tool exception → log → `None`.
- `execution_engine.py:151-155`: Hermes tool exception → `None`.
- `conversation_service.py:1032-1033`: safety failure → proceed.
- `conversation_service.py:7712-7722`: semantic enrichment failure → empty context.
- `conversation_service.py:7815-7821`: presence context failure → ignored.
- `memory_manager.py:128-140`: relationship-provider failures → silent omission.
- `semantic_memory_service.py:99-101,146-148`: persistence/search failures → false/empty list.
- multiple provider/project/reconciliation services swallow exceptions and continue with incomplete aggregate data.

The system often prefers availability over propagation. That is reasonable for optional enrichment, but unsafe when the failure concerns selected execution, safety, verification, or persistence.

## 15. Logging and observability

Available evidence:

- command router logs query, category, owner, confidence, and multi-app intents in a process-local deque of 50;
- event service logs tool messages;
- execution ledger records some capability/tool executions;
- SSH launch diagnostics track the most recent launch;
- voice latency/decision diagnostics exist;
- app lifecycle and background services emit conventional logs.

Missing for a complete per-request reconstruction:

- stable request/trace ID propagated from input through routing, planner, tool, verifier, and response;
- raw vs normalized transcript stored together;
- ordered list of every interceptor evaluated and its match/no-match reason;
- candidate intents/entities and ambiguity scores;
- a single authoritative selected intent/handler;
- normalized tool arguments and schema-validation result;
- structured raw result linked to final response;
- explicit postcondition verification result;
- record of fallback transitions;
- provenance for every final-response claim;
- parity marker identifying streaming vs non-streaming pipeline version.

Route logs can be misleading because `owner` is assigned early while a later unrelated fast path may actually handle the request. Many `update_last_route()` calls are absent, so actual handler status is incomplete.

## 16. Existing tests

### Safe test run result

`python -m pytest backend/tests -q`:

- **126 passed**
- **2 failed**

Failures:

1. `test_order_log_and_delivery`: assertion is case-sensitive (`delivered` vs returned `Delivered`), likely a test brittleness issue rather than orchestration failure.
2. `test_planner_hardware_import_routes[show bom status-list_imports]`: actual tool was `generate_bom`; expected `list_imports`. This is direct evidence of regex precedence collision.

### Covered

- desktop registry lookup, aliases, file search, app launch candidate selection;
- many individual planner regex patterns;
- service assignment/presets;
- hardware assistant/import flows;
- anti-hallucination renderers and data fences;
- a separate live QA harness for latency, tool usage, Obsidian grounding, hallucination traps, and voice endpoints.

### Not adequately covered

- end-to-end parity between `/chat` and `/chat/stream`;
- precedence across command router, social router, fast paths, planner, and fallback;
- actual route owner vs actual handler;
- structured propagation of tool failures to final responses;
- multi-step dependency failure/stop behaviour;
- execution verification/postconditions;
- session isolation of pending and presence state;
- argument schema validation for LLM/Hermes calls;
- memory persistence acknowledgement and semantic-index failure;
- explicit regression triplet: `Open Fusion` vs `Search for Fusion` vs `What's new in Fusion` through the real UI path.

Most tests validate isolated parsers/services, not the complete orchestration lifecycle.

## 17. Current architecture diagram

```mermaid
flowchart TD
    A[Typed input] --> UI[React submitQuery]
    V[Mic audio] --> W[Wake word + browser VAD]
    W --> STT[/voice/transcribe<br/>Speaches or Whisper]
    STT --> UI

    UI -->|conversation: always stream| SAPI[/chat/stream]
    TG[Telegram/API client] --> API[/chat]
    API --> MR[AssistantPlatformRouter<br/>mode keyword router]
    MR -->|decision| MAGI[MAGI decision engine]
    MR -->|conversation| H[ConversationService.handle]
    SAPI --> HS[ConversationService.handle_stream]

    H --> M1[Raw memory regex]
    HS --> M2[Raw memory regex]
    M1 --> CR1[Command Router v2]
    M2 --> CR2[Command Router v2]

    CR1 --> F1[Full early interceptors<br/>presence, SSH, projects, approval,<br/>workflow, memory, entity, boards, diagnostics]
    CR2 --> F2[Reduced early interceptors<br/>presence, SSH, projects, entity, mission]

    F1 --> VG[Verification guards]
    VG --> SOC1[Social router]
    F2 --> SOC2[Social router]

    SOC1 --> LC1[Local command dispatcher]
    SOC2 --> LC2[Local command dispatcher]
    LC1 --> MS1{Multi-step heuristic?}
    LC2 --> MS2{Multi-step heuristic?}

    MS1 -->|yes| HE[Hermes LLM loop<br/>16 static tools]
    MS2 -->|yes| HE
    MS1 -->|no/fallback| RP[Planner regex chain]
    MS2 -->|no/fallback| RP
    HE --> RT[ConversationService._run_tool<br/>large if/elif executor]
    RP -->|matched| RT
    RP -->|web allowed + miss| LP[LLM JSON planner]
    LP --> RT

    RT --> DT[Domain tools/services]
    DT --> EX[OS / PowerShell / HTTP / SSH / SQLite]
    EX --> PV[Partial per-tool verification]
    PV --> REND[Deterministic renderer]

    RT -->|exception -> None| FALL[Fallback transition]
    HE -->|unavailable/no result| FALL
    FALL --> WEB[Web path if gated]
    FALL --> LLM[Free-text conversation LLM]

    REND --> PERSIST[Raw turn SQLite + async semantic embedding]
    WEB --> PERSIST
    LLM --> PERSIST
    PERSIST --> RESP[UI/Telegram response]
    RESP -->|experimental only| TTS[TTS playback]

    MEM[History + facts + semantic memory<br/>Brain63 + provider memories] --> F1
    MEM --> F2
    MEM --> LLM
    PRES[Process-global presence/pending state] --> F1
    PRES --> F2
```

## 18. Root-cause ranking

### CRITICAL — Divergent streaming and non-streaming orchestrators

**Evidence:** `assistant.py:17` invokes the platform router for `/chat`; `assistant.py:31` directly invokes `handle_stream`; `useCommandCenterData.js:606-608` uses the stream endpoint. `handle()` includes approval/workflow/provider/planner early routes and verification guards (`conversation_service.py:549-816`); `handle_stream()` contains a smaller sequence and proceeds from entity/mission/social to local/planner/LLM (`7976-8231`).

**Failure mechanism:** identical text behaves differently by client. The main UI misses safeguards and handlers that Telegram/non-stream has.

**Example:** an unverified infrastructure fact request can be refused on `/chat` yet reach the free-text LLM on `/chat/stream`.

**Scope:** all browser text and voice conversation requests.  
**Confidence:** High.

### CRITICAL — Multiple non-authoritative routers with order-dependent interception

**Evidence:** `classify()` assigns one owner (`command_router.py:322-357`), but `ConversationService` subsequently runs numerous independent handlers and `_regex_*` functions regardless of owner. Source comments repeatedly state one fast path must precede another to avoid interception (`conversation_service.py:591-623`, `652-711`).

**Failure mechanism:** a new regex or reordered handler changes unrelated behaviours; the logged route may not be the executed route.

**Example:** “show workflows” historically collides with project-memory matching, according to the source comment.

**Scope:** nearly every command.  
**Confidence:** High.

### CRITICAL — Tool failure can disappear and become chat

**Evidence:** `_run_tool()` catch-all returns `None` after logging (`3333-3338`); streaming explicitly logs that a selected tool returned `None` and falls through to LLM (`8162-8170`).

**Failure mechanism:** the user sees a plausible response rather than the selected action’s error.

**Example:** “Open Fusion” selects `open_app`; an unexpected executor exception returns `None`; final LLM may conversationally acknowledge instead of reporting launch failure.

**Scope:** every tool branch under the monolithic executor.  
**Confidence:** High.

### CRITICAL — Multi-step engine lacks failure semantics and postconditions

**Evidence:** `ExecutionEngine` converts missing tool responses to strings and keeps looping (`100-114`); synthesis may produce `Task completed.` on empty content (`hermes_service.py:184`). No step status/dependency structure exists.

**Failure mechanism:** later steps run after prerequisites fail; synthesis can overstate success.

**Example:** check service → failed/no result → restart or final completion still generated.

**Scope:** every detected multi-step task.  
**Confidence:** High.

### HIGH — Regex precedence is already regressing

**Evidence:** planner is 5,435 lines with domain regex functions; safe tests show `show bom status` routes to `generate_bom` instead of `list_imports`.

**Failure mechanism:** first-match ordering, overlapping nouns/verbs, and new special cases steal commands from earlier intended routes.

**Example:** `show bom status`.

**Scope:** all regex-planned tools.  
**Confidence:** High.

### HIGH — Verification is inconsistent and success language is optimistic

**Evidence:** app launcher responds success as soon as spawn API does not throw (`desktop_tool.py:494-552`); URL opening ignores `webbrowser.open` return; capability HTTP defaults missing `ok` to true; state changes lack mandatory read-after-write.

**Failure mechanism:** attempted execution is reported as achieved state.

**Example:** OS accepts a Fusion shortcut launch but the app crashes immediately; SILVIA says it launched successfully.

**Scope:** desktop, URL, capability, service and node actions.  
**Confidence:** High.

### HIGH — Fragmented entity resolution and process-global conversational state

**Evidence:** separate static registries, DB registries, Brain63, desktop matching, presence, and LLM context. `ConversationService` pending fields and singleton `PresenceManager` are not keyed by session.

**Failure mechanism:** ambiguous references resolve differently by handler and may leak state across concurrent sessions.

**Example:** one session’s pending SSH username can make another session’s short reply meaningful.

**Scope:** ambiguous/follow-up requests, multi-client use.  
**Confidence:** High.

### HIGH — No single tool schema/registry

**Evidence:** prose tool definitions in planner, JSON schemas in Hermes, executor branches in conversation service, dynamic capabilities elsewhere.

**Failure mechanism:** definitions drift; a tool may exist in one planner but not another; arguments are weakly validated.

**Example:** a multi-step task needs `open_app`, but Hermes cannot see that tool.

**Scope:** tool selection, multi-step execution, extension work.  
**Confidence:** High.

### MEDIUM — Social routing can pre-empt operational intent

**Evidence:** social routing runs before local/planner/Hermes; ambiguous short text is treated socially by length/patterns.

**Failure mechanism:** terse commands or status phrases become conversation.

**Example:** a short domain-specific request without one of the hardcoded command verbs.

**Scope:** short/voice utterances.  
**Confidence:** Medium-high.

### MEDIUM — Memory can amplify prior incorrect answers

**Evidence:** semantic entries store user plus assistant reply and inject both later (`semantic_memory_service.py:70-98`, `conversation_service.py:7716-7719`). Embedding persistence is fire-and-forget.

**Failure mechanism:** an earlier hallucination becomes retrieved “context”; failures look like absent memory.

**Example:** a fabricated project status is retrieved for a later related question.

**Scope:** operational LLM fallback and long-running usage.  
**Confidence:** High.

### MEDIUM — Observability records declarations, not the complete causal chain

**Evidence:** the route deque logs initial classification, while actual handlers are later; no trace ID or candidate/verification lineage.

**Failure mechanism:** postmortems cannot reliably explain why the response happened, encouraging speculative patches.

**Example:** “Open Fusion” log says Launcher while a later planner/LLM actually handled it.

**Scope:** all diagnosis and regression repair.  
**Confidence:** High.

### MEDIUM — Safety layer fails open

**Evidence:** any safety-gate exception logs at debug and proceeds (`conversation_service.py:1032-1033`).

**Failure mechanism:** safety infrastructure failure is treated as authorization.

**Example:** a destructive node command proceeds when the gate itself errors.

**Scope:** tool actions under the safety gate.  
**Confidence:** High.

### LOW/MEDIUM — STT and frontend filtering can alter terse intent

**Evidence:** browser VAD thresholds and a one-word allowlist discard many short transcripts; voice uses streaming route.

**Failure mechanism:** a legitimate one-word entity/command is discarded or corrupted before orchestration.

**Example:** “Fusion” alone is rejected unless in the short-command allowlist.

**Scope:** voice only.  
**Confidence:** High for filtering; unknown for real STT error frequency.

## 19. LLM versus orchestration assessment

Engineering estimate of contribution to observed unreliability:

| Factor | Estimated share |
|---|---:|
| Router architecture / competing decision-makers | 27% |
| Regex/keyword intent classification and overlap | 18% |
| Missing execution verification/failure propagation | 15% |
| Entity resolution | 10% |
| Multi-step planning/execution model | 9% |
| Prompt/tool-description complexity | 7% |
| Memory/context pollution | 5% |
| Tool implementation bugs | 4% |
| Base LLM language understanding | 3% |
| Voice/STT/filtering | 2% |

These percentages are directional, not measured telemetry.

If the current LLM were replaced with a significantly better model and nothing else changed, **roughly 70–80% of the reliability problem would likely remain**. Most critical routing happens before the LLM, the main planner often never invokes its LLM, streaming/non-streaming divergence is deterministic code, and execution verification/failure loss are model-independent.

If the current LLM were retained but the orchestration core were replaced with one typed pipeline, authoritative routing, entity clarification, structured results, and verification, **a 60–75% practical improvement is plausible**. The small model would still make some planning/argument mistakes, but those errors would be constrained, validated, observable, and less able to become false success.

## 20. Technical-debt assessment

Strong evidence of accumulated patching exists:

- router v2/v3 history while older mechanisms remain active;
- duplicated full and streaming request pipelines;
- duplicated early fast paths within `handle()` itself (workflow, memory-provider, steward, memory, workspace, planner appear in multiple blocks);
- repeated “must run before X” comments encoding hidden precedence constraints;
- one 8,293-line conversation/execution class and one 5,435-line planner;
- static tool descriptions, few-shots, Hermes schemas, and executor code maintained separately;
- duplicated decision prompt directories;
- compatibility entry point `backend/main.py`;
- legacy `ActionService` overlapping with newer desktop registry/tool paths;
- process-global singleton and pending state;
- broad exception swallowing and fallback layers;
- docs/feature matrix drifting from configuration (for example voice is described as full wake→TTS while default config is stable STT-only; planned fleet commands are also implemented in code paths).

Continuing to patch the central orchestrator is not sensible. A big-bang rewrite of the whole product is also unnecessary. The safe choice is a **clean replacement orchestration core that wraps the existing domain tools and services**, introduced behind tests and trace comparison.

## 21. Highest-risk files and modules

1. `backend/app/services/conversation_service.py` — duplicated pipelines, global pending state, execution dispatch, prompt/context, rendering, fallbacks.
2. `backend/app/tools/planner.py` — enormous static catalogue, examples, regex grammar, web-gated LLM planner.
3. `backend/app/orchestration/execution_engine.py` — multi-step failure semantics and limited tool set.
4. `backend/app/services/hermes_service.py` — synthesis and false-success fallback.
5. `backend/app/services/command_router.py` — authoritative-looking but advisory classifier.
6. `frontend/src/hooks/useCommandCenterData.js` — selects the divergent streaming implementation for all normal UI requests.
7. `backend/app/services/conversation_state.py` — social pre-emption.
8. `backend/app/services/action_service.py` and `backend/app/tools/desktop_tool.py` — overlapping launch paths and optimistic success.
9. `backend/app/services/capability_executor.py` — optimistic remote `ok`, incomplete postcondition verification.
10. `backend/app/services/semantic_memory_service.py` — silent persistence/search failure and assistant-answer reinforcement.

## 22. Recommended fix order (no implementation in this audit)

### Phase 0 — Freeze behaviour and instrument it

- Add end-to-end golden tests through the exact browser streaming API.
- Add a request trace ID and record every stage, candidate, selected route, arguments, raw result, verification, fallback, and response.
- Add explicit regression matrices for `open/search/find/run/launch`, including Fusion examples.
- Test `/chat` and `/chat/stream` parity before changing routing.

### Phase 1 — Unify the request pipeline

- Make streaming a presentation mode over the same orchestration function, not a second implementation.
- Remove duplicated early interceptor chains.
- Establish one ordered pipeline contract with typed stage outputs.

### Phase 2 — Introduce a typed task and entity model

- Represent intent, entities, candidates, ambiguity, steps, dependencies, and required verification explicitly.
- Centralize aliases across apps, projects, nodes, services, devices, and repos.
- Require clarification when ambiguity exceeds a threshold; do not silently pick.
- Key pending/presence state by session/user.

### Phase 3 — Create one capability registry

- Each tool should register name, description, JSON/Pydantic input schema, risk, executor, success predicate, verifier, and renderer once.
- Generate planner/Hermes exposure from that registry.
- Validate every LLM-generated argument before execution.

### Phase 4 — Replace regex precedence with scoped deterministic parsing plus constrained planning

- Keep only high-precision syntax for explicit commands.
- Use router output as an enforced gate, not telemetry.
- Remove overlapping domain regexes incrementally under golden tests.
- Let an LLM choose only among eligible registered capabilities, with confidence/clarification output.

### Phase 5 — Make execution truth-preserving

- Return one structured `ExecutionOutcome` from every tool: attempted, succeeded, error, raw evidence, side effects, verification.
- Never convert exceptions to `None` at orchestration boundaries.
- Stop dependent steps on failure unless policy explicitly allows continuation.
- Eliminate generic `Task completed.` fallbacks.

### Phase 6 — Add action-specific verification

- Apps: confirm matching process/window after launch.
- SSH: distinguish terminal opened, TCP/authenticated session, and remote command executed.
- Services/Home Assistant: read state after mutation.
- Files: confirm expected path/content.
- Remote capabilities: require explicit `ok`; reject missing/unknown result contracts.

### Phase 7 — Clean memory/context boundaries

- Separate user-authored facts from assistant-authored replies.
- Store resolved entities and provenance, not only raw strings.
- Await or audit persistence where acknowledgement promises memory.
- Treat memory-provider failure differently from “no matching memory.”

### Phase 8 — Retire compatibility layers

- Remove legacy/duplicate routers and action paths after trace parity proves they are unused.
- Consolidate prompts and documentation.
- Split domain rendering from orchestration only after behavioural coverage exists.

## Terminal summary

```text
OpenSILVIA orchestration audit complete
Orchestration-related files inspected: 54
Distinct routing/intent mechanisms found: 11 core mechanisms (13 including entity and safety reclassification)
Major root causes identified: 12
Critical/high issues: 8 (4 critical, 4 high)
Execution verification exists: PARTIALLY — strong for exit codes, inconsistent or absent for postconditions
Multiple competing routers exist: YES
Recommendation: REPLACE the orchestration core incrementally; preserve and adapt working domain services/tools
Tests: 126 passed, 2 failed
Source code modified: NO
```

