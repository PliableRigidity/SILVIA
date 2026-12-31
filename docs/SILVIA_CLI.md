# SILVIA CLI

SILVIA, the local-first engineering agent in `silvia/`, installs as a `silvia`
command. This page covers the development install, the commands, and what is
already in place for a later standalone install.

The CLI covers the `silvia/` package only. The CMD-CTR FastAPI backend
(`backend/`), the frontends and the voice services are separate applications.

## Development install (editable)

Do this once per checkout. Everything goes into the project's own virtual
environment. It does not touch PATH, the registry or global site-packages, and
it does not need administrator rights.

Windows (PowerShell):

```powershell
cd C:\Users\IshaanV\Documents\GitHub\CMD-CTR
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Linux / WSL:

```bash
cd ~/path/to/CMD-CTR
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

`-e` (editable) points the install at this source tree. Edits to any file under
`silvia/` take effect the next time you run `silvia`, with no reinstall or
rebuild. Reinstall only when `pyproject.toml` changes, for example after adding
a dependency or a new console command.

### Running it

Either activate the venv for the shell session:

```powershell
.venv\Scripts\Activate.ps1      # PowerShell
silvia
```

```bash
source .venv/bin/activate       # bash / WSL / SSH
silvia
```

Or call the launcher directly without activating:
`.venv\Scripts\silvia.exe` (Windows) or `.venv/bin/silvia` (Linux).

`python -m silvia ...` still works and takes the same arguments.

If PowerShell refuses `Activate.ps1` because of its execution policy, use
`.venv\Scripts\silvia.exe` directly instead. That needs no policy change.

### Over SSH / Termius

`silvia` is plain line-based terminal I/O, so it works in any SSH session.
- Colours are switched off when output is piped, or when `NO_COLOR=1` or
  `TERM=dumb` is set.
- Approval prompts read from the terminal.
- `silvia run` with no terminal attached declines commands instead of hanging
  (see `--yes` below).

## Commands

| Command | What it does |
|---|---|
| `silvia` | Interactive chat (same as `silvia chat`) |
| `silvia chat [--stream]` | Interactive chat. The default is the agentic mode with tools. `--stream` streams plain text without tools. |
| `silvia run "task" [--yes] [--json] [--max-iterations N]` | Run one task, print the answer, exit. Exit code 0 on success, 1 on failure, 3 when no model is online. |
| `silvia status` | Which models are online, plus workspace, file roots, approval policy and home folder |
| `silvia doctor` | Full health check: models, tools, skills, configuration |
| `silvia models list` / `status` | Configured models / which are online |
| `silvia models serve [--wait] [--skip-ornith] [--skip-worker] [--with-router]` | Start the inference servers (Windows launch scripts). `silvia serve` is an alias. |
| `silvia agents list` | Subagent profiles, their tier, tool budget and exact tools |
| `silvia agents run <profile> "task"` | Run one subagent and print its `<subagent-result>` report |
| `silvia tools list [--category C]` | Available tools |
| `silvia skills list` / `import <path-or-git-url>` | Installed skills |
| `silvia benchmark run [--label L] [--repeat N] [--tasks ...] [--categories ...]` | Run the benchmark suite |
| `silvia benchmark compare BEFORE AFTER` | Compare two runs by id or label |
| `silvia meta-harness run|status|promote <id>|rollback <id>` | Meta-harness experiments |
| `silvia config show` | Effective settings, with the environment variable that sets each one |
| `silvia config paths` | Where code, config, runtime data, logs and models live |
| `silvia server` | **Not implemented.** It explains that SILVIA has no background service yet and exits with code 2. |

Global options go **before** the command:
- `--model worker|orchestrator` forces a model tier.
- `--profile` overrides the execution profile.

For example: `silvia --model orchestrator run "what GPU do I have?"`.

### Approvals

`execute_command` (or whatever `SILVIA_CONFIRM_TOOLS` lists) asks before it
runs.
- In chat: `y` allows the call, `n` declines it, and `a` allows that tool for
  the rest of the session.
- In `silvia run`:
  - `--yes` approves every call (and logs each to stderr).
  - Without `--yes`, an attached terminal is asked.
  - With no terminal (piped, scheduled, or stdin redirected from `NUL` or
    `/dev/null`), the call is declined, so nothing runs unattended unless you
    said so. On Windows a real console is required: `isatty()` alone would
    count NUL as a terminal.
  - The question goes to stderr, so stdout carries only the answer, or only
    JSON with `--json`.
  - `system_info` (hardware and OS facts) is read-only and never asks.
  - Under Git Bash/mintty, Python's stdin is a pipe rather than a console, so
    `silvia run` declines there; use `--yes` or PowerShell. Chat is unaffected.

Output: when the console or a pipe can't show a character (a cp1252 pipe on
Windows), SILVIA prints a look-alike, such as a plain space for a narrow
no-break space or `'` for a curly apostrophe, instead of `?`.

### Which folders the file tools can use

By default, SILVIA's file tools can read and write under:
- the SILVIA home folder (this repository in development), and
- the folder you started `silvia` in.

So `cd` into a project and run `silvia` there. Set `FS_READ_ROOTS` /
`FS_WRITE_ROOTS` (separated by `;` on Windows, `:` on Linux) to pin them
instead. `silvia status` shows the active roots.

## Inference servers vs SILVIA

The model servers are separate processes with their own lifecycle:
- Ornith on PolyStrata, port 8080
- the LFM2.5 worker on llama.exe, port 8081
- the optional router, port 8082

`silvia models serve` only launches them. SILVIA connects to them over HTTP and
never manages them otherwise. On Linux/WSL the Windows launch scripts do not
apply: start the servers yourself, or point `LLAMACPP_WORKER_URL` and
`POLYSTRATA_BASE_URL` at the Windows host.

## Code, configuration and data

`silvia config paths` prints these locations.

| What | Where (development) | Override |
|---|---|---|
| Code | `silvia/` (the package) | — |
| Home: config, skills, data | the repository root | `SILVIA_HOME` |
| Configuration | `<home>/.env` | environment variables |
| Skills | `<home>/.agents/skills` | `SILVIA_SKILLS_DIR` |
| Runtime data: full tool outputs, background-process logs | `<home>/.silvia/` | `SILVIA_RUNTIME_DIR` |
| Logs | `<home>/logs/silvia/` | — |
| Benchmark results / meta-harness | `<home>/benchmark_results/`, `<home>/.meta_harness/` | — |
| Model files | `~/.cache/llama` (managed by llama.exe) and PolyStrata's own data folder | `LLAMA_CACHE`, `POLYSTRATA_DATA` |

The code never writes inside `silvia/`. Runtime output folders are in
`.gitignore`.

## Future standalone installation (not done yet)

The layout above is meant to make the later phase small. Planned work:
- **Install:** `pipx install` or a packaged installer instead of an editable
  venv. The `silvia` entry point already exists (`pyproject.toml`,
  `[project.scripts]`).
- **Per-user data folder:** set `SILVIA_HOME` to `%LOCALAPPDATA%\SILVIA` on
  Windows or `~/.local/share/silvia` on Linux, and move `.env`, skills and
  runtime data there. Code paths already read `SILVIA_HOME`, so this needs no
  code change. A first-run step would create the folder and a template `.env`.
- **Versioned updates:** the version comes from `silvia/__init__.py`
  (`__version__`, PEP 440). Release tags and a changelog would follow.
- **Optional background service:** `silvia server start|stop|status` would
  manage a SILVIA daemon, kept separate from the inference servers. It is not
  implemented today, and `silvia server` says so.
- **Server scripts:** the Windows launch scripts in `scripts/` assume a
  checkout. An installed version would need them packaged, or a configured
  path to the user's model setup.

Not done at this stage, deliberately:
- no PATH edits
- no services or startup tasks
- no registry changes
- no global installs
- no copying into system folders
