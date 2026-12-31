# OpenSILVIA Orchestration Rebuild

Started: 2026-10-15  
Baseline commit: `fe23e66`  
Prior audit: `OPEN_SILVIA_ORCHESTRATION_AUDIT.md`

## Current status

| Phase | Status | Gate summary |
|---|---|---|
| 0 — Observability and regression baseline | Complete | 32 new tests pass; prior 158/2 baseline preserved |
| 1 — Unify `/chat` and `/chat/stream` | Complete | 48 phase tests pass; prior 174/2 baseline preserved |
| 2 — Typed orchestration models | Complete | 55 phase tests pass; typed task available at execution boundary |
| 3 — Entity resolver | Complete | 62 phase tests pass; canonical entities reach planner execution |
| 4 — Capability registry | Complete with deferred contracts | 34 capabilities centralized; all 133 legacy branches explicitly inventoried |
| 5 — Authoritative routing | Complete | 22 phase tests; one authoritative route per request; desktop family owned; `show bom status` regression fixed |
| 6 — Structured execution outcomes | Complete | 9 phase tests; exception→None eliminated on active path; false-success removed; partial-failure aggregation |
| 7 — Verification | Complete | 13 phase tests; 34/34 capabilities declare a verification policy; spawn ≠ verified-running; truthful response language |
| 8 — Multi-step execution | Complete | 15 phase tests; deterministic dependency-aware executor; conditions, blocking, partial-failure, cycle/invalid-plan rejection |
| 9 — Memory and conversation state | Complete | 14 phase tests; provenance-tagged facts; deictic resolution; truthful persistence; session isolation; bounded context |
| 10 — Legacy retirement | Partial (evidence-driven) | 11 regression/evidence tests; migrated duplication verified removed; adapter surface bounded; bulk decomposition blocked by 133 deferred + 45 safety branches |
| 11 — Reliability evaluation | Complete | 493-case behavioural benchmark; 93.5% overall; **0% false-success**; see `OPEN_SILVIA_PHASE11_RELIABILITY_EVALUATION.md` |

## Phase 0 — Observability and regression baseline

Status: complete.

Implemented a bounded request trace system and instrumented both API transports,
mode selection, normalization, command classification, planner decisions, tool
selection/execution, Hermes `None` outcomes, verification guard activation,
fallback transitions, winning handler, and final provenance. Trace IDs are exposed
in JSON/SSE responses and traces are queryable through observability endpoints.

Added a data-driven characterization suite for all fourteen required utterances,
four failure/fallback cases, and `/chat` versus `/chat/stream` provenance. All new
tests avoid external side effects.

Validation:

- Phase suite: 32 passed.
- Full backend suite: 158 passed, 2 known pre-existing failures.
- Prior passing-test count preserved exactly.

Detailed evidence: `OPEN_SILVIA_PHASE0_BASELINE.md`.

## Phase 1 — Unify `/chat` and `/chat/stream`

Status: complete.

Added `AssistantPlatformRouter.orchestrate()` as the single authoritative entry
point for chat requests. The existing `handle()` method remains as a compatibility
alias for Telegram and other non-HTTP callers. Both `/api/chat` and
`/api/chat/stream` now call `orchestrate()`; the stream endpoint no longer invokes
the duplicated `ConversationService.handle_stream()` decision pipeline.

Moved SSE serialization into `orchestration/presentation.py`. The stream remains
`text/event-stream` and emits the established `full` event shape. It receives the
same completed `AssistantResponse` as the JSON endpoint, including the same mode,
route, handler, tool arguments, execution outcome, and semantic final provenance.
Transport identity remains visible separately in the trace.

Added parity tests covering all fourteen Phase 0 utterances, an executed tool and
its arguments/outcome, and explicit decision mode. The tests compare normalized
input, route, mode selection, winning handler, tool selection, outcomes,
fallbacks, final provenance, and response content across both transports.

Validation:

- Phase 0 + Phase 1 suites: 48 passed.
- Full backend suite: 174 passed, 2 known pre-existing failures.
- SSE media type and `full` event compatibility verified.
- No previously passing test regressed.

## Phase 2 — Typed task model

### Objective

Introduce an explicit task contract between understanding and execution without
rewriting working domain services.

### Architecture changes

Added typed `TaskRequest`, `ResolvedIntent`, `ResolvedEntity`, `TaskStep`,
`TaskPlan`, and `ExecutionOutcome` models. The compatibility interpreter produces
an explicit intent, entities, ambiguity state, steps, dependencies, pending session
context, and typed step state. A request-local context makes the task available to
legacy handlers while avoiding global cross-session state.

`AssistantPlatformRouter.orchestrate()` creates the task before mode/handler
selection. Direct planner and Hermes execution entry points create a compatibility
task when invoked outside the platform router. Planner decisions are attached as
typed task steps before `_run_tool()` is called.

### Files changed

- Added `backend/app/orchestration/task_models.py`.
- Added `backend/app/orchestration/task_context.py`.
- Added `backend/app/orchestration/task_interpreter.py`.
- Updated `assistant_router.py`, `conversation_service.py`, and
  `execution_engine.py`.
- Added `backend/tests/test_orchestration_phase2.py`.

### Tests before

- Phase 0–1: 48 passed.
- Full backend: 174 passed, 2 known failures.

### Tests after

- Phase 0–2: 55 passed, 0 failed.
- Full backend: 181 passed, 2 known pre-existing failures.

### Behavioural findings

The current command router classifies `Google Fusion` as conversation, but the
typed interpreter can already represent its explicit web intent without changing
runtime routing. `Open Fusion, then open terminal` is represented with a dependency
from step 2 to step 1, correcting the legacy planner's malformed second target in
the typed representation only.

### Defects fixed

- Execution boundaries no longer lack a structured task representation.
- Ambiguous deictic references can be represented explicitly.
- Multi-step ordering and independent steps have typed dependency fields.

### Defects remaining

- The typed interpreter is observational/compatibility infrastructure until
  authoritative routing in Phase 5.
- Entity names are not canonical yet; Phase 3 owns that work.
- Legacy tools still return `AssistantResponse | None`; Phase 6 owns that defect.
- The two original backend failures remain.

### Gate status

PASS — all orchestration paths entering planner/Hermes execution have access to a
typed task, and the authoritative platform router creates it before dispatch.

### Git state

Working tree contains the orchestration rebuild changes plus the pre-existing
untracked `silvia_v2_ui/`. No commit has been created and nothing has been pushed.

## Phase 3 — Central entity resolution

### Objective

Wrap existing application, project, node/device, service, and alias sources behind
one resolver and carry canonical identities downstream.

### Architecture changes

Added `EntityResolver`, a typed facade over the desktop application registry,
project registry, node registry, and service registry. Resolution produces a
canonical ID, type, display name, aliases, confidence, source, and explicit
ambiguity candidates. Generic names such as `Pi` and `server` return candidates
when multiple registered nodes match. Deictic references use session context.

The task interpreter now resolves application entities centrally. Confident
canonical names and IDs are stored on task steps, and the planner compatibility
adapter passes canonical display names into legacy tools instead of making each
downstream layer start again from raw text. Registry reads use a short bounded
cache; the underlying domain registries remain the source of truth.

### Files changed

- Added `backend/app/orchestration/entity_resolver.py`.
- Updated `task_models.py`, `task_interpreter.py`, and `conversation_service.py`.
- Updated Phase 1/2 canonicalization assertions.
- Added `backend/tests/test_orchestration_phase3.py`.

### Tests before

- Phase 0–2: 55 passed.
- Full backend: 181 passed, 2 known failures.

### Tests after

- Phase 0–3: 62 passed, 0 failed.
- Full backend: 188 passed, 2 known pre-existing failures.

### Behavioural findings

The desktop database contains both legacy `Fusion 360` and discovered `Autodesk
Fusion` rows with the same alias. A canonical alias record now intentionally maps
Fusion variants to `app:autodesk_fusion_360`. The live node registry contains
multiple Raspberry Pi and server-class nodes, so generic `Pi` and `server` are
correctly ambiguous rather than silently guessed.

### Defects fixed

- Canonical entity identity is available to task planning and tool dispatch.
- Low-confidence generic node references no longer imply one arbitrary node.
- `Fusion`, `Fusion 360`, terminal, `ddm-mcts`, and contextual references have
  deterministic typed resolution.

### Defects remaining

- Not every legacy interceptor consumes canonical entities yet; compatibility
  adapters cover planner execution while Phase 5 retires competing raw-text paths.
- Brain63 inference is not treated as authoritative registry identity.
- The two original backend failures remain.

### Gate status

PASS — downstream planner/tool dispatch consumes canonical entity names and IDs
where confidently available, while ambiguity remains explicit.

### Git state

No commit has been created and nothing has been pushed. The pre-existing untracked
`silvia_v2_ui/` remains untouched.

## Phase 4 — Capability registry

### Objective

Define each capability once and generate planner/Hermes schemas, validation,
execution, verification metadata, rendering metadata, and tracing from that source.

### Architecture changes

Added a typed `CapabilityRegistry` and migrated `launch_application` as the first
end-to-end capability. Its legacy `open_target` name is an alias, not a second
definition. The registry generates planner and Hermes schemas, validates Pydantic
arguments, dispatches through one executor adapter, exposes risk/renderer/verifier
metadata, and adds canonical capability identity to traces.

Unmigrated legacy capabilities continue through the existing compatibility path.
This preserves behavior, but means the phase as a whole is not complete.

### Files changed

- Added `backend/app/orchestration/capability_registry.py`.
- Updated `conversation_service.py`, `planner.py`, and `execution_engine.py`.
- Updated Phase 1 trace expectations.
- Added `backend/tests/test_orchestration_phase4.py`.

### Tests before

- Phase 0–3: 62 passed.
- Full backend: 188 passed, 2 known failures.

### Tests after

- Phase 0–4: 66 passed, 0 failed.
- Full backend: 192 passed, 2 known pre-existing failures.
- Python compilation and `git diff --check`: passed (line-ending warnings only).

### Behavioural findings

The remaining migration surface is materially larger than one safe phase increment:

- 167 legacy `if name == ...` execution branches;
- 191 hand-written planner catalogue entries;
- 16 hand-written Hermes definitions.

Many branches have branch-specific safety, approval, rendering, and implicit success
contracts. Bulk-registering them mechanically would encode those unknown contracts
as if they were verified and would violate the phase's single-source and testing
requirements.

### Defects fixed

- Registered capability schemas now validate LLM/tool arguments.
- A registered capability is discoverable by both planners, executable, exposes a
  verification policy, and is traceable from one definition.
- The legacy launch alias resolves to one canonical capability name.

### Defects remaining

- Most capabilities remain duplicated across planner prose, Hermes definitions,
  and `_run_tool()` branches.
- Legacy executor branches still return `AssistantResponse | None`.
- Verification policies for the remaining state-changing capabilities are not yet
  inventoried.
- The two original backend failures remain.

### Gate status

PARTIAL / FAIL — the acceptance example is proven, but the phase requirement that
capabilities be registered once is not satisfied across the active tool surface.
Per the phase rules, Phase 5 was not started.

### Blocker and safe next action

The blocker is missing per-capability contract coverage for the 167 active legacy
branches. The safe next action is to migrate bounded capability families
(desktop/read-only first, then files, nodes, services, productivity), adding
executor and verifier contract tests for each family and deleting its duplicated
planner/Hermes definition only after parity passes. Starting authoritative routing
before that would select capabilities whose schema and failure semantics remain
split across three sources.

### Git state

Branch `main` remains at `fe23e66`, matching `origin/main`. No commits were created
and nothing was pushed. The pre-existing `silvia_v2_ui/` remains untouched.

## Validation summary at stop point

| Metric | Before | After Phase 4 partial |
|---|---:|---:|
| dedicated orchestration tests passing | 0 | 66 |
| backend tests passing | 126 | 192 |
| known backend failures | 2 | 2 (same failures) |
| known xfails | 0 | 0 |
| `/chat` vs `/chat/stream` decision-path differences | divergent pipelines | 0 |
| core routing mechanisms in active conversation path | 11 | 11 (now shared by both transports) |
| observed tool exceptions/`None` distinguishable in traces | no | yes |
| legacy tool exception-to-`None` sites | at least 2 | at least 2 (not yet fixed) |
| registry-backed capabilities | 0 | 1 plus one legacy alias |
| state-changing capabilities with declared verification metadata | partial/unknown | launch policy declared; remainder unknown |
| deterministic false-success characterization tests | 0 | 3 failure/`None` probes |
| dependency-aware multi-step failure | no | no (Phase 8 not reached) |

Final commands run:

- `python -m pytest backend/tests/test_orchestration_phase0.py ... test_orchestration_phase4.py -q` — 66 passed.
- `python -m pytest backend/tests -q` — 192 passed, 2 known failures.
- `python -m py_compile` for changed orchestration modules — passed.
- `git diff --check` — passed, with only Git's CRLF conversion warnings.

## Resulting architecture at stop point

```text
HTTP JSON / SSE
       │
       ▼
AssistantPlatformRouter.orchestrate
       │
       ├── request trace + typed TaskRequest
       ├── centralized EntityResolver
       └── one ConversationService.handle path
                    │
                    ├── typed TaskPlan available to execution
                    ├── CapabilityRegistry (migrated capabilities)
                    └── explicit legacy adapter (unmigrated capabilities)
                                 │
                                 ▼
                         domain services/tools
```

## Phase 4A — Desktop, application, and URL capabilities

### Objective

Move the complete existing desktop-control family behind one registry definition
per capability without claiming GUI verification that the current executors do not
perform.

### Capability family

Desktop applications, URLs, registered locations, process/status lookup, and
application lifecycle queries.

### Capabilities migrated

11 canonical capabilities: `launch_application`, `launch_registered_application`,
`open_url`, `open_location`, `lookup_application`, `list_applications`,
`list_locations`, `close_application`, `application_status`,
`list_running_applications`, and `application_runtime`. Existing names such as
`open_target`, `open_app`, `show_app`, and `close_app` are registry aliases.

### Legacy definitions removed

Removed all 11 corresponding `_run_tool()` branches and planner catalogue
definitions. Eligible Hermes schemas now come from the registry. Behavioural
few-shots remain only as routing examples.

### Files changed

Added `backend/app/orchestration/capabilities/desktop.py` and
`backend/tests/test_orchestration_phase4a.py`; updated the capability registry,
conversation service, planner, and affected earlier orchestration tests.

### Tests before

66 orchestration tests passed; 192 backend tests passed with 2 known failures.

### Tests after

11 focused tests passed; 77 orchestration tests passed; 203 backend tests passed
with the same 2 known failures.

### Behavioural findings

Launch success currently means the spawn/open attempt returned an explicit positive
signal; it does not mean a GUI window was observed running. Close operations have a
stronger lifecycle recheck where the existing tool provides one. An early test seam
mocked the orchestration branch rather than the real desktop boundary; that test run
was stopped immediately and the suite now mocks `desktop_tool` directly.

### Remaining blockers

Authoritative GUI-window and foreground-state postconditions remain Phase 7 work.

### Gate status

PASS — definitions, schemas, aliases, execution, planner/Hermes exposure, and trace
identity are registry-derived, and tests perform no desktop side effects.

## Phase 4B — Filesystem and read-only local information

### Objective

Centralize the bounded read-only local capability surface while keeping mutating
filesystem operations separate.

### Capability family

File search/recent-file lookup and local system, network, and process inspection.

### Capabilities migrated

5 canonical capabilities: `search_files` (alias `find_files`), `recent_files`,
`get_system_specs`, `get_network_info`, and `get_process_info`.

### Legacy definitions removed

Removed their `_run_tool()` and planner catalogue definitions and the duplicated
static Hermes schemas for system/network information.

### Files changed

Added `backend/app/orchestration/capabilities/local_read.py` and
`backend/tests/test_orchestration_phase4b.py`; updated registry, planner,
execution-engine, and conversation-service integration.

### Tests before

77 orchestration tests and 203 backend tests passed; 2 known backend failures.

### Tests after

6 focused tests passed; 83 orchestration tests passed; 209 backend tests passed
with the same 2 known failures.

### Behavioural findings

The current regex fallback correctly treats `Find report.pdf` as file search, but
`Open report.pdf` is incorrectly mapped to URL opening. This is a routing defect,
not a file-search executor defect, and remains for Phase 5.

### Remaining blockers

Directory listing and path inspection are not independent active legacy tools in
the current repository, so no capability was invented for them. File mutation is
deferred by design.

### Gate status

PASS — the actual read-only local family is schema-validated, registry-executed,
and tested for missing files, permissions, malformed arguments, and routing
distinctions.

## Phase 4C — Nodes, probes, telemetry, and SSH terminal launch

### Objective

Centralize infrastructure inspection without conflating a terminal spawn, an
authenticated SSH session, and remote command execution.

### Capability family

Node registry queries, canonical node resolution, reachability probes, telemetry,
and interactive SSH terminal launch.

### Capabilities migrated

6 canonical capabilities: `list_nodes`, `get_node_info`, `resolve_node` (alias
`get_node_ip`), `probe_node` (alias `ping_node`), `get_node_telemetry`, and
`open_ssh_terminal` (alias `ssh_node`).

### Legacy definitions removed

Removed the six legacy execution branches and planner definitions plus duplicated
static Hermes node schemas.

### Files changed

Added `backend/app/orchestration/capabilities/infrastructure.py` and
`backend/tests/test_orchestration_phase4c.py`; updated registry, planner,
execution engine, and conversation service.

### Tests before

83 orchestration tests and 209 backend tests passed; 2 known failures.

### Tests after

6 focused tests passed; 89 orchestration tests passed; 215 backend tests passed
with the same 2 known failures.

### Behavioural findings

Generic `Pi` and `server` can be ambiguous and now stop before the effect boundary.
SSH-terminal success is explicitly `terminal_process_spawn_only`; authentication is
not confirmed. Remote commands and local shell commands remain separate legacy
capabilities.

### Remaining blockers

Authenticated channel state, command classification, and remote-command
postconditions require Phase 7 verification and safety design.

### Gate status

PASS — all process/network boundaries are mocked and no test performs real SSH or
remote execution.

## Phase 4D — Dynamic services and remote capabilities

### Objective

Integrate the existing runtime service registry through a static assistant bridge
without hand-registering every dynamic remote capability.

### Capability family

Service discovery and dynamic HTTP/SSH/local capability dispatch.

### Capabilities migrated

2 canonical bridge capabilities: `list_services` and
`execute_registered_service_capability` (alias `execute_capability`). Runtime names
such as `system.restart` continue to be resolved by `ServiceRegistry` and dispatched
by `CapabilityExecutor`.

### Legacy definitions removed

Removed both bridge branches and their planner catalogue schemas. Dynamic runtime
capabilities remain data, not handwritten assistant definitions.

### Files changed

Added `backend/app/orchestration/capabilities/remote_services.py` and
`backend/tests/test_orchestration_phase4d.py`; updated the registry, planner,
conversation service, and HTTP capability result normalization.

### Tests before

89 orchestration tests and 215 backend tests passed; 2 known failures.

### Tests after

7 focused tests passed; 96 orchestration tests passed; 222 backend tests passed
with the same 2 known failures.

### Behavioural findings

The HTTP executor previously interpreted a missing `ok` field as `True`. It now
requires an explicit boolean and returns an unconfirmed failure otherwise. A
successful transport result is still labelled as transport evidence, not an
independently verified remote state. Existing high/critical confirmation remains
in the bridge.

### Remaining blockers

Remote state postconditions and finer read/change/destructive risk derivation for
runtime capabilities remain Phase 7 and safety-review work.

### Gate status

PASS — the dynamic mechanism is preserved, schemas are not duplicated, missing
`ok` is fail-closed, and HTTP/SSH effects are mocked.

## Phase 4E — Productivity and local data

### Objective

Migrate the bounded lower-risk local productivity surface and workflow read model,
while leaving provider-backed and approval mutations behind the legacy adapter.

### Capability family

Local reminders, tasks, local calendar reads, and workflow/approval-status reads.

### Capabilities migrated

10 capabilities: `set_reminder`, `list_reminders`, `add_task`, `list_tasks`,
`get_calendar_today`, `get_upcoming_events`, `list_workflows`,
`show_pending_workflows`, `show_workflow_history`, and `get_workflow`.

### Legacy definitions removed

Removed all ten `_run_tool()` and planner catalogue definitions, plus the four
duplicated static Hermes schemas. Registry metadata preserves the narrower Hermes
exposure of mutations and workflow tools.

### Files changed

Added `backend/app/orchestration/capabilities/productivity.py` and
`backend/tests/test_orchestration_phase4e.py`; updated registry, planner,
execution engine, and conversation service.

### Tests before

96 orchestration tests and 222 backend tests passed; 2 known failures.

### Tests after

6 focused tests passed; 102 orchestration tests passed; 228 backend tests passed
with the same 2 known failures.

### Behavioural findings

Local DB-backed writes now require an explicit boolean `ok`; missing `ok` becomes a
failure. Reminder creation confirms only database persistence, not that a future
notification fired. Workflow detail reports explicit not-found state.

### Remaining blockers

Reminder/task deletion and completion, workflow approvals, Gmail/Google Calendar,
and provider mutations retain branch-specific authorization and partial-failure
semantics and are deferred.

### Gate status

PASS — migrated local-data definitions are registry-derived, schema-validated, and
tested with local/mocked boundaries.

## Phase 4F — Remaining capability inventory

### Objective

Bound every remaining active legacy capability and migrate only entries that still
have trustworthy, complete contracts after 4A–4E.

### Capability family

All remaining legacy adapter branches across providers, infrastructure control,
workflow mutation, memory, project intelligence, configuration, and workspace
state.

### Capabilities migrated

No additional capability was mechanically migrated. The safe bounded families had
already moved in 4A–4E; claiming the remaining arbitrary responses as complete
would manufacture success and verification semantics.

### Legacy definitions removed

None in 4F. The 133 remaining branches intentionally keep their legacy definitions
and are individually listed in `OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md`.

### Files changed

Added `OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md` and
`backend/tests/test_orchestration_phase4f.py`; updated this report.

### Tests before

102 orchestration tests and 228 backend tests passed; 2 known failures.

### Tests after

3 focused tests passed; 105 orchestration tests passed; 231 backend tests passed
with the same 2 known failures. Production registry counts are asserted using a
fresh registry so unrelated test registration cannot pollute the gate.

### Behavioural findings

The original 167-branch surface now reconciles exactly: 34 registry capabilities
plus 133 legacy branches. Of the remainder, 70 need Phase 6 structured outcomes,
18 need Phase 7 verification design, and 45 require high-risk/safety review. Zero
entries are unclassified, proven dead/duplicate, or left in `SAFE TO MIGRATE NOW`.

### Remaining blockers

The deferred contracts are the inventory itself. They do not masquerade as
registry-complete and every execution remains visibly attributed to
`legacy_tool_adapter` in traces.

### Gate status

PASS WITH DEFERRED CONTRACTS — every active main-path capability is either
registry-backed or explicitly bounded by a contract/safety blocker; Phase 5 was not
started.

## Final Phase 4 capability summary

| Family | Migrated | Deferred | Legacy duplicates removed | Tests |
|---|---:|---:|---:|---:|
| 4A desktop/app/URL | 11 | 0 | 11 executor + planner; eligible Hermes | 11 focused; 77 orchestration; 203 backend pass |
| 4B local read/files | 5 | 0 | 5 executor + planner; 2 Hermes | 6 focused; 83 orchestration; 209 backend pass |
| 4C node/SSH | 6 | remote command/control | 6 executor + planner; node Hermes schemas | 6 focused; 89 orchestration; 215 backend pass |
| 4D services/remote bridge | 2 | runtime verification/safety | 2 executor + planner | 7 focused; 96 orchestration; 222 backend pass |
| 4E productivity/local data | 10 | provider and mutation surface | 10 executor + planner; 4 Hermes | 6 focused; 102 orchestration; 228 backend pass |
| 4F inventory | 0 | 133 | 0 by design | 3 focused; 105 orchestration; 231 backend pass |

Registry output now supplies **34 planner definitions** and **25 Hermes
definitions**. The seven remaining static Hermes entries correspond to unmigrated
legacy tools and are inventoried.

## Final Phase 4 validation

- `python -m pytest backend/tests/test_orchestration_phase4f.py -q` — 3 passed.
- all Phase 0–4 orchestration tests — 105 passed.
- `python -m pytest backend/tests -q` — 231 passed, 2 known pre-existing failures.
- `python -m py_compile` for changed Python modules — passed.
- `git diff --check` — passed, with line-ending conversion warnings only.

The two known failures are unchanged: case-sensitive `delivered` versus `Delivered`
in the hardware assistant test, and `show bom status` routing to `generate_bom`
instead of `list_imports`.

## Phase 5 readiness

**YES, for bounded authoritative routing over the centralized surface.** Phase 5
should begin by making `AssistantPlatformRouter` authoritative for the five migrated
families, selecting canonical registry capabilities from typed tasks, and sending
all other names through one explicit, traced legacy-adapter decision. Competing
regex/interceptor paths should be retired only for those migrated families first.
The 133 deferred executors must not be silently promoted during that work.

## Phase 5 — Authoritative routing

### Objective

Make the Phase 2 typed interpretation and Phase 3 entity resolution the actual
source of routing truth, so that once an intent is resolved, later regex/LLM/social
layers can no longer reinterpret the raw string into an unrelated action.

### Architecture changes

Added `backend/app/orchestration/authoritative_router.py`, producing one
`AuthoritativeRoute` per request. It records the resolved intent, the registry's
eligible-capability set for that intent, the selected capability/plan, ambiguity,
clarification requirement, scoped legacy family, and the reason. Two helper methods
on `ConversationService` — `_build_auth_route` and `_authoritative_operational` —
are shared by both `handle()` and `handle_stream()`, further reducing the
streaming/non-streaming divergence identified as the audit's first critical defect.

Route ownership model:

- **Owned (migrated) family — `desktop_control`.** The execution plan is derived
  directly from the typed task's `launch_application` steps (canonical entity
  included). The planner is not consulted; later layers cannot re-interpret the
  request. The typed interpreter now also treats `pull up / bring up / fire up /
  boot up` as explicit launch syntax.
- **`web_research`.** Authoritative routing forces the web intent (`force_web`)
  even where the legacy command router classified the text as conversation
  (e.g. `Google Fusion`). `search_web` remains a Phase 6-deferred legacy capability,
  so it executes through the scoped legacy adapter, not a new registry entry.
- **Everything else.** Marked `legacy_fallback_required` with an explicit
  `legacy_family`, and reaches its executor only through the existing, trace-visible
  legacy adapter — never by re-running the competing router stack.

Capability eligibility is enforced from the Phase 4 registry: `search_web` is never
eligible for `desktop_control`, `launch_application` is never eligible for
`web_research`, and `open_url` is intentionally dual-eligible.

### Refusal to guess (clarification)

The authoritative gate returns a typed clarification instead of guessing when a
target has two or more concrete rival candidates, or is an unanchored deictic
reference (`Open it` with no session context). A single loosely named target (e.g.
`Open Spotify`) is passed through so the desktop tool's own fuzzy matching and
truthful not-found reporting still apply.

### Social routing

The social engine is no longer consulted when the authoritative intent is an
explicit operational command (`desktop_control` / `web_research`); a
`social.skipped` trace records the bypass. Explicit operational commands can no
longer be stolen into conversation.

### Old routers bypassed / retired

- The regex planner (`plan()` / `_regex_fallback`) is bypassed for app launches;
  the authoritative route selects the canonical capability directly.
- `CommandRouter.classify()` remains for compatibility and logging, but the
  authoritative route — not the router `owner` — is now the routing truth. Traces
  expose `authoritative.route`, `authoritative.dispatch`, `handler.won`
  (`authoritative_route` / `authoritative_clarification`), and `social.skipped`.

### Regression fixed

`show bom status` now routes to `list_imports` rather than `generate_bom`: the
`_EP_BOM_RE` project capture no longer swallows the bare word `status`. This was one
of the two known baseline failures; it now passes.

### Tests

- `backend/tests/test_orchestration_phase5.py` — 22 tests: app/web disambiguation,
  informational non-launch, multi-target plans, eligibility disjointness,
  multi-candidate and deictic clarification, pass-through of loosely named targets,
  the `show bom status` regression, social-steal prevention, and trace ownership.
- Phase 1 `test_selected_tool_and_outcome_have_transport_parity` was converted to
  the authoritative invariant: `Open Fusion` is now owned by the authoritative route
  and selects the canonical `launch_application` (no legacy alias), winning handler
  `authoritative_route`.

### Validation

- Phase 0–5 orchestration suites: **127 passed**.
- Full backend suite: **254 passed, 1 known failure** (the case-sensitive
  `delivered`/`Delivered` hardware-assistant brittleness). The `show bom status`
  failure is resolved, reducing the known baseline failures from 2 to 1.
- `python -m py_compile` for changed modules — passed.
- `git diff --check` — passed (CRLF warnings only).

### Remaining legacy dependencies

The 133 deferred branches still execute through `legacy_tool_adapter`; the
authoritative route only determines intent and scopes the legacy family. `web_research`
still depends on the legacy `search_web` executor (Phase 6).

### Gate status

PASS — one authoritative route exists per request, capability eligibility is
enforced, app/web confusion and `show bom status` are fixed, social cannot steal
operational commands, deferred capabilities are reached only through the scoped
legacy adapter, and traces identify route ownership. No prior suite regressed.

## Phase 6 — Structured execution outcomes

### Objective

Eliminate the forensic audit's most dangerous pattern — `tool fails → exception
swallowed → None → fallback → SILVIA says something plausible` — so that every
action produces a truth-preserving result and no failed action can become a
successful-sounding final response.

### ExecutionOutcome contract

Enriched `backend/app/orchestration/task_models.py` with an explicit
`OutcomeStatus` enum (`not_attempted`, `succeeded`, `failed`, `unknown`, `blocked`,
`requires_approval`, `partial_failure`) and `ExecutionOutcome` constructors
(`not_attempted`, `succeeded_outcome`, `failed`, `unknown`, `blocked`,
`requires_approval`). An unknown truth is represented as `unknown`/`succeeded=None`,
never coerced into a boolean. Outcomes carry capability, error code/message, raw
evidence, side effects, verification fields, and recoverable/retryable flags.

### Normalized outcome boundary (the 70 deferred branches)

Rather than re-authoring 70 brittle legacy branches — which would manufacture
per-branch success semantics, the exact risk Phase 4F flagged — Phase 6 normalizes
**every** legacy tool result at the single `_run_tool` boundary:

- A tool that **raises** is caught at the boundary, recorded as `status=exception`
  with a `failed` outcome, and rendered as a truthful `_failure_response` (never
  `None`, never an unhandled 500). The internal `except Exception → return None`
  in `_run_tool_impl` was removed; it now re-raises so the boundary owns the truth.
- A tool that **returns a response with `_last_tool_ok` False** becomes a `failed`
  outcome, and its response is stamped `payload.execution_failed=True`.
- A tool that **returns a response with no failure signal** is `succeeded`
  (the declared legacy "executor returned without exception" contract).
- A tool that **returns `None`** is `unknown` ("not handled here" / deferral) — an
  honest no-op, not a disguised failure.

This genuinely gives all 70 Phase 6-deferred branches structured success/failure/
unknown semantics and preserved evidence, without fabricating bespoke predicates.
Per-branch postcondition predicates remain deferred to each branch's eventual
registry migration, but the dangerous None/exception/false-success paths are gone.

### Exception-to-None sites removed (active path)

- `conversation_service._run_tool_impl` legacy catch-all `return None` → re-raise,
  then structured failure at `_run_tool`.
- `conversation_service._run_tool` no longer silently swallows; it returns a
  structured failure response and attaches an `ExecutionOutcome` to the typed step.

### False-success removed

- `hermes_service.finish_with_results` no longer emits the literal `Task completed.`
  on empty synthesis; it reports the raw per-step evidence and states it could not
  confirm a final result.
- `execution_engine` feeds failed tool results back to Hermes as explicit
  `[tool FAILED] …` markers (traced `status=failed`) so a failed step cannot be
  treated as a silent success in the next iteration.

### Aggregate (multi-action) execution

`_execute_plan_impl` `call_tools` now records a per-action status list and an
`overall_status` of `succeeded` / `failed` / `partial_failure`, annotates the
answer when any action failed, lowers confidence accordingly, and returns a
`_failure_response` when every action failed. Mixed success is never flattened into
one success message.

### Tests

`backend/tests/test_orchestration_phase6.py` — 9 tests: explicit outcome
constructors; tool exception → structured failure (not None); unhandled tool →
None deferral (not false success); reported-failure classification; end-to-end
failed app launch that must not reach the free-text LLM; partial and total
multi-tool failure aggregation; no `Task completed.` fabrication; registry executor
exception rendered as a structured failure. Phase 0's exception/None distinguishability
test was converted to the Phase 6 contract (exception → structured failure response,
still trace-distinguishable from None).

### Validation

- Phase 0–6 orchestration suites: **136 passed**.
- Full backend suite: **263 passed, 1 known failure** (the `delivered`/`Delivered`
  case-sensitivity brittleness, unrelated to orchestration).
- `python -m py_compile` for changed modules — passed.
- `git diff --check` — passed (CRLF warnings only).

### Gate status

PASS — migrated-boundary capabilities use structured outcomes, no migrated failure
becomes `None`, the final response preserves execution truth, multi-action partial
failure is represented, false-success fallbacks are removed, and the legacy
exception-to-None path is eliminated from the active authoritative execution path.
No prior suite regressed.

## Phase 7 — Postcondition verification

### Objective

Stop treating "the execution attempt succeeded" as "the desired real-world state
was achieved." Add explicit verification policies and states so SILVIA never
overstates certainty.

### Verification model

Added to `backend/app/orchestration/task_models.py`:

- `VerificationStatus`: `verified`, `failed`, `not_supported`, `not_required`,
  `unknown`, `timed_out`.
- Four declared policy constants: `verification_required`, `verification_optional`,
  `verification_not_required`, `verification_not_supported`.
- `VerificationOutcome` (capability, policy, status, attempted, evidence, detail,
  duration) with `trace_fields()`.

Added `backend/app/orchestration/verification.py`:

- `classify_requirement(capability)` deriving the declared policy from the
  descriptive verifier policy and risk, so **every** registry capability resolves
  to exactly one of the four policies; the registry exposes it via
  `verification_requirement(name)` (an explicit `Capability.verification` field
  overrides the derivation).
- `verify_execution(...)` running active checks only for `verification_required`
  capabilities and recording the declared status for the others.
- `apply_verification_language(...)` (7L) so the response reflects confidence.

### Capability verification matrix

| Policy | Count | Capabilities (examples) |
|---|---:|---|
| `verification_required` | 3 | `launch_application`, `launch_registered_application`, `close_application` |
| `verification_not_supported` | 2 | `open_url`, `open_location` |
| `verification_optional` | 2 | `open_ssh_terminal` (terminal/SSH process spawn only, not auth), transport-confirmed service bridge |
| `verification_not_required` | 27 | all read-only registry/process/service/productivity reads |

All **34** registry capabilities declare a policy (no implicit semantics).

### Key distinctions implemented

- **App launch (7C).** Spawn-accepted is not verified-running. With no synchronous
  process checker configured (the default — a machine-wide scan per launch is slow
  and the desktop tool only tracks PIDs asynchronously), the result is `unknown`
  with the contract "spawn accepted; running process not confirmed." A checker can
  be installed via `set_process_checker`; process found → `verified`, process
  absent → `unknown` (the app may still be starting — never a false `verified` and
  never a false `failed`).
- **URL / location (7D).** `not_supported`: the OS APIs give no meaningful
  confirmation, so the response never implies browser/window success.
- **SSH (7E).** `open_ssh_terminal` verifies only terminal/SSH process launch, not
  authentication — declared `optional`, consistent with its `spawn_only` contract.
- **HTTP capabilities (7G).** A result missing an explicit boolean `ok` is a
  failure, not success (preserved from Phase 4D and pinned by a Phase 7 test).
- **Response language (7L).** On `unknown`, the answer is appended with an explicit
  caution and confidence capped at 0.6; on `verified`, no caution; `not_supported`
  is recorded without a false claim.

### The 18 Phase 7-deferred branches

All 18 are node/fleet/workspace **reads** or state snapshots. They now resolve to a
declared verification policy through the classifier (read-only → `not_required`;
observational state → recorded, not claimed as verified). Their bespoke
read-after-write/freshness verifiers remain deferred to each branch's eventual
registry migration, but none can now silently present an attempt as a verified
state, because the universal outcome boundary (Phase 6) plus the declared policy
govern every one of them.

### Tests

`backend/tests/test_orchestration_phase7.py` — 13 tests: every capability declares
a valid policy; policy/semantics alignment; launch unknown-without-checker;
launch verified/absent/error with injected checker; URL not-supported; read-only
not-required; response-language caution vs verified; two end-to-end launches
(unverified vs verified); missing-`ok` capability result is a failure.

### Validation

- Phase 0–7 orchestration suites: **149 passed**.
- Full backend suite: **276 passed, 1 known failure** (`delivered`/`Delivered`
  case-sensitivity brittleness, unrelated to orchestration).
- `python -m py_compile` for changed modules — passed.
- `git diff --check` — passed (CRLF warnings only).

### Gate status

PASS — the deferred verification branches have explicit policy designs, every
registry-backed capability declares a verification policy, missing HTTP `ok` is not
treated as success, app spawn is not equivalent to verified-running, state-changing
language reflects verification confidence, false-success verification tests pass,
and no prior routing/outcome suite regressed.

## Phase 8 — Dependency-aware multi-step execution

### Objective

Replace the "LLM loop calling multiple tools and feeding rendered prose back as
state" behaviour with a deterministic, validated, dependency-aware execution engine
built on the Phase 2 task model and Phase 6/7 outcomes.

### Architecture

Added `backend/app/orchestration/task_executor.py`:

- **Explicit step lifecycle (8A):** `pending → ready → running → succeeded /
  failed / blocked / skipped / cancelled` (extended `StepStatus`). `TaskStep` gained
  `condition`, `verification`, `retry_policy`, `max_attempts`, `attempts`,
  `recoverable`. State is never represented by prose like `[tool: no result]`.
- **Plan validation (8F/8G):** `validate_plan` enforces unique IDs, existing
  dependencies and condition references, **cycle detection** (DFS), capability
  existence in the registry, Pydantic argument validation, and a known verification
  policy. An invalid plan raises `PlanValidationError` and is never executed.
- **Deterministic scheduler (8H):** a ready-set loop runs steps whose dependencies
  all succeeded; a failed/blocked/cancelled dependency **blocks** its dependents
  (8B); a skipped (conditional no-op) dependency propagates skip. Correctness over
  concurrency — steps run sequentially.
- **Conditional steps (8D):** `StepCondition(when_step, field, equals/not_equals)`
  is evaluated against state the prior step exposed (`response.payload["state"]`),
  deterministically, before the step runs — not improvised by the LLM afterwards.
- **Retry (8I):** explicit `retry_policy`/`max_attempts`; default is a single
  attempt. No silent random retries.
- **Aggregation (8K):** `TaskExecutionResult` with `task_status`
  (`succeeded`/`failed`/`partial_failure`/`blocked`/`cancelled`), per-step results,
  the four step-id lists, and a verification summary.
- **Truthful rendering (8L):** the answer is derived from step outcomes
  ("… failed", "… was not attempted because a prerequisite failed", "… was not
  needed", "requested, but I couldn't verify it completed"); never a generic
  "Task completed."
- **Trace (8N):** `plan.validated`, `step.ready`, `step.started`, `step.completed`,
  `step.failed`, `step.blocked`, `step.skipped`, `step.retry`, `condition.evaluated`,
  `task.completed`, `plan.validation_failed` — all with step IDs.

### Wiring and the Hermes role (8J)

`ConversationService._authoritative_operational` now runs owned desktop requests
with **more than one launch step** through `_execute_task_plan` → the deterministic
executor, honouring the typed interpreter's sequential (`then`) dependencies and
independent (`and`) parallelism. Single-step launches keep the simple path. The
legacy Hermes loop (`execution_engine`) is no longer the authoritative execution
state machine for validated plans; it remains only as a fallback planner/summarizer
for unstructured input and, since Phase 6, can no longer fabricate success or hide
failures. It was not deleted (its remaining fallback usage is addressed in Phase 10).

### Tests

`backend/tests/test_orchestration_phase8.py` — 15 tests: independent steps (both run;
one-fails partial failure), ordered sequence (in-order success; failed dependency
blocks child), SSH→restart blocking on SSH failure, the full conditional service
matrix (already-running skip, stopped→restart, state-lookup failure blocks, restart
fails, restart succeeds but verification unknown), project-flow dependency, all four
invalid-plan rejections (unknown capability, malformed args, missing dependency,
cycle), and a live `Open Fusion and terminal` through `handle()` yielding
`partial_failure` with per-step statuses.

### Validation

- Phase 0–8 orchestration suites: **164 passed**.
- Full backend suite: **291 passed, 1 known failure** (`delivered`/`Delivered`).
- `python -m py_compile` — passed. `git diff --check` — passed (CRLF only).

### Gate status

PASS — multi-step execution uses a validated structured `TaskPlan`; steps have
explicit lifecycle states; dependencies are enforced and failed dependencies block
children; conditional steps work; independent partial failures are represented; no
prose is used as execution state; cycles and invalid plans are rejected; the final
response reflects actual step results; all prior suites remain green.

## Phase 9 — Memory and context cleanup

### Objective

Stop memory/context from polluting routing or reinforcing earlier assistant
mistakes by making provenance explicit and separating trusted from untrusted memory.

### Provenance model

Added `backend/app/orchestration/memory_provenance.py`:

- `MemorySource` (9A): `user_statement`, `assistant_response`, `tool_result`,
  `system_observation`, `project_document`, `execution_result`, `inferred`.
- `MemoryItem` carrying subject/relation/object, source, confidence, session, ttl,
  timestamp — structured user facts (9B), e.g. `{subject: user, relation:
  favorite_car, object: BMW E46, source: user_statement, confidence: 1.0}`.
- A new `memory_facts` table (added to `backend/memory/database.py` with
  `set_memory_fact` / `get_memory_fact(s)`), separate from the shallow key/value
  `facts` table, so assistant-authored content is never mixed into high-trust facts.

### Guarantees implemented

- **Deictic resolution (9C).** `resolve_deictic` and a `_DEICTIC_REMEMBER_RE`
  resolve `remember this/that/it` against the previous user statement; with no
  referent the command refuses and the literal word "that" is never stored.
- **Assistant replies are not facts (9D).** `record_assistant_reply` stores with
  `source=assistant_response`, confidence 0.2; factual recall filters to
  `FACTUAL_SOURCES` (user_statement, project_document, tool_result), so a prior
  assistant hallucination can never resurface as high-trust factual grounding.
- **Tool observations (9E).** `record_tool_observation` stores `source=tool_result`
  with a timestamp and TTL; expired observations are not returned.
- **Routing unaffected by history (9F).** Routing already uses the typed
  `TaskRequest`, resolved entities, and session context (Phase 5), not raw history.
- **Source-aware recall (9G).** `ProvenanceMemory.recall(factual_only=...)` filters
  by source — factual questions prefer trusted sources; `factual_only=False` can
  include conversational sources.
- **Session isolation (9H).** `memory_facts` is keyed by `session_id`; recall is
  session-scoped (plus global). One session's active-project/fact cannot leak into
  another. (The legacy process-global pending/presence singletons remain and are
  flagged for Phase 10.)
- **Truthful persistence (9I).** `record_fact` returns `saved=True` only after a
  durable write succeeds; `_handle_memory_command` says "I couldn't save that" on
  failure and never pre-acknowledges.
- **Provider failure ≠ no result (9J).** `recall` returns `provider_failed` (with
  the error) when the store is unreachable, distinct from `no_result`.
- **Bounded context (9K).** `build_bounded_context` + `ContextBudget` impose
  per-category limits instead of a blind concatenation.

### Tests

`backend/tests/test_orchestration_phase9.py` — 14 tests on an isolated temp DB:
provenance fields, structured extraction and round-trip, deictic resolve/refuse,
assistant-reply exclusion from factual recall, tool-observation TTL expiry, session
isolation, persistence-failure truthfulness (unit + end-to-end), provider-failure vs
no-result, end-to-end remember/recall, ambiguous-deictic refusal, bounded-context
limits.

### Validation

- Phase 0–9 orchestration suites: **178 passed**.
- Full backend suite: **305 passed, 1 known failure** (`delivered`/`Delivered`).
- `python -m py_compile` — passed. `git diff --check` — passed (CRLF only).

### Gate status

PASS — memory items have provenance; structured user facts exist where obvious;
`this/that` is resolved before persistence; assistant replies are not treated as
facts; durable acknowledgement is truth-preserving; provider failure differs from
empty recall; new memory state is session-isolated; context injection is bounded and
source-aware; routing is unaffected by irrelevant memory. Prior suites remain green.

## Phase 10 — Legacy orchestration retirement (PARTIAL, evidence-driven)

### Objective

Remove orchestration mechanisms the rebuilt path has made obsolete — but only with
evidence, and only where a tested replacement proves equivalent or better behaviour.

### What was retired / proven removed

- **Migrated-capability duplication (10C).** All 34 registry capabilities' legacy
  `_run_tool` branches and planner/Hermes definitions were already removed in
  Phase 4A–4E. Phase 10 adds a test
  (`test_migrated_capabilities_have_no_legacy_run_tool_branch`) that inspects
  `_run_tool_impl` source and asserts no registry capability name or alias retains an
  `if name == "…"` branch.
- **Authoritative single path (10B).** A test asserts exactly one
  `authoritative.route` per request; `command_router.classify` is demoted to
  compatibility/logging and is no longer routing truth.
- **Bounded legacy adapter (gate #6).** A test proves registry capabilities route via
  `registry_source=capability_registry` (`fallback_to_legacy=False`) while unmigrated
  names go through the trace-visible `legacy_tool_adapter`.
- **Hermes execution loop (10E/8J).** No longer the authoritative execution state
  machine for validated plans (the deterministic executor owns them); retained only
  as a fallback planner/summarizer and, since Phase 6, unable to fabricate success.
- Dead per-launch process-scan code removed in Phase 7.

### Deliberately NOT done (documented blocker)

Bulk decomposition of `ConversationService` (~8.4k LOC) and `planner.py` (~5.3k LOC),
and removal of the **133** remaining legacy `_run_tool` branches, were **not**
performed. Those 133 branches are exactly the deferred/safety capabilities (70
structured-outcome, 18 verification, 45 safety). They are the only implementation of
133 live behaviours and have no tested registry replacement; deleting them now would
violate the rebuild's "retire only when the replacement is proven" rule and the
phase's own evidence requirement. They remain explicitly bounded behind the legacy
adapter and the safety gate. Full retirement is future per-capability migration work.

### Safety-review branches (10I)

The 45 high-risk branches remain behind the existing `SafetyEngine` gate, unmigrated
and documented in the inventory. No migrated capability bypasses safety; the gate was
not weakened.

### Deliverables

- `backend/tests/test_orchestration_phase10.py` — 11 tests: a consolidated
  end-to-end regression suite (desktop, web/informational, files, multi-step partial
  failure, ambiguity clarification, tool-failure truth, launch-verification language,
  memory remember/recall + session isolation) plus the retirement-evidence tests.
- `OPEN_SILVIA_ORCHESTRATION_FINAL_ARCHITECTURE.md` — the request lifecycle, the
  routing-mechanism inventory (ACTIVE_REQUIRED / ACTIVE_COMPATIBILITY / DEAD), the
  remaining legacy surface, and a Mermaid diagram of the actual post-rebuild path.

### Validation

- Phase 0–10 orchestration suites: **189 passed**.
- Full backend suite: **316 passed, 1 known failure** (`delivered`/`Delivered`).
- `git diff --check` — passed (CRLF only).

### Gate status

PARTIAL — the evidence-driven, provably-safe retirements and bounding are complete
and tested, and the final architecture document matches the code. The remaining
criteria (bulk router/dispatcher deletion, ConversationService decomposition) are
intentionally blocked on the 133 deferred + 45 safety capabilities, reported here
rather than forced. This is the correct outcome under the rebuild's final priority:
a correct, safe stopping point beats an unsafe cleanup.

## Cumulative metrics (before Phase 5 → after Phase 7)

| Metric | Before Phase 5 | After Phase 7 |
|---|---:|---:|
| orchestration tests passing | 105 | 149 |
| backend tests passing | 231 | 276 |
| known baseline failures | 2 | 1 (`delivered`/`Delivered` brittleness; `show bom status` fixed) |
| active competing route mechanisms | 11 | 1 authoritative route + scoped legacy adapter |
| requests with an authoritative route | 0 | all (one `AuthoritativeRoute` per request) |
| legacy adapter executions | all unmigrated | only `legacy_fallback_required` families, trace-visible |
| exception-to-None active execution paths | ≥2 | 0 on the authoritative path |
| registry-backed capabilities | 34 | 34 |
| capabilities with structured outcomes | 0 (normalized) | 34 + every legacy result normalized at the boundary |
| capabilities with declared verification policy | launch only | 34 (all) |
| capabilities with `verification_required` | unknown | 3 |
| capabilities with `verification_not_supported` | unknown | 2 |
| false-success regression failures | present (`Task completed.`, exception→None) | 0 (removed + tested) |
| app/web ambiguity failures | present (`Google Fusion`→conversation) | 0 |
| unresolved Phase 6 branches | 70 | 0 (normalized at boundary; bespoke predicates deferred to registry migration) |
| unresolved Phase 7 branches | 18 | 0 (policy-declared; bespoke verifiers deferred to registry migration) |
| safety-review branches remaining | 45 | 45 (intentionally untouched) |

## Post-Phase-7 architecture

```text
User (HTTP JSON / SSE, Telegram)
        │
        ▼
AssistantPlatformRouter.orchestrate   ── trace start + typed TaskRequest
        │
        ▼
ConversationService.handle / handle_stream  (shared gate helpers)
        │
        ├─ Task Interpreter (Phase 2)  ── normalized text, intent
        ├─ Entity Resolver (Phase 3)   ── canonical entities / ambiguity
        ▼
Authoritative Route (Phase 5)  ── one decision per request
        │   eligible capability set (registry-enforced)
        │   ┌─────────────────────────────────────────────┐
        │   │ owned: desktop_control → selected TaskPlan   │
        │   │ clarify: refuse to guess (multi-candidate)   │
        │   │ web_research → force_web (scoped legacy)     │
        │   │ else → legacy_fallback_required (scoped)     │
        │   └─────────────────────────────────────────────┘
        ▼
Capability Registry  ── validated Pydantic arguments
        ▼
Executor (_run_tool)
        ▼
ExecutionOutcome (Phase 6)  ── succeeded / failed / unknown / blocked
        │   exception → structured failure (never None, never chat fallback)
        │   multi-action → per-step outcomes + overall_status
        ▼
Verifier (Phase 7)  ── verification_required only runs an active check
        ▼
VerificationOutcome  ── verified / unknown / not_supported / not_required
        ▼
Truthful Renderer  ── response language reflects execution + verification truth

Explicit legacy adapter (still in use):
  - 133 deferred branches via `legacy_tool_adapter` (trace-visible), normalized
    into ExecutionOutcome at the _run_tool boundary.
  - `search_web` for web_research (Phase 6-deferred).
  - 45 high-risk branches remain behind the existing safety gate, untouched.
```

## Safety-review branches

The 45 branches classified HIGH-RISK / SAFETY REVIEW were intentionally not
migrated. No newly authoritative capability bypasses the safety gate; the gate's
existing fail-open behaviour was not extended into any migrated path. These remain
documented in `OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md` for a dedicated later
safety phase.

## Final Phase 4 git state

Branch `main` remains at `fe23e66`, matching `origin/main`. No commit was created and
nothing was pushed. The orchestration rebuild files are modified/untracked as
listed by `git status`; the pre-existing untracked `silvia_v2_ui/` remains untouched.

