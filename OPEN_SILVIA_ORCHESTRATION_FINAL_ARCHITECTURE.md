# OpenSILVIA Orchestration — Final Architecture (Phases 0–10)

Date: 2026-10-16
Baseline commit: `fe23e66`
Companion documents: `OPEN_SILVIA_ORCHESTRATION_AUDIT.md`,
`OPEN_SILVIA_ORCHESTRATION_REBUILD.md`,
`OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md`.

This document describes the orchestration as it actually exists after the rebuild,
and what legacy surface remains.

## 1. Request lifecycle

1. A chat request enters through `/api/chat` or `/api/chat/stream`, both handled by
   `AssistantPlatformRouter.orchestrate` (one entry point; streaming is a
   presentation mode, not a second pipeline).
2. A request-scoped trace is started and a typed `TaskRequest` is created.
3. `ConversationService.handle` / `handle_stream` run the shared pipeline.

## 2. Authoritative routing

- `backend/app/orchestration/task_interpreter.py` turns the normalized request into
  a typed intent + resolved entities.
- `backend/app/orchestration/authoritative_router.py` produces exactly one
  `AuthoritativeRoute`: resolved intent, registry-enforced eligible capability set,
  selected capability/plan, ambiguity, clarification requirement, scoped legacy
  family, and reason.
- `desktop_control` is owned here; `web_research` forces the web path through the
  scoped legacy `search_web` adapter; everything else is `legacy_fallback_required`
  with an explicit `legacy_family`.
- The social engine is skipped for explicit operational intents, so it cannot steal
  operational commands.

## 3. Task model

`backend/app/orchestration/task_models.py` defines `TaskRequest`, `TaskPlan`,
`TaskStep` (with lifecycle status, condition, dependencies, retry fields),
`ExecutionOutcome`, `VerificationOutcome`, and `TaskExecutionResult`.

## 4. Entity resolution

`backend/app/orchestration/entity_resolver.py` resolves apps, projects, nodes, and
services to canonical identities with explicit ambiguity candidates. Generic
references (`the Pi`, `the server`) surface as ambiguous rather than being guessed.

## 5. Capability registry

`backend/app/orchestration/capability_registry.py` plus
`backend/app/orchestration/capabilities/*` define **34** capabilities once, each with
input schema, executor adapter, risk, renderer, success contract, intent
eligibility, and verification policy. Planner and Hermes schemas are generated from
the registry.

## 6. Multi-step execution

`backend/app/orchestration/task_executor.py` validates a `TaskPlan` (unique IDs,
existing dependencies, no cycles, known capability, valid arguments, known
verification policy) and executes it with a deterministic dependency-aware
scheduler: ready-set execution, blocking of dependents on failure, conditional
no-op skipping, explicit retry, and a `TaskExecutionResult` aggregate. Prose is
never used to represent execution state.

## 7. Execution outcomes

Every tool call flows through `ConversationService._run_tool`, which returns a
structured result and attaches an `ExecutionOutcome`. A tool that raises becomes a
truthful failure response; a tool that returns `None` is an honest "not handled
here"; failures are never silently converted to chat.

## 8. Verification

`backend/app/orchestration/verification.py` declares a verification policy for every
registry capability (`required` / `optional` / `not_required` / `not_supported`),
runs an active check for `required` capabilities (app launch: spawn-accepted is
`unknown` unless a process checker confirms running), and adjusts response language
so certainty is never overstated.

## 9. Memory and context

`backend/app/orchestration/memory_provenance.py` tags memory with provenance,
stores structured user facts in a provenance-aware `memory_facts` table, resolves
deictic references before persistence, keeps assistant replies out of factual
recall, distinguishes provider failure from empty recall, isolates facts by session,
and bounds context injection.

## 10. Safety

The existing `SafetyEngine` gate still governs high-risk tools inside
`_run_tool_impl`. No migrated capability bypasses it, and its behaviour was not
weakened. The 45 high-risk branches remain behind it, unmigrated by design.

## 11. Tracing

`backend/app/orchestration/tracing.py` records a per-request trace: normalized
input, route classification, authoritative route, selected tools, execution
outcomes, verification, plan/step lifecycle events, fallbacks, winning handler, and
final provenance.

## 12. Remaining legacy adapter

The legacy `_run_tool_impl` dispatcher still holds **133** branches — exactly the
deferred capabilities inventoried in `OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md`
(70 awaiting structured-outcome registry migration, 18 awaiting verification design,
45 awaiting safety review). They execute through the explicit, trace-visible
`legacy_tool_adapter`, normalized into `ExecutionOutcome` at the `_run_tool`
boundary. `web_research` uses the legacy `search_web` executor. The legacy Hermes
loop remains only as a fallback planner/summarizer for unstructured input.

## Routing-mechanism inventory (Phase 10A)

| Mechanism | Classification | Notes |
|---|---|---|
| `AssistantPlatformRouter.orchestrate` | ACTIVE_REQUIRED | single entry point |
| Authoritative router | ACTIVE_REQUIRED | the one routing truth |
| Capability registry | ACTIVE_REQUIRED | single capability source |
| Task executor | ACTIVE_REQUIRED | multi-step engine |
| Verifier | ACTIVE_REQUIRED | postconditions |
| `command_router.classify` | ACTIVE_COMPATIBILITY | logging + legacy category gate; no longer the truth |
| `handle_stream` early interceptors | ACTIVE_COMPATIBILITY | shared gate helpers; reduced divergence |
| Legacy `_run_tool_impl` branches (133) | ACTIVE_COMPATIBILITY | deferred capabilities; cannot retire without migration |
| Planner regex chain | ACTIVE_COMPATIBILITY | still routes unmigrated families; scoped arg parsing retained |
| Migrated-capability `_run_tool` branches | DEAD (already removed) | removed in Phase 4A–4E; verified absent by test |
| Hermes execution loop | ACTIVE_COMPATIBILITY | demoted to fallback planner/summarizer |

## Legacy retirement status (Phase 10)

**PARTIAL — evidence-driven, intentionally conservative.**

- Done: migrated-capability duplication removed (verified by test); one authoritative
  routing path; legacy adapter surface explicitly bounded and trace-visible; Hermes
  no longer the authoritative execution state machine for validated plans; dead
  process-scan code removed.
- Deliberately not done (documented blocker): bulk decomposition of
  `ConversationService` (8.4k LOC) and planner (5.3k LOC), and removal of the 133
  legacy branches. These are the deferred + safety-review capabilities; removing
  them now would delete the only implementation of 133 live behaviours with no
  tested registry replacement, violating the rebuild's "retire only when the
  replacement is proven" rule. They remain bounded behind the legacy adapter.

## Architecture diagram

```mermaid
flowchart TD
    A[/chat and /chat/stream/] --> ORCH[AssistantPlatformRouter.orchestrate]
    ORCH --> TR[trace start + typed TaskRequest]
    TR --> INT[Task Interpreter]
    INT --> ER[Entity Resolver]
    ER --> AR[Authoritative Route one per request]

    AR -->|eligible set from registry| DEC{route}
    DEC -->|owned: desktop_control| MS{multi-step?}
    DEC -->|clarify| CLAR[Typed clarification - refuse to guess]
    DEC -->|web_research| WEB[Scoped legacy search_web adapter]
    DEC -->|legacy_fallback| LEG[Legacy tool adapter - 133 branches]

    MS -->|yes| EXEC[Task Executor: validate, schedule, deps, conditions]
    MS -->|no| RUN[_run_tool - capability registry]
    EXEC --> RUN

    RUN --> OUT[ExecutionOutcome: succeeded / failed / unknown / blocked]
    LEG --> OUT
    WEB --> OUT
    OUT --> VER[Verifier: VerificationOutcome]
    VER --> REND[Truthful renderer]
    REND --> RESP[Response + trace]

    SAFE[SafetyEngine gate] --- LEG
    MEM[Provenance memory: facts / tool-state / session-scoped] --- RUN
```
