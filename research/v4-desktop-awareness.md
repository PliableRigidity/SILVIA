# CAPRI × SILVIA — V4.1 Desktop Awareness & V4.2 Contextual Reactions (design)

**Status:** designed, **not implemented this session.** Author: Claude (autonomous session).
No awareness code was written or committed. Rationale in §4.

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
