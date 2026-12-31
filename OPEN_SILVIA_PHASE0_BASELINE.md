# OpenSILVIA Orchestration Rebuild — Phase 0 Baseline

Date: 2026-10-15  
Baseline commit: `fe23e66` (`main`, matching `origin/main`)  
Scope: observability and regression characterization only

## Gate result

Phase 0 passes its gate.

- The request lifecycle can be reconstructed from receipt through final provenance.
- The required routing matrix is deterministic.
- All new tests are isolated from desktop, filesystem, network, and model side effects.
- Every previously passing backend test still passes.
- The same two pre-existing failures remain and are documented below.
- No intentional routing, planning, execution, or verification behavior was changed.

## Request lifecycle as observed

### `POST /api/chat`

1. The API creates a request trace with a unique `trace_id` and transport `chat`.
2. `AssistantPlatformRouter.handle()` resolves conversation versus decision mode.
3. Conversation mode enters `ConversationService.handle()`; decision mode bypasses it.
4. The conversation service strips the wake prefix and records the normalized input.
5. `CommandRouter.classify()` records category, owner, confidence, and extracted intents.
6. Legacy interceptors run in their existing order: memory, presence, bespoke domain
   fast paths, entity handling, social routing, local command dispatch, Hermes,
   regex/LLM planning, verification guard, web generation, and final LLM fallback.
7. Planner tool decisions and arguments are recorded before execution.
8. The tool wrapper records a response, `None`, or raised exception without changing
   the legacy return contract.
9. Planner/Hermes fallthrough transitions are recorded when they occur.
10. The final response records the winning response title, provenance
    `chat.response`, and places the `trace_id` in `response.payload.trace_id`.

### `POST /api/chat/stream`

1. The streaming generator creates a request trace with transport `chat_stream`.
2. It calls `ConversationService.handle_stream()` directly. It does **not** call
   `AssistantPlatformRouter.handle()` and therefore does not run its mode-selection
   stage. This is a characterized transport divergence for Phase 1.
3. The streaming service independently repeats normalization, classification,
   interceptors, local dispatch, Hermes, planning, web handling, and LLM fallback.
4. Every SSE JSON event receives a top-level `trace_id`.
5. A `full` response also receives `response.payload.trace_id`.
6. Completion is recorded as `chat_stream.full`, `chat_stream.done`,
   `chat_stream.exhausted`, or `chat_stream.exception`.

## Trace model

Traces are stored in a thread-safe, bounded in-memory store (200 requests) and are
available at:

- `GET /api/observability/traces?limit=N`
- `GET /api/observability/traces/{trace_id}`

Each trace contains:

- raw and normalized input;
- transport and session ID;
- selected mode when the platform router is traversed;
- command-router category, owner, confidence, and intents;
- winning handler;
- selected tool names and arguments;
- execution outcomes (`response`, `none`, or `exception`);
- verification events;
- fallback transitions and reasons;
- final response provenance;
- a timestamped, ordered event list.

The store contains diagnostic data only. It does not influence orchestration.

## Required routing matrix

These values deliberately freeze current behavior, including defects, so future
phases can demonstrate intentional changes.

| Utterance | Command category / owner | Regex planner result |
|---|---|---|
| Open Fusion | application_control / Launcher | `open_target(Fusion)` |
| Launch Fusion | application_control / Launcher | `open_target(Fusion)` |
| Start Fusion | application_control / Launcher | `open_target(Fusion)` |
| Search for Fusion | web_search / WebSearch | `final` |
| Google Fusion | conversation / SocialEngine | `final` |
| Look up Fusion | web_search / WebSearch | `final` |
| What's new in Fusion? | conversation / SocialEngine | `final` |
| Open terminal | application_control / Launcher | `open_target(terminal)` |
| Search for Windows Terminal | web_search / WebSearch | `final` |
| Open my downloads folder | application_control / Launcher | `open_target(my downloads, folder)` |
| Find report.pdf | conversation / SocialEngine | `final` |
| Run python | application_control / Launcher | `open_target(python)` |
| Open Fusion and terminal | application_control / Launcher | two `open_target` calls |
| Open Fusion, then open terminal | application_control / Launcher | two calls; second target is incorrectly `then open terminal` |

## Failure semantics characterized

### Tool exception

An exception escaping the legacy implementation is recorded as
`tool.completed / exception` with the exception class and message, then re-raised.
Exceptions caught by the legacy implementation still become `None`; the wrapper
records the observable `none` result. This preserves behavior while making the
loss of error information visible.

### Tool returns `None`

The selected tool and arguments are retained and the execution outcome is `none`.
No success is inferred.

### Hermes tool returns `None`

Hermes records `hermes.tool_result / none`. Its current synthesis input still uses
the legacy prose marker `[tool-name: no result]`; this is evidence for Phase 6.

### Planner tool failure followed by fallback

When `_execute_plan()` returns `None`, the trace records a transition from
`planner_tool` to either web/LLM guard (non-stream) or web/streaming LLM (stream).
The streaming regression test proves the final winning handler is the LLM after a
selected `open_target` returns `None`.

### `/chat` versus `/chat/stream`

The transports use separate orchestration entry points. `/chat` traverses the
platform mode router; `/chat/stream` directly invokes the conversation service.
They also contain duplicated but non-identical interceptor sequences. Phase 0
records distinct transport and final provenance so Phase 1 can prove parity.

## Tests

New suite:

```text
python -m pytest backend/tests/test_orchestration_phase0.py -q
32 passed
```

Full backend suite after instrumentation:

```text
python -m pytest backend/tests -q
158 passed, 2 failed
```

The two failures exactly match the pre-Phase-0 baseline:

1. `test_order_log_and_delivery` performs a case-sensitive check for `delivered`
   while the response begins with `Delivered`.
2. `test_planner_hardware_import_routes[show bom status-list_imports]` exposes the
   known regex-precedence defect: `show bom status` selects `generate_bom` instead
   of `list_imports`.

No previously passing test regressed.

## Files added or changed

- `backend/app/orchestration/tracing.py`
- `backend/app/api/assistant.py`
- `backend/app/api/observability.py`
- `backend/app/orchestration/assistant_router.py`
- `backend/app/orchestration/execution_engine.py`
- `backend/app/services/conversation_service.py`
- `backend/tests/test_orchestration_phase0.py`
- `OPEN_SILVIA_PHASE0_BASELINE.md`

