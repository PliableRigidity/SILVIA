# CAPRI × SILVIA source architecture

Investigation date: 2026-10-26  
Capri source: `capri-silvia`, upstream `https://github.com/lachydotmcg/capri-desktop`, commit `1165ff963e230d55704699894db8becd641f5e63`  
SILVIA source: current `CMD-CTR` working tree (which already contained unrelated local changes before this investigation)

## Executive conclusion

The smallest maintainable design is a **Capri-side SILVIA transport adapter**. Keep Capri's Windows Forms embodiment intact and replace the `Brain`-centred inference path with an interface implemented by `SilviaClient`. SILVIA remains the single authority for inference, conversation history, memory, tools, approvals, and autonomous workflows. Capri remains responsible for rendering, motion, desktop placement, input presentation, and playback of speech returned by SILVIA.

Do not make Capri an OpenAI-compatible proxy and do not retain Capri's Ollama/cloud tool loop in production. Those approaches preserve two orchestration systems and create conflicting memory, safety, and action semantics.

```text
keyboard / mic / proactive trigger
              |
              v
     Capri Companion (WinForms UI thread)
       | avatar state, bubble, movement, MAINFRAME
       v
     IAssistantTransport
       |
       v
     SilviaClient (HTTP/SSE + event WebSocket)
       |
       +--> POST /api/chat/stream  ----> SILVIA orchestrator
       |                                  | conversation + memory
       |                                  | capability execution
       |                                  | approvals + safety
       |                                  ` event emission
       +<-- GET/WS status/events <---------+
       |
       v
     presentation events
       +--> Capri expressions/glitch/bubble
       `--> SILVIA TTS audio when enabled
```

## Ownership boundary

| Concern | Owner after integration | Reason |
| --- | --- | --- |
| Avatar rendering, sprites, animation timing | Capri | Already implemented and tested in `app/Capri.cs` and `assets/sprites/`. |
| Dragging, falling, sitting, cursor riding, window placement | Capri | Native Win32/UI Automation behavior is tightly coupled to the `Companion` form and `Ledges`. |
| Bubble, typing box, mouth animation, MAINFRAME theme | Capri | UI implementation lives in `Talk.cs`, `Capri.cs`, and `Mainframe.cs`. |
| Inference and model selection | SILVIA | `POST /api/chat` and `/api/chat/stream` already enter SILVIA's authoritative orchestrator. |
| Conversation history and durable memory | SILVIA | Avoids Capri's separate eight-message in-memory history and duplicate persistence. |
| Tool selection, execution, approvals, safety | SILVIA | Avoids running both SILVIA capabilities and Capri `Hands`/`Computer` actions. |
| Proactive policy | SILVIA | SILVIA already has event, presence, watch, scheduled-task, and approval services. |
| Visual response to events | Capri | A narrow mapping turns trusted SILVIA event types into expressions/animations. |
| STT/TTS | SILVIA where supported; Capri as a temporary fallback only in V2 | SILVIA exposes voice APIs and wake WebSocket; migration should be staged so visual behavior is not lost. |

## Trust boundary

- Default the adapter to loopback and require an explicit opt-in before accepting a non-loopback SILVIA URL.
- Store any SILVIA API key with the existing DPAPI pattern used by Capri for credentials, never plaintext in the repository.
- Send the key in `X-API-Key` for HTTP. SILVIA's current WebSocket middleware accepts `?api_key=...`; because query strings can leak into logs, prefer adding a short-lived token or first-message authentication to SILVIA later, after separate approval.
- Never translate a display event directly into a Windows action. All consequential actions must pass through SILVIA's capability, policy, and approval path.
- Screen capture is off by default, visually indicated, scoped to the active display/window, and sent only to the configured SILVIA endpoint after explicit permission.

## Evidence boundary

This report is source-based. No installed Capri executable was launched or reverse-engineered after the source repository was supplied. No SILVIA application code, data, `.env`, logs, or databases were modified or read for secrets. The upstream clone remains clean.
