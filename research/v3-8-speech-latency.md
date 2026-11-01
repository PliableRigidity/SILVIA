# CAPRI × SILVIA — V3.8 Low-Latency Speech & Text Synchronisation

Goal: cut the delay between Capri's text appearing and her speech starting, so she
feels like a real-time character, without changing the custom Capri voice.

## 1. Diagnosis (measured, warm model, RTX 4090, VoiceStudio 0.5.7 / OmniVoice)

Pipeline: SILVIA generates the reply text → Capri shows it → the voice client POSTs
the text to `/api/voice/synthesize` → SILVIA calls VoiceStudio `/generate` → one WAV
comes back → Capri plays it (`SoundPlayer`) and animates the mouth from the samples.

Instrumented `/api/voice/synthesize` and VoiceStudio `/generate` directly
(`scratchpad/measure_latency.py`):

| Reply | spoken chars | audio | synth wall (first byte = full) |
|---|---|---|---|
| short greeting | 10 | 1.6 s | ~2.2 s |
| two-sentence social | 78 | 7.5 s | ~3.2 s |
| long technical | 563 | 54.6 s | **~14–17 s** |

**The lag is synthesis time, not transport or playback.** OmniVoice is a diffusion
model (`num_step`, `guidance_scale`): it renders the *entire* reply before returning
the first byte. On loopback, first-byte ≈ full response, so transport is negligible,
and `SoundPlayer` needs the whole WAV anyway. The cost is roughly a fixed ~1.5 s per
call plus ~0.28 × audio-seconds; the voice speaks ~10 chars/s. So a long reply waits
~15 s in silence while the text has already scrolled past — exactly the reported gap.

## 2. Streaming investigation — why it does not help here

VoiceStudio exposes `/generate?stream=true` and an OpenAI-style `/v1/audio/speech`
with `stream_format: audio|sse`. Probed live:

- `/generate stream=true` emits **JSON/SSE** first (`{"ty…`), not audio; the first
  real content for the long reply arrives at ~13.7 s — no useful head start, and the
  bytes are **not an independently-decodable WAV**, so they are unsafe to hand to
  `SoundPlayer` (the brief's explicit warning holds: an arbitrary byte chunk is not a
  playable WAV).

Byte-streaming (option B) is therefore unsuitable. The LLM is not the bottleneck
(text already streams in fast), so token-stream→TTS (option D) is unnecessary. That
leaves **option C: sentence-level synthesis with sequential playback.**

## 3. Implementation (frontend only — zero backend change, zero backend risk)

`/api/voice/synthesize` is unchanged: each call still returns one complete WAV. The
frontend splits a reply and plays it chunk-by-chunk so the **first short chunk**
synthesises fast and starts speaking, while the rest render in the background.

- `app/SpeechChunker.cs` — deterministic sentence splitter. First chunk kept small
  for fast first audio but ≥ `FirstMin` (70 chars) so its playback outlasts the next
  chunk's synth (no gap); later chunks fill to `RestMax` (240), roughly uniform. A
  sentence longer than the cap is split on word boundaries. Concatenation of the
  chunks is exactly the (whitespace-normalised) spoken text — nothing dropped. Short
  replies return a single chunk → caller keeps the proven one-shot path.
- `app/SpeechStream.cs` — a producer/consumer player. Producer synthesises chunks in
  order (at most `Prefetch`=2 ahead); consumer plays each **complete** WAV strictly in
  order via `Voice.PlaySync`, one at a time — no overlap, no drops, no duplicates.
  Cancellation (new turn, Stop, Speak-replies off, close) cuts the current clip and
  exits both threads; `OnDone` fires once. synth/play/stop are delegates so the logic
  is unit-tested with fakes.
- `app/Voice.cs` — added `PlaySync` (blocking, lock-guarded with `Stop`).
- `app/Capri.cs` — `Answer()` routes a multi-chunk SILVIA reply to `AnswerStreamed`;
  short replies and the ElevenLabs fallback keep the one-shot path. `PlaySegment`
  reveals the whole reply text once, paced to the measured voice rate so reading
  stays in sync, and drives the mouth from each segment's own audio. The `VoiceWait`
  text fallback still fires if the first chunk is slow. Streaming is cancelled on new
  turn / Stop / Speak-off / close.

Text/speech sync: the full reply text is shown when the first audio starts and typed
out at the voice's measured chars/s. Because playback is continuous (producer stays
ahead), the text tracks the speech rather than running sentences ahead.

## 4. Measured improvement (`scratchpad/measure_v38.py`, live backend)

| Reply | chunks | OLD first-audio | NEW first-audio | gaps | full reply |
|---|---|---|---|---|---|
| short greeting | 1 | 2.4 s | 2.4 s (unchanged) | — | ✓ |
| two-sentence social | 1 | 3.2 s | 3.0 s (one-shot) | — | ✓ |
| **long technical** | 4 | **~14.6 s (median)** | **~4.6 s** | **[0, 0, 0]** | ✓ in order |

Long-reply time-to-first-speech drops ~3.2× (−10 s) with **no playback gaps** and the
complete reply still spoken in order. Short/medium replies are untouched.

Trade-off: `FirstMin`=70 is deliberately conservative — a one-sentence first chunk
could start audio at ~2.3 s but risks a ~0.5 s gap before chunk two. Zero gaps and
complete, ordered speech were prioritised over shaving the last ~2 s, per the brief
("never sacrifice complete spoken replies merely to reduce latency").

## 5. Tests

- `app/SpeechChunker.cs` + `app/SpeechStream.cs` covered by the embedded smoke suite
  (`Capri.exe --smoke-test`): chunk ordering with no text dropped, first chunk not
  tiny, size bounds, in-order playback with no overlap/duplicates, cancel stops after
  the current segment, and a synth failure surfaces without a false completion.
  **94/94 smoke checks pass.**
- Voice validation harness (`build -VoiceTests`): all pass, incl. ten consecutive
  synthesis requests (streaming robustness) and the error/fallback mapping.
- Backend: no changes, so backend/voice/personality/routing tests are unaffected.

Not verified by me: actual audible quality and perceived sync — needs the user's ear
(MAINFRAME → VOICE, or a normal multi-sentence reply). The custom Capri voice profile,
reference audio and VoiceStudio install are untouched.

## 6. GPU note

VoiceStudio (OmniVoice) and SILVIA's LLM share the 4090. Chunked synthesis issues the
same total work as one-shot plus a small fixed per-call overhead (~1.5 s × extra
chunks), overlapped with playback, so wall-clock to the final word ≈ the audio length
either way; only the *first* word arrives far sooner. No new concurrent GPU load.
