# CAPRI × SILVIA — V4.1/4.2/4.3 Desktop Awareness

**Status:** V4.3 **live desktop awareness implemented, wired and validated** (deterministic
path, headless + real-telemetry tests, live CPU demonstration). The avatar-facing *visual*
confirmation (speech bubble / expression on screen, MAINFRAME layout at each DPI) is the one
part that needs a human at the machine — it is **pending owner verification**, not claimed here.
Author: Claude (Opus 4.8).

- **V4.1** (real event capture) and **V4.2** (deterministic reaction scheduler) are both
  implemented. V4.2 shipped earlier as an inert core; V4.3 makes it live.
- **No LLM is called on the reaction path.** Proactive comments are a small deterministic
  phrasebook that only ever restates the observed value. The optional SILVIA-phrased path is
  **not** wired — see §7 for the exact missing backend contract.
- Everything is **off by default** and must be turned on explicitly.

## 1. What shipped in V4.3

### Real event sources (`capri-silvia/app/Awareness.cs`)
- **`ISystemProbe`** — a seam over the Win32 reads so the sampler is testable with a fake.
  - `WindowsSystemProbe`: CPU via `GetSystemTimes` (busy% over the interval between calls),
    battery via `GetSystemPowerStatus`, idle via `GetLastInputInfo` (reused `Native.IdleMilliseconds`),
    foreground **process name only** via `GetForegroundWindow` + `GetWindowThreadProcessId`
    (never the window title). Every read is wrapped in try/catch and returns a safe neutral
    value, so a probe fault can never crash the UI tick.
- **`AwarenessSampler`** — turns readings into typed `DesktopEvent`s using the existing tested
  thresholds in `DesktopEvents` (sustained-CPU, battery, idle-return, long-session). All the
  stateful bookkeeping (sustain clock, active-since, previous-idle) is explicit and pure given
  `(probe, now)`. Sustained CPU is only counted **while the user is present** (idle < 1 s) so a
  slow background job never earns a "you've been busy" remark.
- **`ProactivePhrases`** — the deterministic, no-LLM phrasebook (per persona mode).

### Privacy controls
No screenshots, no microphone, no keylogging, no window titles/paths/contents, no browsing
history, no file scanning. Only **process name** is read, and only when the "apps" option is on
(it raises no event by itself — context only). Nothing leaves the machine on this path.
Conservative thresholds; a global off switch; everything defaults off.

### Sampling intervals & thresholds (`AwarenessTuning`, defaults)
| Signal | Interval / window | Threshold |
|---|---|---|
| Sample tick | every **5 s** (on the existing 250 ms `signals` timer) | — |
| Sustained CPU | held for **60 s** | **≥ 85 %** (and user present) |
| Low battery | per sample | **≤ 15 %** and on battery |
| Idle return | per sample | was away **≥ 300 s**, now active (< 1 s) |
| Long session | per sample | **≥ 4 h** continuous active time |

### Behaviour integration (`capri-silvia/app/Capri.cs`)
- `CheckAwareness(now)` runs on the `signals` tick (never in tests). It is a no-op unless
  `preferences.Awareness` is on, and it **skips entirely** while a conversation / voice / typer
  is active or the avatar is hidden — so no cooldown/dedup state is ever spent on a reaction
  that could not be shown, and user conversations are never interrupted.
- It samples (throttled to the 5 s interval), feeds events to the **existing, unchanged**
  `BehaviourController.DecideBest`, and presents at most one reaction. The controller's
  cooldowns, dedup window, prioritisation, quiet-hours, DND and professional-mode suppression
  are preserved exactly (Behaviour.cs was not modified).
- `ShowProactive` / `SpeakProactive` render a comment through the **existing speech bubble**
  (the observed fact shown dim above Capri's one-line remark) and play a supported sprite via
  the **existing V3.2 expression path**, then return to idle via the normal `UpdateTalk`
  dismissal. Expression-only reactions — and comments when the user has turned "proactive
  comments" off — play a sprite silently. A fresh `asking` ticket means any real user turn
  immediately supersedes a proactive line.
- Clear boundaries: **collection** (Awareness.cs) → **decision** (Behaviour.cs) →
  **presentation** (Capri.cs) are separate and independently testable.

### MAINFRAME (`capri-silvia/app/Mainframe.cs`)
A compact **AWARENESS** band between PERSONA and the CAPRI controls (SILVIA mode only):
master "Desktop awareness" toggle, then — revealed only when it is on — proactive-comments
toggle, category toggles (CPU / Battery / Idle), a **Chatter** frequency slider, and
**Do-not-disturb** / **Quiet-hours** toggles. Collapsed by default (heading + master toggle
only) so the panel stays compact until the user opts in; avatar-only startup and the cyberpunk
theme are untouched.

### Preferences (all default **off**, except frequency 50 and quiet-hours/categories which only
matter once awareness is enabled): `Awareness`, `AwarenessComments`, `AwarenessFrequency=50`,
`AwarenessDnd`, `AwarenessQuietHours=true`, `AwarenessCpu/Battery/Idle=true`, `AwarenessApps`.

## 2. Tests (`validation/V43AwarenessValidationProgram.cs`, build `-AwarenessTests`)

**15/15 PASS**, driven by a `FakeProbe` for every collection path plus a real-telemetry read:
enabled/disabled; sustained-CPU threshold timing; CPU sustain-clock reset; CPU ignored while
idle; battery threshold (on-battery only; AC and battery-less machines quiet); idle-return and
long-session; event-flood prioritisation over one real sample; category filtering; cooldown
across samples; DND and quiet hours; **backend-disconnection** (the deterministic path needs no
backend and restates only observed facts); sampling is cheap/non-blocking; clean
shutdown/reset; sample-interval gating; and **real Windows telemetry** from this machine (CPU,
idle, battery, process name) within valid ranges.

## 3. Live validation evidence

Observed on this machine (2026-10-27):

- **Real telemetry read:** `cpu=11% idle=47ms battery=99% (AC) app=firefox` — genuine
  `WindowsSystemProbe` reads, within valid ranges.
- **Live CPU demonstration** (`Capri.AwarenessTests.exe live-cpu`): real CPU spun up, the real
  probe observed sustained load, and at **t≈5 s / 54 %** the sampler produced a real `HighCpu`
  event, the controller decided to react, and the deterministic path produced:
  `[Comment] expression=neutral "The CPU's been pinned (54% for 3s). Big job running?"`
  carrying only the observed value. (Idle is forced to 0 in the demo to represent a present
  user, since an unattended console generates no input; the CPU reading is genuinely live.)

This is a genuine **collection → decision → deterministic reaction** end-to-end over real
telemetry, observed via the console. It is **not** a visual confirmation of the on-screen bubble
/ expression — see §6.

### Regression (all green, 2026-10-27)
Awareness **15/15**, behaviour **14/14**, transport **10/10**, Capri smoke
**93 PASS / 2 LIMIT / 0 FAIL**, production Windows build clean.

## 4. Acceptance criteria

1. Capri can observe at least one real Windows event — **yes** (CPU, battery, idle, process
   name; proven live).
2. The behaviour controller correctly decides whether to react — **yes** (unchanged V4.2
   controller; 14/14 + awareness-path tests + live demo).
3. Capri visibly responds with a speech bubble / expression — **implemented**; the code path is
   exercised and the decided line/expression is produced, but the *on-screen* render is
   **pending owner visual verification** (§6).
4. Disabled by default and configurable — **yes** (all prefs off by default; tray-free MAINFRAME
   AWARENESS section).
5. User conversations are not interrupted — **yes** (awareness ticks skip entirely during
   conversation/voice/typer; tested).
6. Existing regression tests remain green — **yes** (see above).

## 5. Boundaries that were respected

Installed Capri untouched; SILVIA orchestration WIP untouched; the V3 persona hook in
`conversation_service.py` left exactly as it was (still uncommitted — see
`research/v3-capri-personality.md §3`); no unrelated files staged; nothing pushed or merged.
`Behaviour.cs` was **not** rewritten.

## 6. Remaining limitations (need a human at the machine)

- **Visual confirmation.** This session has no desktop-control/vision tool, so the on-screen
  speech bubble, the expression sprite, the return-to-idle, and the MAINFRAME AWARENESS layout
  at **100 / 125 / 150 %** scaling were **not** observed. The SILVIA-mode layout is not covered
  by the `Overlap()` smoke check either (that runs in legacy mode, where these controls are
  hidden — same as the V3 persona section). Coordinates were traced to avoid collisions, but a
  visual pass is owner-pending.
- **TTS for proactive comments** is deferred (`SpeakEnabled=false`), consistent with V3.5 voice
  being deferred; the comment is text + expression only.
- **No test/build event source yet.** `TestFailed/TestPassed/BuildSucceeded` exist in the model
  and the controller handles them, but no live sampler feeds them (that needs an opt-in dev-tool
  hook); they stay available for a future feed.

## 7. Optional SILVIA-phrased comment — the missing contract (not wired, by design)

§4 of the brief asks for an *optional* SILVIA-generated comment "if the existing API supports a
narrowly scoped non-tool conversational path; otherwise keep deterministic commentary and
document the missing contract." It does not, so we kept deterministic commentary. Specifics:

- `/api/chat` (`AssistantRequest`) routes through the full orchestration router, which **can
  execute tools** and **writes to the session history**. There is **no flag** to request a
  no-tool, no-side-effect, non-persisted turn. `mode` offers `conversation|decision|auto` but
  none guarantees tools are skipped, and verifying would mean reading the in-flux orchestration
  WIP, which is off-limits.
- The brief forbids unsolicited commentary that can execute tools, and forbids inserting
  telemetry into ordinary conversation history without an explicit session-separation design.
  Without a guaranteed no-tool contract, enabling this path would violate both.

**What a future backend contract would need** (small, additive, owner's call): a request flag
such as `mode="comment"` or `metadata.proactive=true` that the orchestrator honours by (a)
skipping all tool execution, (b) not persisting the turn to the user's session, and (c)
accepting a separate throwaway session id. The frontend seam is already in place: `CheckAwareness`
holds the bounded `FactContext` (observed facts only) that such a call would send, the persona
metadata path already exists (`AssistantTurn.Persona`), and `AssistantReply.Expression` already
carries a presentation cue back. Until that contract exists, the deterministic phrasebook is the
reaction path.

## 8. Git commits

- `capri-silvia` **bfeee23** — live awareness: Awareness.cs, Capri.cs wiring + deterministic
  presentation, `-AwarenessTests` (15/15). Behaviour.cs unchanged.
- `capri-silvia` **eae429b** — compact MAINFRAME AWARENESS section.
- `CMD-CTR` — this document.

Nothing pushed or merged.

---

## Appendix — original V4.1/4.2 design notes (for reference)

**Explicitly out of scope / forbidden:** continuous screenshots, screen recording, keylogging,
browsing-history collection, unrestricted file scanning, sending window titles/paths/contents to
external services. (All honoured above.)

**Reuse:** Capri already had the idle signal (`Native.IdleMilliseconds`), the `signals` tick,
the speech bubble, the V3.2 expression system and the V3.1–3.3 persona chat path — V4.3 plugs
into these rather than adding new surfaces.
