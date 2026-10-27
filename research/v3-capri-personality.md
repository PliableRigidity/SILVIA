# CAPRI × SILVIA — V3: Personality & Expressive Embodiment

**Status:** in progress (autonomous build). V3.1 persona infrastructure committed.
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

## 5. Remaining (this document is updated as phases land)

- V3.2 — validated presentation/expression cues in the response, mapped to real Capri sprites.
- V3.3 — compact MAINFRAME personality controls + persistence + request wiring (C#).
- V3.4 — presentation controller, full regression (transport/smoke), live E2E.

## Security / privacy notes

- Persona is text-only prompt shaping; it adds no data collection, no network calls, no tools.
- The overlay explicitly forbids fabricated awareness of the user's screen/files/logs (no
  surveillance implied by V3).
