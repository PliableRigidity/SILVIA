# Troubleshooting and known issues

## Start here

```powershell
silvia doctor      # models, tools, skills, configuration, suggested next step
silvia status      # what is online, the worker's real context, roots, approval policy
silvia config show # effective settings
```

## Problems and fixes

| Symptom | Cause | Fix |
|---|---|---|
| "No model is online" / `silvia run` exits 3 | inference servers not running or still loading | `silvia models serve --wait`, then `silvia status`. Loading Ornith takes a while after the window opens |
| Worker online but replies get cut off, or the context overflows quickly | `llama.exe` router mode started without `-c`, so 4 slots × 4,096 tokens | restart with `scripts\start_worker.bat` (passes `-c 16384`). `silvia status` shows the real `ctx` |
| Worker won't start: "couldn't bind HTTP server socket … service.sock" | a crashed service left `%APPDATA%\llama.cpp\service.sock` | `start_worker.bat` deletes it; otherwise `Remove-Item $env:APPDATA\llama.cpp\service.sock` |
| Worker went offline after starting the router | the `llama.exe` Windows app runs one service at a time | don't use `--with-router`; rule-based routing is the default |
| `silvia` not found in a new terminal | launcher not installed, or the PATH change not yet picked up | run `scripts\install_silvia_command.ps1` and open a **new** terminal |
| PowerShell refuses `Activate.ps1` | execution policy | call `.venv\Scripts\silvia.exe` directly |
| `silvia` stopped working after recreating `.venv` | the copied launcher points at the old venv | re-run `install_silvia_command.ps1` |
| `ModuleNotFoundError: prompt_toolkit` / `rich` | venv created before these dependencies were added | `.venv\Scripts\python -m pip install -e ".[dev]"`. Chat falls back to plain mode and says why |
| Chat shows plain `You:` prompts instead of the interface | input or output is not a terminal (pipe, redirect), `TERM=dumb`, `SILVIA_PLAIN` set, or `--plain` / `--stream` | expected; run it in a real terminal |
| Boxes or `?` instead of symbols in the TUI | console font lacks the glyphs | `SILVIA_GLYPHS=ascii`. On Windows Terminal Unicode is used automatically; elsewhere on Windows ASCII is the default |
| Text typed during startup ends up as a new line instead of being sent | before the TUI takes the terminal, the terminal turns Enter into a newline character | wait for the input box, or press Enter again |
| Esc then a letter does something odd in the TUI | Esc starts Alt+key sequences; there is a 0.4 s window | pause briefly after Esc |
| `silvia run` declines every command under Git Bash | mintty gives Python a pipe, not a console, so nothing can be asked | use `--yes`, or PowerShell / Windows Terminal |
| "Permission denied: read … SILVIA may only read under …" | the path is outside `FS_READ_ROOTS` | start `silvia` in that project folder, or set `FS_READ_ROOTS` / `FS_WRITE_ROOTS` |
| "matched dangerous command pattern" | recursive deletes, format and shutdown are always blocked | run it yourself if you really mean it |
| A tool result ends in "… saved to .silvia\tool-output\…" | the output exceeded `SILVIA_TOOL_RESULT_CHARS` | the full text is in that file; the model can page through it with `read_file` |
| `web_search` is missing | `SEARXNG_URL` not set | set it to a SearXNG instance |
| WSL: models offline | servers run on Windows | with mirrored networking `127.0.0.1` works; otherwise set `LLAMACPP_WORKER_URL` / `POLYSTRATA_BASE_URL` to the Windows host |
| Can't select text with the mouse in the TUI | the mouse wheel is captured to scroll the transcript | Shift+drag selects in most terminals (Windows Terminal, iTerm2, GNOME Terminal); or set `SILVIA_TUI_MOUSE=0` |
| The conversation is gone from the terminal after exit | the TUI runs on the alternate screen and restores the shell's screen on exit | expected; use `silvia chat --plain` to keep output in the terminal's scrollback |
| Something went wrong in the TUI and nothing was printed | the TUI logs to a file, not the screen | `.silvia\tui.log` |
| `skills import` says a skill "is already installed" | a skill with that name is in the skills folder | `silvia skills import <source> --force` replaces it |

## Known issues

At the 2027-01-01 checkpoint, updated after the Phase 1 fixes. ⚠ = affects
correctness or safety.

**Functionality**
1. ⚠ The meta-harness's `promote` changes settings only in the exiting
   process, and `rollback` restores nothing. See
   [META_HARNESS.md](META_HARNESS.md).
2. The router-model routing path is covered by unit tests with a scripted
   model, but the real LFM2.5-350M has not been benchmarked with SILVIA.
3. Subagents run sequentially, never in parallel. `max_tokens_budget`,
   `output_format` and `working_directory` in `SubagentConfig` are unused.
4. `silvia run` doesn't route, so local answers (time, date, greetings) still
   go to a model.
5. `Harness.verify()` is never called.
6. The model registry's display names and the orchestrator's 131,072 context
   are fixed strings. Changing `MODEL_*` doesn't update them.

**Platform**

7. The model launch scripts are Windows-only and hold this machine's paths.
8. The system prompt's hardware hints (PowerShell, `wmic`) are Windows-specific,
   even on Linux.
9. The full-screen TUI was tested live in Windows Terminal 1.25 and in
   PowerShell under ConPTY, with real models. The tests covered startup,
   streaming, Ctrl+C cancellation, scrolling back, and restoring the shell
   screen on exit. A live window resize and the mouse wheel are covered only
   by automated tests (a VT100 output with a simulated resize). It was not
   tested over SSH, on Linux or on macOS: no Linux environment with SILVIA's
   dependencies exists on this machine yet.

**Security** (details in [SECURITY.md](SECURITY.md#known-limitations))

10. ⚠ The benchmark and meta-harness run commands without approval.
11. ⚠ Approved commands are not confined to the folder roots, and the
    dangerous-command check is a blocklist.
12. Root checks compare path strings, so letter-case differences on Windows can
    cause false denials.
13. `web_fetch` blocks only some private address ranges.
14. The permission audit list is in memory only.

**Quality**

15. The 8B worker varies between runs at temperature 0. This checkpoint's
    single worker run scored 32/36 (BM-016, BM-041, BM-051, BM-091 failed).
    Re-running those four on the committed and the new code gave identical
    results, so this is variance, not a regression. See
    [BENCHMARKING.md](BENCHMARKING.md#results-on-record).
16. Test isolation: module-level singletons (`silvia.cli.session`'s model
    manager, the permission engine) can carry one test's stubs or roots into
    the next (see [DEVELOPMENT.md](DEVELOPMENT.md#tests)).

**Resolved after the checkpoint (Phase 1 fixes)**
- `silvia skills import <folder>` now installs the skill into the skills
  folder, so it persists. It also refuses names that aren't plain folder names
  and replaces an installed skill only with `--force`.
- The no-op profiles `worker_first` and `orchestrator_with_worker` were
  removed. Unknown profiles are refused with exit code 2, and the meta-harness
  proposes only real profiles.
- The router-model path applies the execution profile, and its DIRECT answer
  is used only when the rules agree.
- Subagents receive the session facts (computer, working directory, shell,
  roots, date).
- The unused settings, the inactive `check_tool` approval branch and the
  client-less `ollama` backend value were removed. `config paths` shows the
  real TUI log instead of the unused `logs/silvia/`.
