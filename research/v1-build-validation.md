# V1 — Capri Windows build validation

Date: 2026-10-26  
Upstream source revision: `1165ff963e230d55704699894db8becd641f5e63`  
Status: **V1 complete: build and full upstream smoke suite pass after a narrow DPI-layout correction**

## Outcome

Capri Windows now compiles reproducibly with development tools already present on this computer; no installation was required. The final executable completes the entire isolated upstream smoke suite with exit code 0 and writes 95 `PASS`/`LIMIT` result lines.

The original failure was a real DPI-sensitive layout defect, although the assertion text incorrectly blamed the update note. At this machine's effective 1.5 layout scale, the auto-sized `Every` label occupied `X=28..87` while the fixed slider began at `X=78`. The generic `Mainframe.Overlap()` check therefore correctly detected a nine-pixel intersection and returned `Every / ` because the slider's `Text` is empty. The update note itself did not overlap anything.

After correcting that row, the same root cause exposed two later collisions which the suite had previously been unable to reach: the auto-sized brain title against its status line, and the mute-shortcut label against `Speak replies`. These were fixed using measured neighbouring bounds and scaled gutters. The overlap test remains enabled and was not weakened.

## Toolchain observed

- Windows 10/11 x64 host.
- Visual Studio Build Tools 2019 at `C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools`.
- MSBuild `16.11.6.22506` is present.
- Roslyn compiler `3.11.0-4.22108.8`, invoked with C# language version 7.3.
- Visual Studio Installer reports the Build Tools instance as incomplete/non-launchable, but its Roslyn compiler is present and compiles the application successfully.
- Windows 10 SDK metadata `10.0.19041.0` is present.
- No `dotnet` CLI is installed.
- No .NET Framework 4.x developer/reference-assembly pack exists under the usual `Reference Assemblies\Microsoft\Framework\.NETFramework` path. The reproducible script therefore validates and references the installed .NET Framework runtime/GAC assemblies explicitly.

## Framework and application type

- C# Windows Forms executable (`/target:winexe`), AnyCPU PE32.
- `[STAThread]` entry point: `CapriDesktop.Program`.
- .NET Framework 4.x CLR/runtime assembly surface.
- Per-monitor V2 DPI manifest, `asInvoker`, `uiAccess=false`, Windows 10 supported-OS declaration.
- No third-party NuGet packages.
- The separate `cross/Capri.Cross.csproj` is a .NET 10 Avalonia-style cross-platform preview and is not used for the Windows build.

## Managed assembly references

The verified build uses:

- `System`, `System.Core`, `System.Drawing`, `System.Windows.Forms`
- `System.Runtime.Serialization`
- `System.IO.Compression`, `System.IO.Compression.FileSystem`
- `System.Speech`
- `UIAutomationClient`, `UIAutomationTypes`, `WindowsBase`
- `System.Runtime`, `System.Runtime.WindowsRuntime`, `System.Runtime.InteropServices.WindowsRuntime`
- Windows SDK `UnionMetadata/<version>/Windows.winmd` for `Windows.Foundation` and `Windows.Media.SpeechRecognition`

## Native Windows APIs

Observed P/Invoke libraries and purposes:

- `user32.dll`: layered-window composition, window discovery/placement, DPI, hotkeys, cursor/input, foreground/window operations.
- `gdi32.dll`: compatible device contexts, bitmap/object selection, embedded fonts, icon and layered rendering support.
- `dwmapi.dll`: extended frame/window attributes used for ledges and window discovery.
- `winmm.dll`: microphone capture and wave audio playback.
- `kernel32.dll`: memory status, job objects, process containment.
- `wintrust.dll`: Authenticode verification for Capri updates.

All calls run with ordinary user privileges according to the manifest.

## Embedded resources

The build embeds these logical resources exactly as expected by source:

- `Capri.Chip.ico`
- `Capri.Font.Mono.ttf`
- `Capri.Sprite.<filename>.png` for all files in `assets/sprites/`

This covers idle, blink, blink-glitch, grin, glitch, dangle, sleep, wake, perch, perch-blink, perch-blink-glitch, perch-glitch, and mouth strips. The executable also uses `assets/chip.ico` as its Win32 icon and `app/app.manifest` as its Win32 manifest.

## Build and validation configuration

- `capri-silvia/build-windows.ps1`
- `capri-silvia/.gitignore` (`artifacts/` only)
- `capri-silvia/validation/V1ValidationProgram.cs`

`build-windows.ps1` discovers an installed Roslyn compiler through `vswhere`, selects the newest available Windows 10 SDK metadata, verifies every required reference, embeds resources with stable logical names, excludes the installer entry point `Setup.cs`, and builds either:

- the original application (`CapriDesktop.Program`), or
- a separate validation executable (`CapriDesktop.V1ValidationProgram`).

The validation entry point does not alter Capri application classes. It applies the same DPI-awareness call as the production entry point, constructs the existing `Companion` with `smoke: true` and a caller-supplied data directory, and records MAINFRAME DPI/control bounds. This prevents writes to the installed Capri data directory and provides regression evidence for the corrected row.

## Commands

From the isolated clone:

```powershell
& .\build-windows.ps1
& .\build-windows.ps1 -ValidationHarness
& .\artifacts\windows\Capri.Validation.exe .\artifacts\v1-manual
```

Because a Windows GUI executable can return control to PowerShell before it finishes, the authoritative smoke command waits for the process and reads its exit code:

```powershell
$smoke = (Resolve-Path .\artifacts).Path + '\v1-smoke-final'
New-Item -ItemType Directory -Force -Path $smoke | Out-Null
$process = Start-Process .\artifacts\windows\Capri.exe -ArgumentList @('--smoke-test', ('"' + $smoke + '"')) -PassThru
$process.WaitForExit()
$process.ExitCode
Get-Content "$smoke\smoke-test.txt"
```

Successful original-build SHA-256 for this source/toolchain run:

```text
8CB13ED93EF1A50445F38CFC07B4C87B1F420538BD9F268954C9B70493BBFD77
```

Compiler output contains only expected `CS0649` warnings for data-contract fields populated by JSON deserialization. There were no errors.

## Validation results

| Check | Result | Evidence |
| --- | --- | --- |
| Reproducible compilation | Pass | Default build script produced `Capri.exe`; final SHA-256 is recorded above. |
| Isolated launch/data | Pass | Final smoke used `artifacts/v1-smoke-remediation-3`; the harness used separate ignored artifact directories. Installed `%LOCALAPPDATA%\Capri` was not targeted. |
| Embedded resources load | Pass | Application reached runtime UI/smoke assertions without missing sprite/font/icon errors. |
| Avatar render and alpha composition | Pass | Smoke reports native visibility and per-pixel layered alpha; `sit.png` and the 12-clip render sheet were generated. |
| Idle/blink/glitch/sleep/movement animations | Pass | Smoke reports all 12 clips draw and validates delayed glitch, idle return, sleep, wake, and motion pause. |
| Drag/drop/gravity/perching | Pass (handler-driven) | Smoke validates drag position/dangle/settle, gravity, ledges, perching from Small through Huge, cursor riding, sit/hang, and screen-edge placement. Physical mouse input remains a documented manual limitation. |
| Speech bubble/UI interactions | Pass | Smoke validates typing, mouth animation, bubble caching/layout/glitch animation, pill and reply-box interactions. |
| MAINFRAME open/configuration | Pass | Cloud, setup, progress, watch and voice snapshots rendered in the original theme. All overlap assertions pass at the current effective 1.5 scale. |
| Clean startup/shutdown | Pass | Suite launched with isolated state, recorded `PASS quit menu requested application exit`, returned exit code 0, and left no test process. |
| Original installed Capri unaffected | Pass | It remained separately running from `%LOCALAPPDATA%\Capri\Capri.exe`; all test state and processes used the clone's ignored artifacts paths. |

## Deviations from upstream

- `app/Mainframe.cs` now positions the glance slider after the measured `Every` label, positions the brain note after the measured title, and moves `Speak replies` after the visible mute shortcut. All gutters use the existing `Scaled()` helper.
- `app/Capri.cs` changes only the inaccurate assertion message from “The update note overlaps…” to “Mainframe controls overlap…”. The assertion logic is unchanged.
- A build script was added because upstream provides no full-Windows project or build command.
- A test-only entry point was added to keep an isolated smoke-mode `Companion` open for UI inspection, mirror production DPI awareness, and record layout bounds.
- No installer was built, no update path was exercised, and no signing was added.
- No SILVIA, MAINFRAME redesign, personality, or AI transport work was started.

## Licensing

The clone still contains `LICENSE.md` with PolyForm Noncommercial 1.0.0 and the required notice:

```text
Required Notice: Copyright 2026 Lachy (https://github.com/lachydotmcg)
```

The build script repeats the required notice. `assets/fonts/OFL-ShareTechMono.txt` remains alongside the Share Tech Mono font. Nothing was packaged or distributed.

## Remaining limitations

- The automated suite explicitly records that physical mouse/tray input is handler-driven. Its drag, drop, gravity and perching state transitions pass, but a human physical-input pass remains appropriate before release packaging.
- Free-voice behavior passes with a stand-in for Windows online dictation; live microphone input was not exercised. Windows online dictation loaded and its grammar compiled, and offline recognition heard the suite's spoken test line.
- Only the machine's current effective 1.5 layout scale was exercised in a real desktop session. The correction uses measured control bounds plus scale-aware gutters, so it is not tied to 150%, but separate 100%, 125%, 175% and 200% desktop sessions were not run.
- No installer, signing or distribution validation was performed.

Final V1 status: **pass**. V2/SILVIA integration has not started and still requires a separate reviewed decision.
