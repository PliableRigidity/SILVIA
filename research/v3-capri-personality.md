# CAPRI × SILVIA — V3: Personality & Expressive Embodiment

**Status:** V3 complete (persona + expressions + MAINFRAME controls), validated and committed.
One backend hook remains uncommitted by owner decision (see §3) — so V3 is **not** fully
reproducible from git alone until that hook is committed.
**Repos:** SILVIA backend in `CMD-CTR/backend` (commits here); Capri frontend in `capri-silvia/`.
**Author:** Claude. **Constraint honoured:** "Clean files only; leave hook uncommitted" — the
one unavoidable hook in `conversation_service.py` (which holds unrelated orchestration WIP) is
**left uncommitted** and documented verbatim in §Hook below.

---

## 1. Architecture

Capri is an **optional companion persona layered on SILVIA** — delivery/voice only. It never
becomes a second inference authority:

- **No new model, no extra LLM call, no independent memory.** The persona is extra text appended
  to the *existing* system prompt, assembled in `backend/app/services/persona.py`.
- **Appended last.** The overlay goes **after** `SILVIA_CORE` / `_CONV_BASE` + the deterministic
  tone overlay, so the TRUTH PROTOCOL, anti-hallucination, safety and tool-approval blocks are
  untouched and always win.
- **Backward compatible.** Settings ride the already-plumbed `AssistantRequest.metadata` dict.
  With no `persona: "capri"` present, `capri_overlay()` returns `""` and SILVIA is byte-for-byte
  unchanged for existing clients.
- **Per-request isolation.** Settings are resolved once per request and held in a `ContextVar`,
  so concurrent requests never clobber each other and the `conversation_service.py` hook is one
  line per entry point.

### Request protocol (metadata keys, all optional)

| key | type | values | default |
|-----|------|--------|---------|
| `persona` | string | `"capri"` (anything else ⇒ plain SILVIA) | absent |
| `persona_mode` | string | `balanced` \| `chaotic` \| `professional` | `balanced` |
| `humour` | int | 0–100 | 70 |
| `sarcasm` | int | 0–100 | 65 |
| `mischief` | int | 0–100 | 55 |
| `expressions` | bool | enable animation cues | true |

Malformed / out-of-range values degrade to the defaults; a bad client can never crash the path.

### Modes

- **Balanced** (default) — playful and quick, helpful first; a quip when it fits.
- **Chaotic** — more mischief/sarcasm/attitude. **Tone only**: accuracy, tool use, safety checks
  and every permission/confirmation are unchanged (asserted by tests).
- **Professional** — FRIDAY-like; the humour-encouraging "dials" are omitted entirely.

Ground rules present in **every** mode: correctness-first, read-the-room (drop humour on serious
topics), no forced/repeated jokes, **no fabricated observation** of screen/files/logs, tease the
situation never the user.

---

## 2. Files

| File | Repo | Committed? | Change |
|------|------|-----------|--------|
| `backend/app/services/persona.py` | CMD-CTR | **yes** (`1c32189`) | Capri settings, overlay, ContextVar; `build_system_prompt` appends overlay |
| `backend/tests/test_persona_capri.py` | CMD-CTR | **yes** (`1c32189`) | 19 pure-function tests |
| `backend/app/services/conversation_service.py` | CMD-CTR | **NO (hook uncommitted)** | 4 small edits — see §Hook |

---

## 3. Required uncommitted hook (conversation_service.py)

This file holds unrelated orchestration WIP, so per the owner's decision these edits are **left in
the working tree, not committed**. V3 persona is therefore **not fully reproducible from git alone**
until the owner commits these 4 edits alongside (or after) their orchestration work. Exact edits:

**(a) Import (top, ~line 26):**
```python
from backend.app.services.persona import build_system_prompt, is_builder_topic, set_capri_persona, capri_overlay  # noqa: E501  [V3 Capri persona hook — see research/v3-capri-personality.md]
```

**(b) `handle()` — after `started = time.perf_counter()`:**
```python
        set_capri_persona(request.metadata)  # V3 Capri persona hook (no-op unless persona=="capri")
```

**(c) `handle_stream()` — after `_voice = bool(request.metadata.get("voice"))`:**
```python
        set_capri_persona(request.metadata)  # V3 Capri persona hook (no-op unless persona=="capri")
```

**(d) `_build_conv_messages()` — after the `if voice: system += ... VOICE_ADDENDUM` block, before `messages = [...]`:**
```python
        system += capri_overlay()  # V3 Capri persona overlay (empty unless persona=="capri")
```

All four are no-ops unless a request carries `metadata.persona == "capri"`.

---

## 4. Tests

- `backend/tests/test_persona_capri.py` — **19 passed** (pure functions, no Ollama): backward
  compatibility, defaults, mode switching, intensity clamping/coercion, professional suppression,
  chaotic permission-preservation, always-on ground rules, ContextVar plumbing,
  `build_system_prompt` unchanged without Capri / augmented with it.
- Regression: `test_orchestration_phase0.py` + `test_anti_hallucination.py` — **69 passed** with
  the hook applied (persona inactive), confirming existing SILVIA clients are unaffected.

---

## 5. V3.2 — expressive avatar (frontend, `capri-silvia`, committed `aab7015`)

Capri reacts to replies using **only her existing sprites**. No new assets, no second LLM,
non-blocking.

- **Cue vocabulary** (constrained): `neutral, amused, curious, concerned, thinking, excited,
  glitch`.
- **Sprite mapping** (real clips only): `amused`/`excited` → `grin`; `glitch` → `glitch`;
  everything else → `idle` (graceful fallback — Capri has no concerned/curious/thinking art,
  so we don't fake one). Unknown cue → idle.
- **Cue source:** SILVIA may supply `payload.presentation.expression` (parsed if present,
  backward compatible); otherwise the cue is derived locally and deterministically from the
  reply + mode (`professional` → none; `chaotic` + emphasis → glitch; bright reply → grin;
  else neutral). Pure static helpers `ResolveExpressionCue` / `CueClipName` / `NormalizeCue`
  are unit-tested.
- **Flow:** played after `Answer()` (text already shown), auto-returns to idle. Gated by
  `CapriPersona` + `Expressions` prefs; skipped when hidden/smoke; wrapped in try/catch so an
  animation fault can never block dialogue (V3.4).
- **Files:** `app/AssistantTransport.cs` (parse cue), `app/Capri.cs` (playback + helpers).

## 6. V3.3 — persona wiring + MAINFRAME controls (frontend, committed `7db6cf3`)

- **Request wiring:** `CapriPersonaSpec` + optional `AssistantTurn.Persona`; `SilviaClient`
  adds `persona/persona_mode/humour/sarcasm/mischief/expressions` to the existing chat
  metadata **only when a persona is set** (backward compatible). `HearSilvia` builds the spec
  from preferences when `CapriPersona` is on.
- **MAINFRAME (SILVIA mode only):** a compact PERSONA section between the backend box and the
  CAPRI controls — Capri on/off, Balanced/Chaotic/Professional buttons, Humour & Sarcasm
  sliders (0–100), Expression-animations toggle. Controls are **created hidden and shown only
  in SILVIA mode**, so legacy/smoke layout and overlap checks are untouched. Cyberpunk theme
  preserved (third red accent bar). Client height **566** (still far below the pre-V2.1 ~752).
  Settings persist in the isolated `Capri-Silvia` prefs (`CapriPersona/CapriMode/Humour/
  Sarcasm/Mischief/Expressions`).
- **Files:** `app/AssistantTransport.cs`, `app/Capri.cs`, `app/Mainframe.cs`.

## 7. V3.4 — presentation controller hardening (committed `e418d62`)

`HearSilvia` is the controller: user message → cancel any in-flight turn → thinking state →
`SendAsync` (bounded timeout + cancellation) → reply text in the bubble → expression →
auto-idle. Disconnection yields the distinct "SILVIA is unavailable" error with **no provider
fallback**; malformed/empty replies are rejected by the transport; rapid consecutive turns
cancel the previous request (ticket guard). `PlayExpression` is try/caught.

## 8. Tests & validation

**Automated (deterministic):**
- Backend `test_persona_capri.py` — **19 passed** (pure functions).
- Backend regression `test_orchestration_phase0.py` + `test_anti_hallucination.py` —
  **69 passed** with the hook applied (persona inactive) → existing clients unaffected.
- Frontend transport harness — **10/10 PASS** (8 baseline + cue parse + cue resolution/
  mapping/fallback).
- Upstream smoke suite — **95 lines: 93 PASS / 2 LIMIT / 0 FAIL** (menu assertion intact).
- Builds: production + both harnesses compile clean (benign CS0649 only).

**Live E2E (model-output inspection — NOT deterministic assertions):** against the running
SILVIA backend with the hook active (`qwen2.5:3b`):
- EKF-vs-UKF: technically correct in **Balanced** and **Professional** (Professional is
  terser/formal); correctness preserved in both.
- "70B model on an ESP32?": correct refusal.
- Session continuity: turn 2 recalled "Zephyr / twelve servos" from turn 1 (same `session_id`).
- No-persona request: unchanged plain-SILVIA answer (backward compatible).
- Observation: persona tone is present but **subtle** — the 3B conversation model doesn't
  always produce overt wit. The persona infrastructure is correct; richness scales with the
  model. Correctness is never sacrificed (by design: overlay is delivery-only, appended after
  the truth/safety core).
- Memory-command note: recall-style queries ("what is my robot called?") route to SILVIA's
  structured memory subsystem (deterministic), not the conversational LLM — a pre-existing
  behaviour, unrelated to V3.

**Manual GUI checks still required (computer-use/desktop control was unavailable this
session, so these were NOT observed):**
1. MAINFRAME PERSONA section renders compactly with no overlapping/clipped controls at 100 /
   125 / 150% scaling.
2. Mode buttons, sliders and toggles update and persist across restarts.
3. Expression animations (grin on a bright reply; glitch in chaotic mode) play then settle to
   idle; Professional plays none.
4. Avatar remains responsive during a live turn.

## 9. Known limitations

- Persona richness is bounded by `qwen2.5:3b`; a larger conversation model would show more wit.
- Expression cues are currently **client-derived** (the server-side `payload.presentation`
  path is parsed but not emitted — wiring it would mean editing the WIP `conversation_service.py`
  response sites, deliberately avoided). Only `grin`/`glitch`/`idle` are used (honest to assets).
- The backend activation hook is uncommitted (§3).

## Security / privacy notes

- Persona is text-only prompt shaping; no data collection, no network calls, no tools.
- The overlay explicitly forbids fabricated awareness of the user's screen/files/logs (no
  surveillance implied by V3).
- Persona settings travel only to the user's own SILVIA backend via existing chat metadata.
