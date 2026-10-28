# CAPRI × SILVIA — V3.5 Voice (VoiceStudio TTS)

**Status:** text-to-speech **implemented, wired and unit-tested end to end** against
SILVIA's `/api/voice/synthesize`, provider-agnostic. The **VoiceStudio** engine is
integrated as a selectable SILVIA TTS provider and fully unit-tested (mocked), but its
**live run + audible playback are pending** — VoiceStudio is not installed yet (user
chose "build now, install later"), and this session has no desktop-audio tool, so
**audible speech has NOT been verified here and is not claimed.** Author: Claude (Opus 4.8).

Supersedes the earlier "deferred / ElevenLabs" design. ElevenLabs is **not** restored;
no new LLM/agent was added; SILVIA remains the only conversational AI.

## 1. VoiceStudio API contract (verified from current source, 2026-10-28)

VoiceStudio (`github.com/debpalash/VoiceStudio`, **AGPL-3.0**) is a local voice suite;
default engine **OmniVoice** (k2-fsa). Integrated **HTTP-only — no source vendored**
(AGPL + project policy).

- **Synthesis:** `POST {base}/generate` — `multipart/form-data`; required `text`;
  optional `engine`, voice via `preset_voice` / `profile_id` / `ref_audio`, `stream`
  (default false). Non-streaming response is **raw `audio/wav` bytes** (bit depth per
  `wav_bits`, default 16); metadata in `X-Audio-*` headers.
- **Readiness:** `GET {base}/health` → `200 {"status":"ok"}` once ready, **503 while
  starting** (a startup gate 503s work routes until models/engine are loaded). Also
  `GET /engines/tts` (discovery), `GET /startup/progress`.
- **Address:** default **`http://127.0.0.1:3900`, loopback-only** (`OMNIVOICE_BIND_HOST`
  defaults to 127.0.0.1; port chosen to avoid SILVIA's 8000). Do not use 3902 (retired).
- STT lives on a *different* path (`/v1/audio/transcriptions`) — not used here.

## 2. Installation & model requirements (for the deferred install step)

Safe route = the **signed Windows release `.exe`** from GitHub Releases (verify against
`SHA256SUMS.txt`; per-user, no admin). First launch bootstraps its own Python/FFmpeg and
downloads a model (it **confirms before downloading**).

- **Disk:** ~10 GB total (app + env + weights); default engine model ≈ **2.5 GB** (exact
  size shown only in the in-app catalogue — treat as approximate).
- **Runtime:** Python 3.11 + Torch ≥2.4 (bootstrapped); **GPU optional** — runs on CPU
  (slower); CUDA auto-detected.
- **Avoid:** the remote `irm https://voicestudio.sh/install.ps1 | iex` one-liner —
  review-before-run; not executed by this project.
- Keep it loopback (don't set `OMNIVOICE_BIND_HOST`). After install, wait for
  `GET /health` → ok before first synthesis (first `/generate` may be slow: on-demand
  model load).

## 3. SILVIA provider architecture

SILVIA already had a clean `TTSProvider` abstraction (`backend/voice/pipeline.py`:
`async synthesize(text) -> bytes`) with `PiperTTS` and `SpeachesTTS`. V3.5 adds a third:

- **`backend/voice/implementations/voicestudio_tts.py` — `VoiceStudioTTS`:** calls
  `POST /generate` (form) → validates WAV → returns bytes; `health()` gates on
  `GET /health`. Reliability: request timeout, bounded response (50 MB cap), WAV check,
  **single attempt (no retries)**, and clear error mapping (503 starting / 422 voice /
  400 / 5xx / offline / timeout).
- **`backend/config.py`:** `TTS_PROVIDER` gains `voicestudio`; `VOICESTUDIO_BASE_URL`
  (default `http://127.0.0.1:3900`), `VOICESTUDIO_ENGINE`, `VOICESTUDIO_VOICE`,
  `VOICESTUDIO_TIMEOUT` (120 s).
- **`backend/app/services/voice_service.py`:** explicit `voicestudio` selection branch
  with a startup `health()` check. **No silent fallback into Piper** — if VoiceStudio is
  down it is reported as a clear "TTS unavailable" note and per-request calls raise
  errors; the user always knows which engine answered. `diagnostics()` adds a VoiceStudio
  readiness snapshot. Piper/Speaches paths unchanged.
- **The public contract is unchanged:** `POST /api/voice/synthesize {"text"}` →
  `audio/wav`, so every existing consumer keeps working.

## 4. Capri playback architecture

Capri talks **only to SILVIA** (never directly to VoiceStudio), so the frontend is
provider-independent.

- **`app/SilviaVoice.cs`:** synchronous client for `POST {silvia}/api/voice/synthesize`
  → WAV bytes. Synchronous by design so it slots into the existing `Companion.Speak`
  (`Func<string,byte[]>`) which runs on a worker thread. Timeout, bounded response, WAV
  validation, and errors surfaced as `VoiceException`.
- **Playback reuses the proven path:** `HearSilvia` → `Answer(..., quiet:!spoken)` →
  `Begin` → `PlayReply` → `voice.Play(wav)` (SoundPlayer) with `Voice.Mouths` driving
  the talking animation, then auto-return to idle. Text appears immediately; synthesis
  runs in the background; **if synthesis fails the text reply still stands** (VoiceException
  → note + text).
- **No overlap:** each turn bumps the `asking` ticket and `HearSilvia` calls
  `voice.Stop()` first, so a new message supersedes any in-flight speech. **Stop** =
  `StopSpeech()` (stops audio, keeps text). **Off/mute** = the `Spoken replies` toggle
  (`SpokenReplies`, default off) and the existing `Quiet` mute.
- Markup/expression cues are stripped (`Voice.Spoken`) before synthesis.

## 5. Configuration

- **Backend (env / `.env`):** `TTS_PROVIDER=voicestudio`; optional `VOICESTUDIO_BASE_URL`,
  `VOICESTUDIO_ENGINE`, `VOICESTUDIO_VOICE`, `VOICESTUDIO_TIMEOUT`. Default
  `TTS_PROVIDER` stays `speaches` (→ Piper fallback) so unrelated consumers are unaffected
  until you opt in.
- **Capri (MAINFRAME, SILVIA mode):** a compact **VOICE** section — `Spoken replies`
  toggle (default off); when on, **Test** / **Stop** buttons + a status line. Persisted
  in `settings.json` (`SpokenReplies`).

## 6. Measured synthesis latency

**Piper baseline** (this machine, `en-us-ryan-high.onnx`, CPU), measured directly via the
provider, 2026-10-28:

| case | latency |
|---|---|
| cold, short phrase (first call) | **~7250 ms** |
| warm, short phrase (median of 10) | **~1700 ms** (min 1682 / max 1778) |
| long phrase (223 chars) | **~4350 ms** |

**Diagnosis (per brief §8):** `PiperTTS` shells out to `piper.exe` **on every request and
reloads the ONNX model each time** — there is no persistent/warm model, so even "warm"
calls pay process-spawn + model-load cost (~1.7 s). This is the instability/latency the
project set out to fix. VoiceStudio runs a **persistent model server**, so warm `/generate`
calls should avoid the per-call reload — the expected improvement. **VoiceStudio latency is
unmeasured (not installed); to be recorded after install** (cold/warm, 10 consecutive,
end-to-end response→speech, recovery after an unavailable backend).

## 7. Test results

- **Backend** `backend/tests/test_voicestudio_tts.py` — **17/17** (httpx MockTransport):
  success, empty text, offline, timeout, 503/422/5xx, empty/non-WAV/oversize audio,
  health states, request shape (text required; engine/voice optional).
- **Frontend** `validation/V35VoiceValidationProgram.cs` (build `-VoiceTests`) — **11/11**
  against a real loopback `HttpListener`: success, markup-stripping, empty/unspeakable,
  400, 503, empty/non-WAV, oversize, timeout, offline (text-fallback preserved), 10
  consecutive, settings persistence (voice + awareness default OFF).
- **Regression (all green):** awareness 15/15, behaviour 14/14, transport 10/10, Capri
  smoke 93 PASS / 2 LIMIT / 0 FAIL, production Windows build clean.
- Mocked vs live: the above are mocked/loopback + a real Piper latency read. **Audible
  playback, mouth-sync, no-overlap and the MAINFRAME VOICE layout are behavioural/visual
  and verified live, not here.**

## 8. Known limitations

- **VoiceStudio not installed** → its `/generate` path is unit-tested (mocked) but not
  run live; its latency is unmeasured. Flip `TTS_PROVIDER=voicestudio` (+ a
  `VOICESTUDIO_VOICE` if the engine needs one) after install and re-run §6/§10.
- **No audible verification** this session (no desktop-audio tool): speech was never
  heard; on-screen bubble/mouth-sync and MAINFRAME VOICE layout at 100/125/150% are
  owner-pending.
- WAV only: the contract and Capri's player require WAV; `VoiceStudioTTS` rejects a
  non-WAV body rather than feeding it to the player (VoiceStudio `/generate` returns WAV).
- TTS for proactive (V4.3) awareness comments remains off (separate from this reply path).

## 9. Live acceptance procedure (needs you + audio)

1. Start SILVIA: `python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`
   (default `TTS_PROVIDER` uses Piper here, which exercises the whole Capri↔SILVIA voice
   path). To test VoiceStudio instead: install it, then set `TTS_PROVIDER=voicestudio`
   before starting SILVIA and wait for VoiceStudio `/health` ok.
2. Launch Capri; open MAINFRAME → **VOICE** → enable **Spoken replies**.
3. **Test** button → you should hear a line. Send a chat message → reply text appears
   immediately, then it speaks with mouth movement, then returns to idle.
4. Send a second message mid-speech → old audio stops, no overlap. **Stop** silences
   current speech, text stays.
5. Stop SILVIA (or point at a bad URL) → a reply still appears as **text** (no hang/crash).

## 10. Git commits

- `CMD-CTR` **dee9638** — backend VoiceStudio TTS provider + config + selection + tests.
- `capri-silvia` **0c6e79d** — `SilviaVoice` client + playback wiring + MAINFRAME VOICE
  section + tests (`-VoiceTests`).
- `CMD-CTR` — this document.

Scope kept: only the voice subsystem + Capri frontend touched; orchestration WIP and the
uncommitted V3 `conversation_service.py` hook left intact; installed Capri untouched;
nothing pushed or merged.

## 11. V3.5.1 — "voice engine isn't ready" reliability fix

**Symptom:** the VOICE **Test** button failed with "Synthesis failed: SILVIA's voice engine
isn't ready yet," although VoiceStudio `/generate` (profile `demo0001`) worked directly.

**Diagnosis (end-to-end, verified):** VoiceStudio `/health` = ok, SILVIA `/health` = ok,
`configured_provider=voicestudio`, `voicestudio.ready=true` — **but `tts.available=False`**.
The backend log showed the cause: at the SILVIA start in question VoiceStudio was **down**
(`WinError 10061, connection refused`), so `tts_available` was latched `False` at startup and
stayed stale after VoiceStudio came back up. It was **not** an env loss (voicestudio + demo0001
were set) and **not** a WAV/playback issue (`/generate` returned valid WAV).

**Root-cause fix (`voice_service.py`, committable):** `VoiceService.synthesize()` now
re-checks the configured provider's readiness live (`_recheck_tts()`) when the startup latch
says unavailable — `VoiceStudioTTS.health()` for VoiceStudio, the binary/model check for Piper,
the reachability check for Speaches — and unlatches it if ready **now**. It re-checks the SAME
configured provider only: **no silent fallback**.

**Config persistence (`.env`, local — gitignored):** added `TTS_PROVIDER=voicestudio`,
`VOICESTUDIO_BASE_URL=http://127.0.0.1:3900`, `VOICESTUDIO_PROFILE=demo0001` so VoiceStudio is
the explicitly configured provider across restarts (previously it relied on transient env vars;
a plain restart fell back to the `.env` default of Speaches→Piper). Piper/Speaches remain
selectable by changing `TTS_PROVIDER`.

**Error granularity (`SilviaVoice.cs`):** Capri now distinguishes, instead of one generic line —
backend **unreachable** ("Can't reach SILVIA … is it running at <url>?"), **TTS not ready**
(503, surfacing SILVIA's `detail`, e.g. "VoiceStudio is starting up (model loading)"),
**synthesis timeout** ("took too long … engine may be cold"), and **invalid audio**
("wasn't playable audio").

**Validation:** `/api/voice/synthesize` with Capri's exact text → valid WAV (~2.5 s) after the
fix; `.env`-only start (no transient env vars) selects VoiceStudio + demo0001. Tests:
voicestudio **20/20** (incl. two `_recheck_tts` race tests), voice frontend **12/12** (incl. the
new 503/timeout distinctions), regression green (awareness 15, behaviour 14, transport 10, smoke
93/2/0). Commits below; `.env` is local/gitignored; WIP + V3 hook untouched; nothing pushed.

## 12. V3.5.2 — spoken replies cut off mid-answer (synthesis-side truncation)

**Symptom:** audio stopped after the 2nd sentence (e.g. "…heist with a twist!") while the
bubble showed the whole reply.

**Diagnosis — truncation was in SYNTHESIS, not playback (evidence):** the same 148-char reply
through **direct** VoiceStudio `/generate` = **8.93 s** (complete), but through SILVIA
`/api/voice/synthesize` = **4.05 s** — the same length as its first two sentences alone. Cause:
`speech_sanitizer.sanitize_for_speech(text, max_sentences=2)` **always truncated to the first
2 sentences** (plus a 200-char cap) — a guard written for slow local TTS. VoiceStudio is fast
and chunks internally, so the cap only mangled the reply. The WAV played by Capri was correct
and complete for the (truncated) text it was given — so playback was never at fault.

**Fix:** `sanitize_for_speech` keeps all its markdown/URL/code cleaning, but the sentence and
char limits are now parameters (`max_sentences<=0` / `max_chars<=0` disable them). The caps'
**default stays 2 sentences** for the ~20 browser `speech_text` callers (unchanged), while
`voice_service.synthesize()` passes `VOICE_MAX_SENTENCES` (default **0 = whole reply**) and
`VOICE_TTS_MAX_CHARS` (default **2000**, a safety net). No arbitrary timers; playback untouched.

**Verified:** `/api/voice/synthesize` for the full reply now returns **8.92 s** (was 4.05 s),
matching direct `/generate`. Tests: `test_speech_sanitizer.py` **5/5** (default still caps to 2;
`max_sentences=0` keeps all 3 sentences; char cap is a disablable safety net; cleaning always
runs), voicestudio 20/20. Backend-only change (`speech_sanitizer.py`, `voice_service.py`,
`config.py`) — no Capri rebuild needed; WIP + hook untouched; nothing pushed.
