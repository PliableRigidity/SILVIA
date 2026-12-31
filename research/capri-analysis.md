# Capri Desktop source analysis

## Source and build status

- The isolated clone is at commit `1165ff963e230d55704699894db8becd641f5e63`; its working tree was clean at inspection time.
- The full Windows application is a native C# Windows Forms program. `app/Capri.cs:23` contains the `[STAThread]` entry point and starts a single-instance `Companion` form.
- The full Windows source has no solution, project file, build script, or documented compiler command. `cross/Capri.Cross.csproj` targets .NET 10 but builds the reduced macOS/Linux preview, not the Windows app.
- The host has no `dotnet` command. Only legacy .NET Framework `csc.exe` installations were observed. No build was attempted and no tool was installed.
- The Windows source contains an extensive `--smoke-test` path in `Capri.cs`; it is suitable for the V1 baseline after a reproducible build definition is recovered or added.

## Runtime composition

`Program.Main` enables per-monitor DPI awareness, enforces one instance per Windows user with a named mutex, and uses an event handle to restore the existing instance. Normal state is stored below `%LOCALAPPDATA%\Capri`; smoke mode redirects state to a supplied test directory (`app/Capri.cs:23-50`).

The central class is `Companion : Form` (`app/Capri.cs:361`). It is both composition root and UI state machine. It constructs or owns:

- sprite `Clip` objects and the animation/rendering timers;
- tray menu, transparent layered avatar window, drag/fall/sit/cursor-riding state;
- `Brain`, `Engine`, `Mainframe`, `TalkPill`, `SpeechBox`, and `TypeBox`;
- `Voice`, `Ears`, `Speaker`, `Dictation`, and optional `Agent` voice session;
- proactive screen-glance state and the bridge to `Hands`/`Computer`.

This means files are not independent modules. The integration must introduce a seam at the conversation transport while leaving `Companion` as the embodiment coordinator.

## Named components and actual dependencies

### `app/Capri.cs`

- Loads all animation strips by manifest resource name `Capri.Sprite.<name>.png`.
- Declares exact frame counts/rates for idle, blink, grin, glitch, dangle, sleep, wake, perch variants, and mouth animation (`Capri.cs:363-376`).
- Creates a borderless, taskbar-hidden, topmost layered window. `CreateParams` adds layered/tool/no-activate extended styles, preserving the desktop-companion behavior.
- Runs animation frames every 33 ms and supervisory signals every 250 ms (`Capri.cs` constructor near lines 645-670).
- Routes typed input through `Hear`, asynchronous thinking, and `Answer`; `Brain.Ask` is the current text inference boundary (around `Capri.cs:2705-2760`).
- Binds `Hands.Look` and `Hands.Work` to screen and computer-job functions. The proactive glance flow captures a screen, asks the brain for a one-line reaction, remembers it, and renders the reply (`Capri.cs:1513-1559`).
- Contains a large embedded smoke suite covering animation, window behavior, MAINFRAME layout, AI transports, actions, vision, voice, update security, cancellation, and stale-response handling.

### `app/Brain.cs`

- Owns Capri's existing LLM abstraction, but it is not a neutral interface.
- Supports Ollama, a bundled local OpenAI-compatible engine, and OpenAI/Anthropic/DeepSeek/NVIDIA endpoints (`Brain.cs:234-239`, `401-707`).
- Maintains an in-memory history capped at eight messages (`Brain.cs:253`, `551-559`).
- Builds Capri's personality prompt, filters output, parses provider tool calls, and invokes `Act` (currently `Hands.Do`).
- `Ask` is a high-level chat/tool loop. `Step` is a lower-level computer-control loop used by `Job` and `Computer`.
- `See` sends screenshots to a multimodal provider.
- This class should be bypassed by the production SILVIA adapter, not extended with another provider branch. Keeping its provider/tool loop active would create a second AI backend.

### `app/Agent.cs`

- Implements ElevenLabs Conversational AI over `ClientWebSocket`.
- Emits `Opened`, `Heard`, `Replied`, `Audio`, `Interrupted`, and `Closed` events (`Agent.cs:100-105`).
- Can execute client tool calls through its `Act` delegate.
- It is a second conversation/orchestration path, not merely audio playback. It should be disabled when SILVIA owns conversation. Reuse only generic audio/event ideas, not the remote agent session.

### `app/Mainframe.cs`

- A custom-drawn WinForms control surface with the scanline, dark-panel, cyan/red accent aesthetic.
- Directly calls `Companion` methods for model/API-key, local-engine setup, voice, mic, watch interval, motion, on-top, movement, update, and visibility settings.
- Current brain UI assumes Ollama/local models or cloud API keys (`ShowOllama`, `ShowLocal`, `ShowCloud`, `ShowSetup`, `ShowTextKey`). The redesign should replace that section, not layer SILVIA controls underneath it.

### `app/Talk.cs`

- Defines shared visual styling (`Look`), embedded Share Tech Mono loading, speech bubble, input box, pill controls, and cursor assets.
- `TalkState` (`Off`, `Thinking`, `Talking`, `Online`, `Dormant`) is the existing visual contract that a SILVIA transport can drive.

### `app/Voice.cs`, `app/Ears.cs`, `app/Dictation.cs`

- `Voice` handles ElevenLabs REST, protected key storage, WAV processing, phoneme-like mouth amplitudes, and text cleanup.
- `Ears` captures microphone audio and exposes levels/chunks.
- `Dictation` wraps Windows online speech recognition.
- These are separable from LLM inference, but the current conversational `Agent` is not. A staged migration can keep `Ears` and local playback while moving STT/TTS calls to SILVIA.

### `app/Computer.cs`, `app/Hands.cs`, `app/Engine.cs`

- `Computer` uses Windows UI Automation and screenshots to inspect/control foreground UI targets.
- `Hands` defines tool schemas and directly performs app, website, media, and window actions; it also starts multi-step `Job` flows.
- `Engine` downloads/verifies/starts Capri's bundled local model server and probes hardware/registry state.
- With SILVIA authoritative, `Engine` should not start, `Brain` should not contact Ollama/cloud providers, and `Hands`/`Computer` should not be reachable from model output. Rendering dependencies on their results must instead consume typed SILVIA response/events.

## Assets and licensing

- `assets/sprites/` contains twelve PNG sprite strips: idle, blink variants, grin, glitch, dangle, sleep, wake, perch variants, and mouth.
- `assets/fonts/ShareTechMono-Regular.ttf` is separately covered by the SIL Open Font License 1.1 in `assets/fonts/OFL-ShareTechMono.txt`. The reserved font name is `Share`.
- The repository as a whole is PolyForm Noncommercial 1.0.0. `LICENSE.md` requires preserving `Required Notice: Copyright 2026 Lachy (https://github.com/lachydotmcg)` and providing the license terms or URL to recipients.
- The license permits changes and distribution only for permitted noncommercial purposes. Commercial use requires separate permission.
- No separate sprite license or attribution file was found. Therefore the sprites should be treated as covered by the repository's noncommercial license, not as freely reusable standalone assets.
- The project says it is inspired by another creator's video and names a fictional character/franchise in its prompt. The repository license grants only rights the licensor can grant; it does not establish trademark, publicity, or third-party character/IP clearance. Distribution beyond personal/noncommercial use needs a separate rights review.

## Isolation feasibility

The frontend/embodiment can be isolated from the original LLM backend with moderate refactoring:

1. Introduce `IAssistantTransport` with async chat, cancel, health, optional vision, and event callbacks.
2. Replace `Companion`'s concrete `Brain` field/use with the interface.
3. Keep `Brain` behind a temporary `LegacyCapriTransport` only for upstream smoke comparison, excluded or disabled in the SILVIA build.
4. Map transport state into existing `TalkState`, `Answer`, bubble, mouth, and expression methods.
5. Replace proactive `Brain.See` and local `Hands` jobs with SILVIA requests/events.

This is smaller and safer than extracting a separate avatar library immediately. A library split can follow only after behavior is covered by tests.
