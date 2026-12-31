# CAPRI × SILVIA integration plan

## Decision

Choose **source-level transport replacement in the isolated Capri clone**.

| Strategy | Fit | Main risk | Decision |
| --- | --- | --- | --- |
| Replace Capri AI transport with a SILVIA adapter | Smallest change that preserves the avatar and makes SILVIA authoritative | `Companion` is highly coupled, so the seam needs tests | **Recommended** |
| Run original Capri and bridge externally | Avoids source changes | No stable external control API; leaves Capri's separate inference/tools/memory active | Reject for production |
| Reconstruct avatar/UI independently | Maximum ownership and architectural cleanliness | Highest visual-regression cost; duplicates mature physics/window work | Defer unless licensing or maintenance forces it |

## Proposed code boundary

Add to the isolated Capri development branch only:

```csharp
interface IAssistantTransport : IDisposable
{
    event Action<AssistantConnectionState> StateChanged;
    event Action<AssistantEvent> EventReceived;
    Task<AssistantReply> SendAsync(AssistantTurn turn, CancellationToken cancel);
    Task<AssistantHealth> CheckHealthAsync(CancellationToken cancel);
}
```

`AssistantTurn` carries text, session ID, input modality, bounded context, and optional permitted screen image. `AssistantReply` carries answer, `expects_reply`, follow-up reason, optional audio, and presentation hints. Presentation hints are advisory and allowlisted; arbitrary backend strings cannot select methods or execute code.

`SilviaClient` should:

- use `HttpClient` asynchronously and never block the WinForms UI thread;
- call `/health`, then `/api/chat/stream` (or `/api/chat` until cancellation/progress semantics justify SSE);
- parse the existing SSE `full` event and ignore unknown fields for forward compatibility;
- attach a stable session ID and metadata `{ client: "capri-silvia", personality_profile, input_modality }`;
- cancel stale turns and discard replies whose request ID no longer matches;
- reconnect the event WebSocket with capped exponential backoff and jitter;
- expose connection state without silently falling back to Ollama or cloud providers.

`Companion` should depend on `IAssistantTransport`, map state to existing `TalkState`, and keep `Answer`/voice/mouth/animation presentation. `LegacyCapriTransport` may exist only as a test oracle during V1/V2 and must be excluded or explicitly disabled in the SILVIA distribution.

## MAINFRAME redesign

Preserve the custom paint, scanlines, typography, cyan/red accents, shaped window, and existing movement/update sections. Replace the current BRAIN provider/model/key/setup block with:

### SILVIA

- Backend URL (default loopback), Connect/Disconnect, health indicator, last successful contact, backend version if exposed.
- API-key entry with DPAPI storage and masked tail; no key in `settings.json`, logs, screenshots, or source.
- Session reset button that clears the client session only after confirmation; durable-memory deletion remains a SILVIA operation with its own approval.

### PERSONALITY

- Profile: `Silvia`, `Capri`, or `Custom`.
- Humour and sarcasm sliders with plain labels and bounded numeric values.
- Proactivity: Off / Important only / Balanced. No unbounded “chaos” mode.
- Personality is response style, not authority. It cannot weaken safety, grounding, approval, or tool policy.

### AWARENESS

- Foreground application metadata permission.
- Screen snapshot permission, off by default, with clear active indicator.
- Proactive interval and quiet hours.
- Never expose raw accessibility text or screenshots unless the corresponding permission is on.

### AVATAR

- Existing size, motion, always-on-top, sitting, wandering, and watch controls.
- Appearance/animation toggles only where current assets support them.

### SPEECH

- SILVIA STT/TTS availability and provider status.
- Microphone selection, wake-word toggle, speak replies, volume/rate where supported.
- Hide unsupported controls instead of retaining ElevenLabs credentials as a second voice agent.

## Personality design

Personality should be server-authoritative configuration passed through SILVIA's persona layer, not a client-side prompt prepended to every turn. Use bounded traits such as humour, sarcasm, playfulness, brevity, and proactive frequency. Define hard invariants:

- facts, uncertainty, tool results, and approval requirements are never altered for style;
- no jokes during errors, safety incidents, sensitive personal content, or approval prompts;
- avoid repeated catchphrases and unsolicited remarks;
- critical actions receive concise literal confirmation language;
- a local UI “quiet now” control immediately suppresses proactive speech without disabling essential alerts.

## Incremental milestones

### V1 — Reproducible unmodified Capri baseline

Work:

1. Preserve upstream `main` and create a `codex/capri-silvia` development branch.
2. Establish the official/known Windows compile inputs without guessing. The repository currently lacks a Windows project/build script.
3. Add only build plumbing needed to compile the unchanged source and embed the exact sprites, icon, font, manifest, and assembly metadata.
4. Run `--smoke-test` in an isolated temporary data directory; never against the user's installed Capri state.

Acceptance tests:

- Clean clone builds with one documented command on Windows.
- Upstream embedded smoke suite passes.
- Manual visual checklist: transparent avatar, idle/blink/glitch/grin/sleep/wake/dangle/perch/mouth; drag, fall, sit, hang, cursor ride; multi-monitor/DPI; MAINFRAME and tray behavior.
- File hashes of source assets remain unchanged.

Rollback:

- Delete build outputs and revert the build-only commit on the development branch. Upstream `main`, installed Capri, and SILVIA remain untouched.

### V2 — SILVIA transport replaces Capri inference

Work:

1. Introduce transport DTOs/interface and a `SilviaClient`.
2. Route typed turns to SILVIA using a stable session ID.
3. Drive bubble/thinking/error/cancellation states from typed responses.
4. Disable `Brain` provider discovery, `Engine` startup/download, cloud key UI, `Agent` conversation, and model-driven `Hands`/`Computer` execution in the SILVIA build—without deleting rendering/interaction code.
5. Add SILVIA connection controls to MAINFRAME.

Acceptance tests:

- With Ollama stopped and no Capri cloud keys, a typed Capri turn reaches SILVIA and displays the exact `AssistantResponse.answer`.
- Same session preserves follow-up context; a new session does not inherit transient context unexpectedly.
- Backend unavailable/401/timeout/cancel states are distinct and do not freeze the UI.
- Rapid consecutive prompts cannot display stale replies.
- No outbound request from the Capri build targets Ollama, NVIDIA, OpenAI, Anthropic, DeepSeek, or ElevenLabs conversational-agent endpoints.
- No `Hands.Do`/`Computer.Act` occurs from assistant response text.
- All V1 visual tests still pass.

Rollback:

- Feature flag selects the inert/offline transport during development; revert the V2 commits to return to the V1 source baseline. Do not silently reactivate legacy providers in a shipped build.

### V3 — Personality and humour

Work:

- Add bounded profile settings and transmit them as structured metadata/configuration.
- Implement the actual style policy in SILVIA's persona layer only after separate approval to modify SILVIA.
- Add repetition/quiet-time controls and neutral handling for sensitive/critical contexts.

Acceptance tests:

- Identical factual/tool outcome across personality settings; only wording changes.
- Sarcasm/humour boundaries hold for approvals, failures, safety, and sensitive fixtures.
- Settings persist without credentials and take effect on the next turn.
- Repetition budget prevents recurring unsolicited catchphrases.

Rollback:

- Set profile to `Silvia` and omit personality metadata; revert personality UI/policy commits independently of V2 transport.

### V4 — Event-driven awareness

Work:

- Define/version typed SILVIA client events.
- Add explicit foreground-app and screen-snapshot permissions.
- Convert Capri's timer-based `CheckGlance` into a bounded event/request flow; SILVIA decides whether a comment is warranted.
- Map an allowlist of event types to avatar reactions.

Acceptance tests:

- No screen capture or accessibility text leaves the client when permission is off.
- Visible indicator is active during capture/watch.
- Duplicate/debounced events do not produce repeated comments.
- Unknown event types cause no action.
- Disconnect/reconnect does not replay stale remarks.

Rollback:

- Disable awareness permission and event subscription; typed V2 chat remains functional. Revert V4 commits without touching transport.

### V5 — Proactivity and approved JARVIS-style actions

Work:

- Subscribe to SILVIA reminders/watch/scheduled-task/presence events.
- Render approval requests as explicit, non-sarcastic choices tied to an expiring action ID.
- Keep all execution and audit records in SILVIA; Capri is an approval/presentation client.
- Add quiet hours, rate limits, importance thresholds, dismiss/snooze, and “quiet now”.

Acceptance tests:

- Consequential actions never execute without the required SILVIA approval.
- Approval IDs are single-use, expire, and cannot be approved by unrelated chat text.
- Denial/cancel is final and visibly acknowledged.
- Rate/quiet rules suppress low-priority remarks while essential alerts remain visible.
- Audit trail identifies request, approval/denial, executor, result, and session.

Rollback:

- Server/client feature flag disables proactive subscription and approval UI while V2 chat remains intact; revert V5 commits independently.

## Validation gate before implementation

Approve these decisions before V2 work:

1. Capri remains the embodiment client; SILVIA is the sole intelligence/action authority.
2. Loopback HTTP/SSE plus event WebSocket is acceptable for the first adapter.
3. Legacy Capri inference/actions are disabled, not used as an automatic fallback.
4. Personality policy belongs in SILVIA, while sliders and presentation live in Capri.
5. Personal/noncommercial licensing is acceptable, with the upstream Required Notice, PolyForm terms, and OFL font notice preserved.
6. V1 may add a Windows build project/script to the isolated clone because upstream does not provide one.

No V2-V5 implementation should begin until this gate is reviewed.
