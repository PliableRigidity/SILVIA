# CAPRI × SILVIA — V2 Integration

**Status:** V2 complete and validated; V2.1 MAINFRAME UX rework complete (see §9).
**Repo:** `capri-silvia/` (branch `codex/v2-silvia-integration`)
**V1 baseline:** `0168521 Validate Windows build and fix DPI layout overlaps` (intact, unchanged)
**Author of V2 implementation:** OpenAI Codex (handed off mid-stream). **V2 validation, live validation and V2.1:** Claude.

This document distinguishes two kinds of evidence:

- **[Claude]** — tests Claude ran directly in this session on this machine (2026-10-26).
- **[Codex, reported]** — claims from the Codex handoff that Claude did **not** independently re-run.

---

## 1. Integration architecture

Capri Desktop (Windows Forms desktop companion) now talks to the SILVIA backend as its
sole intelligence provider. The character, physics, dragging, perching, speech bubbles,
expressions and MAINFRAME configurator are unchanged; only the "brain" wiring changed.

```
┌─────────────────────────────┐        HTTP/JSON         ┌──────────────────────────────┐
│ Capri Desktop (WinForms)    │                          │ SILVIA backend (FastAPI)       │
│                             │  GET  /health            │                                │
│  Companion (Capri.cs)       │ ───────────────────────► │  /health  → status/service/ver │
│    └─ HearSilvia()          │  POST /api/chat          │  /api/chat → AssistantResponse │
│         └─ IAssistantTransport  ───────────────────►   │                                │
│              └─ SilviaClient│ ◄─────────────────────── │  inference · memory · tools ·  │
│  Mainframe.cs (SILVIA mode) │        AssistantReply    │  safety · approvals            │
└─────────────────────────────┘                          └──────────────────────────────┘
```

Key design points:

- **Single backend.** Production Capri routes every turn to SILVIA. There is no Ollama,
  cloud-provider or embedded-agent path in the production code path.
- **Thin transport.** `SilviaClient` is a pure HTTP/JSON client. It performs no inference,
  no provider fallback, and no client-side tool execution. SILVIA owns all intelligence.
- **Legacy retained only for smoke tests.** The original "Brain" / Cloud / Voice / Agent
  code remains compiled in, but is reachable only when the process runs in smoke-test mode
  (`testing == true`). Production (`testing == false`) never constructs or calls it.

### Files that carry the integration

| File | Change | Purpose |
|------|--------|---------|
| `app/AssistantTransport.cs` | **new** | Transport contract + `SilviaClient` HTTP implementation |
| `app/Capri.cs` | modified | Production init routes to SILVIA; `HearSilvia()`; isolation (mutex/appdata); legacy gated behind `testing` |
| `app/Mainframe.cs` | modified | `UseSilviaMode()`, `ShowSilviaState()`, SILVIA-aware Connect/Reconnect UI |
| `build-windows.ps1` | modified | `System.Net.Http` reference; `-TransportTests` build target |
| `validation/V2TransportValidationProgram.cs` | **new** | Focused offline transport tests + optional `--live` check |

---

## 2. Protocol and session handling

### Health — `GET /health`

Response the client requires (verified against backend source
`backend/app/core/application.py:697`):

```json
{ "status": "ok", "service": "silvia", "version": "4.0.0" }
```

`SilviaClient.CheckHealthAsync` treats the server as healthy only when `status == "ok"`
**and** `service == "silvia"` (case-insensitive). Anything else is reported as a
`Malformed` error ("The server did not identify itself as SILVIA"), so Capri will not
silently talk to a non-SILVIA server on that address.

### Chat — `POST /api/chat`

Request body sent by the client (matches `AssistantRequest`,
`backend/app/models/assistant.py:9`):

```json
{
  "query": "<user text, trimmed, max 10000 chars>",
  "mode": "auto",
  "session_id": "capri-desktop:<guid-hex>",
  "metadata": { "client": "capri-silvia", "input_modality": "text" }
}
```

Response consumed by the client (matches `AssistantResponse`,
`backend/app/models/assistant.py:43`):

```json
{ "answer": "...", "expects_reply": false, "followup_reason": "none", ... }
```

The client reads only `answer`, `expects_reply`, `followup_reason` and ignores the rest.
An empty/whitespace `answer` is treated as a `Malformed` error.

### Session continuity

- A session id is created **once** per install: `capri-desktop:<guid>`, stored in
  `Preferences.SilviaSession` and persisted. Every turn reuses it, so SILVIA keeps
  conversation context across turns and restarts.
- Configurable backend address: `SILVIA_URL` env var → `Preferences.SilviaUrl` →
  default `http://127.0.0.1:8000`. Addresses are normalized/validated
  (`NormalizeAddress`); query strings and fragments are rejected.

### Authentication

- Optional API key via `SILVIA_API_KEY` env var, sent as the `X-API-Key` header
  (matches `backend/app/core/auth_middleware.py:42`; backend also exempts localhost).
- The key is **never** persisted to preferences and **never** logged or echoed in UI
  messages or error text.

### Threading, cancellation, de-duplication

- All I/O is `async`/`await` on `HttpClient`; the WinForms UI thread is never blocked.
  UI updates marshal back via `Post(...)` / the captured sync context.
- Each turn uses a fresh `CancellationTokenSource`; starting a new turn cancels the
  previous in-flight request (`CancelAssistant`). An `asking` ticket guards against
  applying a stale/late reply.
- Per-request timeout is bounded (`DefaultTimeout = 90 s`) via a linked token, distinct
  from user cancellation. No automatic retry, so a dropped request is never silently
  resent or duplicated — recovery is an explicit later submission.

---

## 3. Backend isolation (coexistence with installed Capri)

Production Capri uses distinct OS identifiers so a user's installed upstream Capri and
this SILVIA build can run side by side:

| Resource | Upstream / smoke | SILVIA production |
|----------|------------------|-------------------|
| Mutex | `Local\Capri.Desktop.<sid>[.Test]` | `Local\Capri.Silvia.Desktop.<sid>` |
| Restore event | `Local\Capri.Restore.<sid>[.Test]` | `Local\Capri.Silvia.Restore.<sid>` |
| Local app data | `%LocalAppData%\Capri` | `%LocalAppData%\Capri-Silvia` |

The MAINFRAME header switches from `BRAIN >` to `SILVIA >` and the status line reads
`SILVIA · Connected` / `· Thinking` / `· Connecting` / `· Disconnected`, color-coded.
Provider/model pickers, voice settings and screen-watch controls are hidden in SILVIA
mode; the text field becomes the backend address with a `Reconnect` action.

### V2 scope deferrals (intentional, not regressions)

Voice (TTS/STT/free voice), the Ctrl+Alt+V / Ctrl+Alt+N hotkeys, and screen watching are
deferred in V2. The corresponding controls either show a clear "deferred in V2" notice or
are hidden. These are deliberate scope boundaries for V2, consistent with the handoff
("Do not add autonomous screen watching or desktop control").

---

## 4. Testing evidence

### [Claude] Build — all targets compile

Command (Roslyn via existing VS Build Tools, `build-windows.ps1`):

```
powershell -File capri-silvia\build-windows.ps1                     # production
powershell -File capri-silvia\build-windows.ps1 -TransportTests     # V2 transport tests
powershell -File capri-silvia\build-windows.ps1 -ValidationHarness  # V1 visual harness
```

Result: all three link successfully. Only benign `CS0649` warnings (fields populated by
`DataContract` JSON deserialization — a pre-existing, codebase-wide pattern). Artifacts:

- `Capri.exe`  SHA256 `B07D43187D6C030A0930FC06778DD83B558492E32EFEE5F449BA611DDC63F701`
- `Capri.TransportTests.exe`  SHA256 `F91653B0EFF9EEDC6CF556A3C8DF9FF8B683A56F3B620D839F08DFEAF4CC8564`
- `Capri.Validation.exe`  SHA256 `AD71107200CA6041F22738233BA99309FFF723C27BAE82E277E50016EB1951C7`

### [Claude] V2 transport tests — 8/8 PASS

`Capri.TransportTests.exe` (offline; scripted `HttpMessageHandler`, no live backend, no
real credentials, no installed Capri data). Exit 0. All checks passed:

1. Health, authentication header, structured replies, consecutive turns, stable session continuity
2. Backend unavailable → distinct error
3. Request timeout bounded and distinct
4. Malformed responses rejected
5. Authentication rejection distinct and does not expose credentials
6. Asynchronous submission yields immediately; cancellation interrupts the in-flight request
7. Interrupted connection recovers on an explicit later submission without retrying/duplicating
8. Transport contains no inference, provider fallback or client-side tool execution path

### [Claude] Protocol contract cross-check against backend source

Verified the client's wire contract against the actual SILVIA backend source (not just the
handoff): `/health` payload, `AssistantRequest` fields (`query`/`mode`/`session_id`/
`metadata`, `query` max 10000), `AssistantResponse` fields (`answer`/`expects_reply`/
`followup_reason`), and the `X-API-Key` auth middleware. All match.

### [Claude] Upstream smoke suite — 95 lines, 93 PASS / 2 LIMIT / 0 FAIL

`Capri.exe --smoke-test <isolated-temp-dir>` (single instance, isolated data directory).
Exit 0 (`TestFailed == false`). `smoke-test.txt` contained exactly 95 lines: 93 `PASS`,
0 `FAIL`, 2 `LIMIT`. The two `LIMIT` lines are the known manual-check items:

- Free voice chat uses a stand-in for Windows online dictation; a real mic needs a manual check.
- Handler-driven integration test; physical mouse input and tray UI require a manual check.

The smoke suite runs the isolated legacy path by design (regression coverage for the
retained upstream behavior); it contains no SILVIA references.

### [Claude] V1 visual/DPI layout harness — no overlaps

`Capri.Validation.exe <isolated-temp-dir>` opens the MAINFRAME in isolated mode and writes
`mainframe-layout.txt`. 42 visible controls at DPI 96 with `Overlap=` empty (no overlapping
bounds), confirming the V1.1 DPI fix is intact. Note: this harness is a blocking GUI
(`Application.Run`); it does not self-terminate headless and was closed after it wrote its
layout file.

### [Claude] Live SILVIA backend — health, two-turn continuity, disconnect

Claude started the real backend with its documented dev command (README line 133),
bound to loopback (`python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
--reload`) — no dependency installs, no config changes. Startup health: Database OK
(45 tables), Ollama OK (18 models), chat model `qwen2.5:3b` pre-warmed.

- **`/health` ready:** `GET /health` → `{"status":"ok","service":"silvia","version":"4.0.0"}`.
- **Live two-turn continuity (production transport):** `Capri.TransportTests.exe --live
  http://127.0.0.1:8000` drove the real `SilviaClient` against the live backend on one
  session id. Turn 1 stored nonce `violet-otter-731`; turn 2 recalled it
  ("The integration-test nonce you gave me was violet-otter-731."). Exit 0 — session
  continuity confirmed end-to-end through the exact transport production Capri uses.
- **Launched Capri connected:** the production `Capri.exe` (isolated instance) was
  launched against the live backend; its startup `ConnectSilvia()` produced a
  `GET /health → 200 OK` in the backend access log, confirming the real GUI reached SILVIA.
- **Disconnect / no fallback (live):** `Capri.TransportTests.exe --live http://127.0.0.1:9`
  (unreachable) returned the distinct `AssistantTransportException: SILVIA is unavailable
  at http://127.0.0.1:9` and exit 1 — no provider fallback (the transport contains no
  inference/Ollama/cloud path; the offline suite's "backend unavailable" and "no fallback"
  checks also pass).

### Live GUI steps requiring manual verification (computer use unavailable)

Desktop-control (computer use) tools were not available to this session, so Claude could
not itself click/type into the Capri window or read its speech bubble. These visual steps
were **not** independently verified by Claude and require manual confirmation (the user
confirmed item 1 from their own screenshot during this session):

1. MAINFRAME visually displays `SILVIA · Connected` — **confirmed by the user's screenshot.**
2. Sending a message through Capri's visible chat input and seeing the reply render in the
   speech bubble — **manual.** (The transport path is proven live above; only the WinForms
   typer→bubble rendering is unverified by Claude.)
3. A second message preserving conversation context in the bubble — **manual** (continuity
   proven at the transport level above).
4. Avatar animations and UI responsiveness during a live turn — **manual.**
5. On disconnect, the MAINFRAME shows a clear error with no Ollama fallback — error path and
   no-fallback proven at the transport level above; the **on-screen** display is **manual.**

---

## 5. Build and launch instructions

**Prerequisites:** Windows, Visual Studio Build Tools 2019+ with the Roslyn C# compiler
(`csc.exe`), .NET Framework v4.0.30319, Windows 10 SDK UnionMetadata. These were already
present and used for V1.

**Build production:**

```
powershell -ExecutionPolicy Bypass -File capri-silvia\build-windows.ps1
```

**Run against SILVIA:**

1. Start the SILVIA backend (from `backend/`) so `GET /health` on its address returns
   `{"status":"ok","service":"silvia",...}`.
2. (Optional) set `SILVIA_URL` (default `http://127.0.0.1:8000`) and, if the backend has
   `API_KEY` configured for non-localhost, `SILVIA_API_KEY`.
3. Launch `artifacts\windows\Capri.exe`. The MAINFRAME shows `SILVIA >` and connects on
   start; type in the talk pill to converse. The address field doubles as Reconnect.

---

## 6. Remaining limitations

- **Text-only in V2.** Voice (TTS/STT/free voice chat) and the talk/mute hotkeys are
  deferred; controls show a "deferred in V2" notice.
- **No screen awareness / desktop control.** `Watch my screen` is disabled in SILVIA mode.
- **Streaming unused.** The backend exposes `POST /api/chat/stream`; V2 uses the non-stream
  `POST /api/chat`. Answers appear after SILVIA finishes (a "still working…" state shows
  after ~8 s).
- **Smoke suite covers the legacy isolated path**, not the SILVIA transport (the transport
  has its own dedicated suite).

## 7. Known regressions

None identified. V1 baseline (`0168521`) is unchanged; the upstream smoke suite passes at
the same 95-line result reported for V1, and the V1 DPI layout harness shows no overlaps.

## 8. Next steps for V3

- Re-introduce voice (TTS/STT) routed through SILVIA rather than the legacy ElevenLabs/
  dictation path, driving mic re-open from `expects_reply`.
- Consider streaming (`/api/chat/stream`) for incremental answer display.
- Surface SILVIA tool/approval activity (safety gates, workflows) in the speech bubble or
  MAINFRAME.
- Personality layer and (gated) screen awareness — explicitly out of scope until then.

---

## 9. V2.1 — MAINFRAME UX rework

V2 left the MAINFRAME opening on first launch and sized for the removed legacy BRAIN/VOICE
controls, leaving large empty areas. V2.1 makes Capri a lightweight avatar companion whose
settings panel is compact and on-demand. Changes are minimal and confined to two files.

### Changed files (V2.1)

| File | Change |
|------|--------|
| `app/Capri.cs` | `OnShown`: production (SILVIA) startup no longer opens the MAINFRAME — avatar only; the panel opens on demand. Smoke/test startup unchanged. |
| `app/Mainframe.cs` | SILVIA-mode compact layout: `ArrangeSilvia()` + a `silviaMode` branch in `Arrange()` and `OnPaint()`; new layout constants. |

### Behaviour

1. **Avatar-only startup** — `OnShown` opens the MAINFRAME minimized only in smoke/test mode;
   in production it shows just the avatar and marks `Welcomed`. No first-run panel is needed
   because SILVIA mode has no keys/models to configure.
2. **On-demand open** — unchanged existing paths: tray menu "Open Capri Mainframe" and the
   avatar right-click menu (`Capri.cs`), both calling `mainframe.Restore()`.
3. **Connection survives a hidden/closed panel** — the SILVIA transport lives in `Companion`,
   not `Mainframe`; `ConnectSilvia()` runs at startup regardless of panel visibility.
4. **Close ≠ quit** (pre-existing, preserved) — `OnFormClosing` cancels a user close and
   minimizes instead; only `Quit Capri` / `capri.Quit()` exits.
5. **Movable** (pre-existing, preserved) — `WndProc` maps `WM_NCHITTEST` HTCLIENT→HTCAPTION,
   so the borderless window drags from anywhere.
6. **Fixed compact size** — per the request, a clean compact fixed-size window is used rather
   than a custom borderless resize system. SILVIA-mode client height is `SilviaTall` (400 vs.
   the legacy ~752), width unchanged (380). The backend box sits under the status line; the
   CAPRI controls are lifted to fill the old BRAIN/VOICE gap, and the hidden Watch/glance rows
   are collapsed (`SilviaGlanceCollapse`).
7. **No duplicate windows** (pre-existing, preserved) — a single `Mainframe` instance;
   `Restore()` only un-minimizes/activates.
8. **Theme preserved** — same cyan plate border, red section accent bars (two, for the SILVIA
   status/URL and CAPRI blocks), scanline backdrop and fonts; `OnPaint` keeps all of it.
9. **Retained controls** — SILVIA status + backend URL/Reconnect; Hide/Bring/Ride; size
   (Small/Medium/Large/Huge); Idle motion; Always on top; Check for updates; Quit; version note.

### V2.1 validation

- **[Claude] Build** — all three targets compile (benign `CS0649` only).
- **[Claude] Transport tests** — 8/8 PASS (exit 0) on the rebuilt binary.
- **[Claude] Smoke suite** — 95 lines, 93 PASS / 0 FAIL / 2 LIMIT (exit 0) on the V2.1
  production build; the suite's exact right-click-menu assertion (`Capri.cs:3680`) still
  passes, confirming the menu items are unchanged.
- **[Claude] Layout** — SILVIA-mode control coordinates verified arithmetically (no vertical
  overlap; all visible controls within the 400px client height). Because the compact branch
  runs only in production (not smoke/test), the legacy V1 DPI harness does not exercise it.
- **Manual verification required** — on-screen confirmation that startup shows avatar-only,
  the panel opens from tray/menu, closes without quitting, reopens without duplicates, and
  has no overlapping/clipped controls at 100/125/150% scaling (computer use was unavailable
  this session). The compact layout uses the same DPI-scaling path (`Scaled()`/`DeviceScale`)
  the V1 harness validated for the legacy layout.

---

### Attribution / licensing

Capri Desktop is © 2026 Lachy (https://github.com/lachydotmcg), licensed under PolyForm
Noncommercial 1.0.0 (`capri-silvia/LICENSE.md`). New source files carry the required
copyright/licence notice; font and asset attributions are preserved. Original upstream
repo: https://github.com/lachydotmcg/capri-desktop.
