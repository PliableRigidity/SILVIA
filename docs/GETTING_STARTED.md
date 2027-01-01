# Getting started with the SILVIA agent

This page covers installing SILVIA, making `silvia` available in every terminal,
providing the models, and starting the inference servers. Every command,
option and key is listed in [CLI_REFERENCE.md](CLI_REFERENCE.md).

## 1. Requirements

| Need | Version / note |
|---|---|
| Python | 3.11 or newer (`requires-python = ">=3.11"`). Developed on 3.13 (Windows); WSL has 3.12 |
| Python packages | installed by pip from `pyproject.toml`: `httpx`, `python-dotenv`, `psutil`, `jsonschema`, `PyYAML`, `beautifulsoup4`, `prompt_toolkit`, `rich`; dev extras: `pytest`, `pytest-asyncio` |
| Worker model server | `llama.exe` (the Windows llama.cpp app) or any llama.cpp `llama-server`, serving LFM2.5-8B-A1B |
| Orchestrator model server | PolyStrata (a separate project, not in this repository) serving Ornith 1.5 35B-A3B |
| GPU | The defaults assume an NVIDIA GPU (worker `-ngl 35`). Developed and tested on an RTX 4090 Laptop GPU (16 GB VRAM). The orchestrator's memory needs depend on the PolyStrata configuration and are not measured here |
| git | Needed only for `silvia skills import <git-url>` |
| Optional | SearXNG (enables `web_search`); the LFM2.5-350M router model |

SILVIA still starts with no model online. `silvia status`, `doctor`, `tools`,
`skills`, `agents list` and `config` all work, and chat explains that no model
is available. Greetings, the time and the date are answered locally even then.

## 2. Development install (editable)

Do this once per checkout. Everything goes into the project's own virtual
environment. Nothing is installed globally, and no administrator rights are
needed.

Windows (PowerShell):

```powershell
cd C:\path\to\CMD-CTR
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Linux / WSL. Use a separate venv: a Windows `.venv` can't run on Linux.

```bash
cd /path/to/CMD-CTR
python3 -m venv .venv-linux
.venv-linux/bin/python -m pip install -e ".[dev]"
```

`-e` (editable) points the install at this source tree, so edits under
`silvia/` apply the next time you run `silvia`. Reinstall only after
`pyproject.toml` changes, for example a new dependency.

Run it from the venv in any of these ways:
- `.venv\Scripts\silvia.exe` (Windows) or `.venv-linux/bin/silvia` (Linux);
- after activating the venv: `silvia`;
- `python -m silvia ...`, which takes the same arguments.

If PowerShell refuses `Activate.ps1` because of its execution policy, call
`.venv\Scripts\silvia.exe` directly. That needs no policy change.

## 3. `silvia` in every terminal

Windows. The script works for PowerShell, cmd, Windows Terminal and Git Bash:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1
```

The script:
- copies `.venv\Scripts\silvia.exe` (pip's small launcher, which starts the
  venv's own Python) to `%USERPROFILE%\.local\bin`;
- adds that folder to your **user** PATH only if it is missing. It never
  touches the system PATH and needs no administrator rights;
- creates `.venv` and runs `pip install -e .` first if needed.

Dependencies stay in `.venv`, and edits still apply immediately. Re-run the
script after recreating `.venv`. To remove it:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1 -Uninstall
```

The uninstaller removes the launcher only if it points at this repository's
venv, and removes the PATH entry only if the script added it.

Linux / WSL / macOS: `bash scripts/install_silvia_command.sh`.
- It symlinks `.venv-linux/bin/silvia` into `~/.local/bin`.
- It prints the `export PATH=...` line if that folder isn't on PATH.
- Remove it with `--uninstall`.

Check it: open a new terminal anywhere and run `silvia --version`, then
`silvia status`.

> SILVIA works on the folder you start it in. Its file tools may read and write
> under the SILVIA home (this repository) **and** the current folder. So `cd`
> into a project before running `silvia`. `silvia status` shows the roots.

## 4. Models

| Role | Model | How it is obtained |
|---|---|---|
| worker | `LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M` | `llama.exe` downloads it from Hugging Face on first start (`-hf`) into `~/.cache/llama` |
| router (optional) | `LiquidAI/LFM2.5-350M-GGUF:Q8_0` | same, on first `start_router.bat` |
| orchestrator | `Ornith-1.5-35B-A3B-APEX-MTP-I-Compact.gguf` | served by PolyStrata from `POLYSTRATA_DATA/models/ornith-APEX-I-COMPACT/`. Downloading and configuring PolyStrata is outside this repository |

The model names SILVIA sends (`MODEL_WORKER`, `MODEL_ROUTER`) must match what
the server serves. `llama.exe` in router mode needs the exact cached name. See
[MODELS_AND_INFERENCE.md](MODELS_AND_INFERENCE.md).

## 5. Start the inference servers

Windows, with `llama.exe` and PolyStrata installed at the configured paths:

```powershell
silvia models serve --wait          # Ornith on :8080 and the worker on :8081, each in its own window
silvia status                       # which models are online, and their real context size
```

| Command | Starts |
|---|---|
| `silvia models serve` (or `silvia serve`) | `scripts/start_polystrata.bat` and `scripts/start_worker.bat` in new console windows |
| `--skip-ornith` / `--skip-worker` | leaves one out |
| `--with-router` | also `start_router.bat`. **It stops the worker:** the `llama.exe` Windows app runs one service at a time |
| `--wait [--timeout N]` | polls until the servers answer (default timeout 120 s) |

You can also run the scripts directly: `scripts\start_all_models.bat`,
`start_worker.bat`, `start_polystrata.bat`, `start_router.bat`. The worker
script runs:

```bat
llama.exe service restart -hf LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M --port 8081 -ngl 35 -c 16384 --host 127.0.0.1
```

If that fails, it falls back to `llama.exe serve` with the same options.

> The batch scripts contain this machine's paths: `llama.exe` under
> `%LOCALAPPDATA%\Microsoft\WindowsApps` and PolyStrata under
> `C:\Users\IshaanV\PolyStrata-main`. Edit the `set` lines on another machine.

**Linux / WSL.** The `.bat` launchers don't apply, and `silvia models serve`
says so. Either:
- start the servers yourself (for example `llama-server -hf
  LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M --port 8081 -ngl 35 -c 16384`), or
- point SILVIA at the Windows host's servers with `LLAMACPP_WORKER_URL` and
  `POLYSTRATA_BASE_URL`.

Under WSL with mirrored networking, `127.0.0.1` already reaches the Windows
servers. That was verified on this machine.

## 6. Configuration

SILVIA reads environment variables, then `<SILVIA_HOME>/.env`. In a checkout
that is the repository root's `.env`, which the backend also uses. The
template is [.env.example](../.env.example), with a SILVIA section. To see the
effective values and where each comes from:

```powershell
silvia config show      # each setting, its value and its environment variable
silvia config paths     # where code, config, data, the TUI log and models live
```

The settings you are most likely to change:

| Variable | Default | Meaning |
|---|---|---|
| `POLYSTRATA_BASE_URL` | `http://127.0.0.1:8080/v1` | orchestrator endpoint |
| `LLAMACPP_WORKER_URL` | `http://127.0.0.1:8081/v1` | worker endpoint |
| `LLAMACPP_ROUTER_URL` | `http://127.0.0.1:8082/v1` | router endpoint |
| `MODEL_WORKER` / `MODEL_ORCHESTRATOR` / `MODEL_ROUTER` | see `config.py` | model name sent in requests |
| `CTX_WORKER` | `16384` | worker context assumed when the server does not report one |
| `SILVIA_PROFILE` | `full_routing` | execution profile (see [ORCHESTRATION.md](ORCHESTRATION.md#execution-profiles)) |
| `FS_READ_ROOTS` / `FS_WRITE_ROOTS` | home + current folder | folders the file tools may use (`;` on Windows, `:` on Linux) |
| `SILVIA_CONFIRM_TOOLS` | `execute_command` | tools that ask before running (comma-separated; empty = none) |
| `SILVIA_TEMPERATURE` | `0.6` | sampling temperature; benchmarks use `0` |
| `MAX_ITERATIONS` / `MAX_TOOL_CALLS` | `15` / `50` | agent loop limits per task |
| `SEARXNG_URL` | empty | enables `web_search` when set |
| `SILVIA_HOME` / `SILVIA_RUNTIME_DIR` / `SILVIA_SKILLS_DIR` | repo / `.silvia` / `.agents/skills` | data locations |
| `SILVIA_PLAIN` | unset | `1` = always use plain chat instead of the TUI |
| `SILVIA_GLYPHS` | auto | `unicode` or `ascii` symbols in the TUI |

Every variable is listed in [CLI_REFERENCE.md](CLI_REFERENCE.md#environment-variables).

## 7. First run

```powershell
silvia doctor                       # health check: models, tools, skills, configuration
silvia                              # interactive interface (TUI)
silvia run "what GPU do I have?"    # one task, prints the answer, exits
```

In the TUI:
- type `/help` for commands and keys;
- `Ctrl+C` stops a running request (the session continues);
- `PgUp` / `PgDn` (or the mouse wheel) scroll back through the conversation;
- `Ctrl+D` exits, and the shell's screen comes back as it was.

Conversations are saved as they happen (`.silvia\sessions.db`):

```powershell
silvia --continue                   # pick up the most recent conversation here
silvia --resume                     # choose one from a searchable list
silvia sessions list                # saved sessions; also show, search, rename, export, delete
```

In the TUI, `/new` starts a new conversation and `/resume` opens the picker.

## 8. Platform notes

| Platform | Status | Notes |
|---|---|---|
| Windows Terminal | Working (full-screen TUI tested live, 1.25) | Unicode symbols; Shift+drag selects text while the mouse wheel scrolls SILVIA |
| Windows PowerShell 5.1 under ConPTY | Working (full-screen TUI tested live) | TUI uses ASCII symbols outside Windows Terminal (`SILVIA_GLYPHS=unicode` to override) |
| Classic console window (conhost) | Expected to work, not re-tested with the full-screen TUI | prompt_toolkit switches to its own screen buffer there |
| Git Bash (mintty) | Working for chat | `silvia run` without `--yes` declines commands there, because stdin is a pipe, not a console |
| WSL (Ubuntu 24.04) | Unverified for the full-screen TUI | Needs its own venv (`.venv-linux`); not yet created on this machine |
| Linux | Unverified beyond WSL | Server launchers are Windows-only |
| SSH | Unverified for the full-screen TUI | Plain chat is line-based and works in any SSH session; a dropped connection ends the TUI cleanly |

See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) when something doesn't start.
