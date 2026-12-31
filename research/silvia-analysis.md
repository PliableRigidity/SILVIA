# SILVIA architecture relevant to Capri integration

## Scope and caveat

SILVIA is the current `CMD-CTR` repository. Its working tree already contained substantial modified and untracked orchestration work before this investigation. This report describes the files as observed; it does not claim that all behavior is committed to `main`. No SILVIA files were changed.

## Application and transports

- `main.py` starts Uvicorn with `backend.app.main:app`; host/port come from `backend/config.py` (defaults `0.0.0.0:8000`).
- `backend/app/core/application.py:607-608` creates one `AssistantPlatformRouter` and stores it in `app.state.router`.
- Routers are mounted below `/api` at `application.py:701-736`.
- Primary chat:
  - `POST /api/chat` returns an `AssistantResponse`.
  - `POST /api/chat/stream` returns SSE, but currently emits one completed `full` event rather than incremental tokens (`api/assistant.py`; `orchestration/presentation.py`).
- Events:
  - `GET /api/events/logs` returns recent command-log entries.
  - `WS /api/ws/events` registers with `EventService` and waits for client text to keep the connection open (`api/events.py:18-26`).
- Voice also exposes a wake-word WebSocket at `/api/ws/wake` plus HTTP STT/TTS and diagnostics endpoints in `api/voice.py`.
- Optional API-key middleware accepts `X-API-Key` for HTTP and an `api_key` query parameter for WebSockets (`core/auth_middleware.py:34-35`).

The current React frontend hardcodes port 8001 in `frontend/src/lib/api.js`, while backend configuration defaults to port 8000. The adapter must use an explicit configurable URL and a health probe; it must not copy either assumption.

## Request/response contract

`AssistantRequest` (`backend/app/models/assistant.py`) contains:

- `query` (1-10,000 characters), `mode` (`auto`, `conversation`, `decision`);
- optional `goal`, `constraints`, and arbitrary `context`;
- `session_id` (default `default-session`) and `metadata`.

`AssistantResponse` contains `answer`, mode, reasoning/confidence, processing time, sources, agent states, logs, arbitrary payload, and deterministic follow-up fields `expects_reply` and `followup_reason`.

For Capri, use a stable per-installation or user-selected session ID such as `capri-desktop:<opaque-id>`. Put embodiment facts in metadata/context, for example client version, input modality, foreground-app metadata, and personality settings. Do not encode secrets or raw screen content in logs/metadata.

## Orchestration and inference

- `AssistantPlatformRouter.orchestrate` is the public authority called by both chat transports.
- The observed tree contains an authoritative routing/execution pipeline under `backend/app/orchestration/`, including task interpretation, entity resolution, capability registry, execution engine, verification, provenance, tracing, and presentation.
- Conversation requests pass through `ConversationService` and the configured Hermes/LLM service rather than a client-selected model.
- The API starts a trace for each chat, records the completed response, and emits a `Chat response` event.

The Capri adapter should therefore call `/api/chat` or `/api/chat/stream`; it should not call Ollama directly and should not duplicate SILVIA's model/tool routing.

## Conversation and memory

- `session_id` is the transport key for ongoing conversation.
- `ConversationService` and `conversation_state.py` manage conversational state and follow-up behavior.
- The platform exposes history, sessions, facts, memory-provider health/timeline/relationships/search/store, project memory, semantic memory, knowledge graph, and Brain63 providers through service and API layers.
- SQLite-backed providers live under `backend/app/memory/`; legacy database code also exists under `backend/memory/`.

Capri must not preserve an independent `Brain.history` as authoritative memory. It may keep only transient UI state (the text currently shown, pending request ID, and last visual expression).

## Tools, actions, and approvals

- Capabilities are resolved/executed in SILVIA's orchestration and service layers (`capability_registry`, `capability_executor`, execution engine).
- Existing APIs/services cover desktop actions, system control, services, productivity, planner, memory, missions, hardware, web, and other domains.
- Safety, policy, approval, workflow, and execution-ledger services exist in `backend/app/services/`.

For integration, the returned assistant answer is display data—not an instruction to invoke `Hands.Do`. Approved tool execution occurs server-side. If SILVIA needs confirmation, use `expects_reply`/`followup_reason` and render an explicit approval prompt; never infer approval from Capri's personality text.

## Voice

- The backend supports provider-based STT/TTS, faster-whisper, Speaches-compatible STT/TTS, Piper TTS, Silero VAD, and an OpenWakeWord model.
- `api/voice.py` exposes transcription, synthesis/streaming or playback-related controls, provider/diagnostic status, and wake functions.
- The React `useVoiceLoop` documents a state machine from wake listening through capture, transcription, speaking, follow-up, and return to wake listening.

The V2 adapter can initially use typed chat plus Capri's current speech playback. The target state is SILVIA STT/TTS so voice shares the same assistant session and provider policy. Capri should retain only mic visualization, mouth animation, and audio playback.

## State and events

- `EventService` broadcasts platform events over `/api/ws/events` and keeps a recent log.
- Background loops in `application.py` cover agent polling, watch officer, reminder escalation, node probing, scheduled tasks, and reminders.
- Presence, watch, workspace, scheduled-task, and notification services are available.

V4/V5 should add a typed client-event contract rather than scraping event titles/details. Suggested event envelope fields: `schema_version`, `event_id`, `type`, `timestamp`, `session_id`, `severity`, `requires_attention`, and a bounded `payload`. Capri maps only an allowlist of event types to animation/UI reactions.
