# CAPRI × SILVIA — V3.5 Voice & Interaction (feasibility + design)

**Status:** investigated, designed, **not implemented this session** (reason in §4).
Author: Claude (autonomous session). No voice code was written or committed.

## 1. What SILVIA already provides (verified in code)

SILVIA has a real, working speech stack — the backend is **not** the blocker:

- `POST /api/voice/transcribe` — multipart `audio` file → `TranscribeResponse { text, ... }`.
  STT via local Whisper (Speaches used when reachable, else local Whisper fallback).
  (`backend/app/api/voice.py:79`)
- `POST /api/voice/synthesize` — JSON `{ "text": ... }` → `audio/wav` bytes. TTS via local
  **Piper** (`en-us-ryan-high.onnx`). (`backend/app/api/voice.py:113`)
- `GET /api/voice/status`, `/voice/diagnostics`, `/voice/latency`; a wake-word WebSocket at
  `/voice/wake/stream`. Startup log confirms: "Voice startup health: STT=OK TTS=OK".

All are localhost HTTP — no cloud, no ElevenLabs needed.

## 2. What Capri already has (currently disabled)

The frontend already contains a full voice pipeline, **deliberately gated off in V2** (it was
flagged unstable): `Ears.cs` (mic capture + Windows STT), `Voice.cs` (ElevenLabs TTS),
`Speaker`, and mouth-from-audio animation (`Voice.Mouths`, `MouthCell`, `PlayReply`). In SILVIA
mode these paths are disabled (`ToggleFreeVoice`/`ToggleChat`/`TestVoice` show "deferred in V2").

## 3. Minimal V3.5 design (for implementation with the user present)

Smallest useful integration that reuses the above and keeps text-only intact:

1. **Explicit push-to-talk only** — a mic button/hotkey the user presses to start one capture.
   Microphone is **never continuously active**; voice stays **off unless explicitly enabled**.
2. Capture one utterance → `POST /api/voice/transcribe` → transcript.
3. Feed the transcript through the **existing** `HearSilvia` path (so the active Capri persona
   and session continuity apply unchanged), with `input_modality = "voice"`.
4. On the reply, if voice output is enabled, `POST /api/voice/synthesize` → WAV → play through
   the **existing** `PlayReply`/`Speaker` + mouth-animation path (already built for ElevenLabs;
   just swap the audio source to SILVIA's WAV).
5. **Mute** (no capture) and **Stop** (cancel in-flight capture/synthesis/playback) controls;
   both must work. Backend failure or empty transcript → fall back to text silently.

A `SilviaVoice` transport client (HTTP, like `SilviaClient`) would be unit-testable with a
scripted handler (transcribe/synthesize round-trips, errors, cancellation) exactly as the chat
transport is today.

## 4. Why it was not implemented tonight

- **The decisive parts are untestable in this unattended session.** Microphone capture and
  speaker playback need real audio hardware and a human to speak/listen; computer-use/desktop
  control was unavailable. The brief forbids claiming live mic/audio testing that did not occur,
  so shipping this blind would be unvalidated.
- **Stability risk.** The Capri voice pipeline was deferred in V2 precisely because it was
  unstable; re-enabling and re-routing it is a substantial change that could regress the stable,
  shipped V3 if landed without end-to-end audio validation.
- The brief prioritises "a fully working and tested V3 over several partially implemented later
  phases," and "document the gap" over inventing an implementation.

## 5. Recommended next step

Implement §3 in a short session **with the user available to test audio**: build the
`SilviaVoice` HTTP client with unit tests first (fully testable), then wire push-to-talk and
WAV playback, and validate one real spoken round-trip + mute/stop + text fallback together.
Keep voice disabled by default and behind an explicit MAINFRAME toggle.
