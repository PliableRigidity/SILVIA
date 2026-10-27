# CAPRI × SILVIA — V4.1 Desktop Awareness & V4.2 Contextual Reactions (design)

**Status:** deterministic behaviour **core implemented and unit-tested** (committed); the live
wiring (real desktop-event capture, GUI/animation/TTS, SILVIA calls) is **deferred** and
documented. Author: Claude (autonomous session).

> **Important:** V4.1 real-event capture was never built — there is no "validated V4.1 event
> architecture." What exists now is a **pure, inert decision core**: it reacts to *synthetic*
> events in tests only. It is not wired to any Win32 source, the GUI, TTS, or SILVIA, so it
> **cannot produce any proactive behaviour on its own**, and no real desktop awareness is
> claimed. See §Implemented and §Deferred.

## 1. Scope (from the brief)

- **V4.1** — a narrow, event-driven awareness system over low-risk signals only: active
  application name, CPU/memory utilisation, battery/power state, idle duration, and explicitly
  provided test outcomes from a dev-tool integration.
- **V4.2** — occasional, situational, humorous reactions to *meaningful* events, using the
  active persona; disabled by default, cooldowns, no repeats, no interruption of important
  tasks, respects Professional/quiet/mute, no tool execution, no fabricated observations.

**Explicitly out of scope / forbidden:** continuous screenshots, screen recording, keylogging,
browsing-history collection, unrestricted file scanning, sending window titles/paths/contents to
external services.

## Implemented this session — deterministic behaviour core (V4.2)

`capri-silvia/app/Behaviour.cs` (compiled into the app but **not referenced by `Companion`**, so
inert). Pure decision logic, fully unit-tested, off by default.

- **Event model:** `DesktopEvent { Kind, Detail, Priority }` over kinds `TestFailed, TestPassed,
  BuildSucceeded, HighCpu, HighMemory, LowBattery, LongSession, IdleReturn`. `DesktopEvents`
  provides tested threshold helpers (repeated failures, battery, sustained CPU, build-recovered,
  long session) — the classification layer a real sampler would feed.
- **`BehaviourController.Decide(event, settings, inConversation, now, localHour)`** returns a
  `Reaction { Action (Ignore/Expression/Comment/OfferInvestigate), Speak, Kind, Expression,
  FactContext, Important }`. `DecideBest(events, …)` picks the highest-priority event (flood
  handling). Guards, in order: enabled → category → do-not-disturb / quiet-hours → active-
  conversation → professional-mode humour suppression → dedup window → global cooldown →
  per-kind cooldown → deterministic frequency gate → rolling hourly cap. Important notices
  (priority ≥ 80, e.g. low battery) bypass humour gating and the hourly cap but are still
  deduplicated, and **do not consume** the hourly budget.
- **No LLM per event, no fabrication.** `FactContext` carries only the event's observed detail
  ("Observed event: … (detail)"), kept separate from any dialogue a model would later generate.
  Expression cues reuse the V3.2 vocabulary (Professional stays neutral).
- **Settings** (`BehaviourSettings`, all conservative / opt-in): `Enabled=false`, `Mode`,
  `Quiet`, `QuietHoursOn`/`QuietFromHour`/`QuietToHour`, `MaxPerHour=4`, `GlobalCooldownSec=180`,
  `EventCooldownSec=600`, `DedupWindowSec=1800`, `Frequency`, `SpeakEnabled=false`, `Categories`.

**Tests:** `validation/V42BehaviourValidationProgram.cs` (build `-BehaviourTests`) — **14/14 PASS**:
disabled; observed-facts-only + important battery; global cooldown; per-kind cooldown; dedup
window; do-not-disturb; quiet hours; professional mode; conversation suppression; hourly cap
(rolling, important exempt); flood prioritisation; frequency gate (0/100); category filter; V4.1
thresholds. Regression after adding the module: transport **10/10**, smoke **95 / 93 PASS / 2
LIMIT / 0 FAIL**, production builds clean.

## Deferred (needs a session with live, observable validation)

- **Real event capture (V4.1):** Win32 sampling (foreground process name, CPU/mem, battery,
  idle) with debounce feeding `DesktopEvent`s. Not written — unobservable unattended.
- **Wiring:** calling `Decide` from Capri's tick loop; rendering `Expression`/`Comment` via the
  existing bubble + expression path; optional TTS via `/api/voice/synthesize`; asking SILVIA to
  phrase a `Comment`/`OfferInvestigate` from `FactContext`. Includes: no overlap with a live
  conversation reply, no simultaneous audio, immediate mute/dismiss, recovery to idle, and
  backend-unavailable fallback. These are GUI/audio/behavioural and must be observed live — not
  claimed here.
- **MAINFRAME controls** (§6) for the settings above.

## 2. Design (for safe implementation)

**Event source (frontend, Win32 — all local, no network):**
- Active app: `GetForegroundWindow` + `GetWindowThreadProcessId` → process name only (not the
  full window title, to avoid leaking document names).
- CPU/memory: `GetSystemTimes` / `GlobalMemoryStatusEx` (or `PerformanceCounter`).
- Battery/power: `GetSystemPowerStatus`.
- Idle: `GetLastInputInfo` (already used in Capri as `Native.IdleMilliseconds`).
- Test outcomes: an **opt-in** local endpoint/file a dev tool writes to (no scraping).

**Pipeline (all deterministic, no LLM):** sample on a sensible interval (e.g. 5–15 s, not tight
polling) → **debounce** + **rate-limit** → classify event eligibility (thresholds, sustained
state, not transient spikes) → emit a typed event. Everything here is **pure and unit-testable**
(threshold/debounce/cooldown/eligibility logic), with the Win32 reads behind a small interface.

**Reactions (V4.2):** a controlled scheduler decides *whether* to react (eligible event +
persona not Professional + not quiet/muted + cooldown elapsed + no recent identical reaction +
user not in an important task). Only when a genuine, novel, eligible event fires does it call
**SILVIA** (the existing chat path, persona-flavoured) to phrase a one-line remark — **never**
sending every desktop event to the LLM, and never fabricating an observation. Output uses the
existing speech-bubble/expression path. **Off by default**, user-configurable, fully disableable.

**Privacy defaults:** process name only (no titles/paths/contents); nothing leaves the machine
beyond the user's own SILVIA; a global off switch; conservative thresholds.

## 3. Reuse

Capri already has the idle signal (`Native.IdleMilliseconds`), a tick loop (`frames`/`signals`
timers), the speech bubble, expression system (V3.2) and the persona chat path (V3.1–3.3) — V4.2
reactions would plug into these rather than add new surfaces.

## 4. Why not implemented tonight

- **Cannot be behaviourally validated unattended.** Awareness + proactive commentary only make
  sense when observed live on the desktop (does it fire at the right time? stay quiet otherwise?
  respect cooldowns/Professional/mute? never fabricate?). Computer-use/desktop control was
  unavailable this session, so these behaviours could not be observed — and the brief forbids
  claiming visual/behavioural tests that did not occur.
- **Privacy/stability surface.** A proactive, event-driven system that calls the LLM and speaks
  unprompted is exactly the kind of feature that needs careful live tuning; landing it unvalidated
  overnight would risk both quality and the privacy guarantees above.
- The brief prioritises a fully working, tested V3 over partially implemented later phases, and
  V4.1's own precondition ("may proceed if V3.5 is blocked *specifically by unavailable speech
  infrastructure*") is **not** met — SILVIA's speech infrastructure exists and works (see
  `research/v3-5-voice.md`); V3.5's blocker is audio-testing availability, not missing infra.

## 5. Recommended next step

Implement §2 incrementally **with the user present**: first the pure event pipeline
(thresholds/debounce/cooldowns) with unit tests and a visible, off-by-default "awareness" readout
(no reactions); validate it reports correctly and stays quiet; only then add V4.2 reactions behind
an explicit opt-in, and tune cooldowns/eligibility live.
