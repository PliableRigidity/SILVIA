# Running SILVIA: every command

One page with the commands you need to install, start and use SILVIA. The
full reference, with every option, exit code and environment variable, is
[docs/CLI_REFERENCE.md](docs/CLI_REFERENCE.md).

Commands are for PowerShell on Windows, run from the repository root unless
they start with `silvia` (after step 1c, `silvia` works in any folder).

---

## 1. First-time setup (once)

**a. Create the virtual environment and install SILVIA into it**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

**b. Check that it runs**

```powershell
.venv\Scripts\silvia --version
```

**c. Make `silvia` work in every terminal** (user PATH only, no admin rights)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1
```

Open a **new** terminal afterwards. To undo it:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1 -Uninstall
```

On Linux, WSL or macOS, use `bash scripts/install_silvia_command.sh`, and
`--uninstall` to undo it.

The models and servers (`llama.exe`, PolyStrata) are set up as described in
[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

---

## 2. Every day: start, check, chat

```powershell
silvia models serve --wait      # start the model servers and wait until they answer
silvia status                   # which models are online, with their real context size
silvia                          # open the interactive interface
```

`silvia serve` is the same as `silvia models serve`. It opens one console
window per server. **Leave those windows open** while you use SILVIA.

| Model | Port | Started by |
|---|---|---|
| orchestrator: Ornith 1.5 35B-A3B | 8080 | `scripts\start_polystrata.bat` |
| worker: LFM2.5-8B-A1B | 8081 | `scripts\start_worker.bat` |
| router: LFM2.5-350M | 8081, same service as the worker | loaded by `--wait`, or on the first request |

### Options for `silvia models serve`

| Option | Effect |
|---|---|
| `--wait` | wait until the servers answer, then load the router model |
| `--timeout N` | give up waiting after N seconds (default 120) |
| `--skip-ornith` | don't start the orchestrator |
| `--skip-worker` | don't start the worker |
| `--skip-router` | don't load the router model; requests use rule-based routing |

### Running the scripts directly

```powershell
scripts\start_all_models.bat      # orchestrator + worker, each in its own window
scripts\start_polystrata.bat      # orchestrator only (port 8080)
scripts\start_worker.bat          # worker service (port 8081)
scripts\start_router.bat          # load the router model into the running worker service
```

Each model's settings (GPU layers, context size) are in
`scripts\llama_models.ini`.

### Stopping the servers

Close the server windows. If the worker's `llama.exe` service keeps running
in the background, stop it with:

```powershell
llama.exe service stop
```

If that hangs, see [section 10](#10-when-something-goes-wrong).

---

## 3. Chat

```powershell
silvia                          # interactive interface (same as `silvia chat`)
silvia chat --plain             # line-based chat, no full-screen interface
silvia chat --stream            # stream plain text, without tools
silvia -c                       # continue the most recent session (in this folder if it has one)
silvia -r                       # choose a saved session from a list
silvia -r 3f9a                  # resume a session by id or id prefix
```

Global options go **before** the command:

```powershell
silvia --model worker           # force the worker for every request
silvia --model orchestrator     # force the orchestrator
silvia --profile worker_only    # execution profile: full_routing (default), worker_only, orchestrator_only
silvia --model orchestrator run "plan the refactor of the harness"
```

SILVIA asks before running a shell command. In the interface, answer with
*Yes*, *Always for this tool* or *No*. In plain chat, type `y`, `a` or `n`.

---

## 4. Inside the interface

### Slash commands

Type `/` and press Tab to complete them.

| Command | What it does |
|---|---|
| `/help` | commands and keys |
| `/model [auto\|worker\|orchestrator]` | pick the model for the next requests |
| `/route [auto\|rules]` | router model when online, or rules only |
| `/status` | re-check the model servers |
| `/agents` | subagent profiles and this session's runs |
| `/tools` | tools the model can use |
| `/skills` | installed skills |
| `/config` | effective settings and paths |
| `/permissions` | folders, approvals; revoke "always" approvals |
| `/new` | start a new conversation (the current one stays saved) |
| `/resume` | pick a saved session and continue it |
| `/sessions [text]` | list saved sessions, or search them |
| `/rename <title>` | rename this session |
| `/export [md\|json] [path]` | save this session as Markdown or JSON |
| `/clear` | forget the conversation so far |
| `/compact` | shrink the history: keep the last 4 turns, clip old tool output |
| `/exit` | quit |

Plain chat (`--plain`) has only `/help`, `/clear`, `/new`, `/status` and
`/exit` (or `exit` / `quit`).

### Keys

| Key | Action |
|---|---|
| Enter | send |
| Alt+Enter, Ctrl+J, or `\` at the end of a line | new line |
| Up / Down | move between lines, then through input history |
| Ctrl+R | search input history |
| Tab | complete a `/command` |
| Ctrl+C | stop the running request (the session continues); when idle, clear the line; twice to exit |
| Ctrl+O | see any tool call's full arguments and output |
| PgUp / PgDn, mouse wheel | scroll the transcript |
| Ctrl+Home / Ctrl+End | top of the transcript / back to the newest output |
| Ctrl+L | redraw |
| Ctrl+D | exit (on an empty line) |

In the session picker: type to search, Tab switches between this folder and
all folders, Enter resumes, Esc cancels.

---

## 5. One task without a conversation

```powershell
silvia run "what GPU do I have?"                 # print the answer and exit
silvia run "list the python files in silvia" --json   # JSON: answer, tool calls, timing
silvia run "run git status" --yes                # approve shell commands without asking
silvia run "summarise README.md" --max-iterations 5
```

Without `--yes`, `run` asks before shell commands when a terminal is
attached, and declines them otherwise.

---

## 6. Saved sessions

Every chat is saved as it happens, in `.silvia\sessions.db`.

```powershell
silvia sessions list                     # recent sessions, newest first
silvia sessions list --here -n 20        # only this folder, up to 20
silvia sessions list --json
silvia sessions show 3f9a                # print a conversation
silvia sessions show 3f9a --tool-output  # include the stored tool output
silvia sessions search kingfisher        # by title, folder or message text
silvia sessions rename 3f9a "router fix"
silvia sessions export 3f9a                          # Markdown file in this folder
silvia sessions export 3f9a --format json -o out.json
silvia sessions export 3f9a -o -                     # print to the terminal
silvia sessions delete 3f9a              # asks first; --yes skips the question
```

Resuming never runs old tool calls again and never restores "always"
approvals. Set `SILVIA_SESSIONS=0` to stop saving.

---

## 7. Health and information

```powershell
silvia status                    # models online, workspace, paths
silvia doctor                    # full health check with next steps
silvia models list               # configured models: role, name, backend, endpoint
silvia models status             # which models are online
silvia config show               # effective settings and the variables that set them
silvia config paths              # where code, config, data and logs live
silvia tools list                # the 17 tools
silvia tools list --category filesystem   # categories: filesystem, process, system, research, skills, coordination
silvia --version
silvia --help                    # also: silvia <command> --help
```

---

## 8. Subagents and skills

```powershell
silvia agents list                                   # the 8 profiles and their tools
silvia agents run explorer "find where sessions are saved"
silvia agents run coder "add a docstring to silvia/events.py"
```

Profiles: `general`, `coder`, `explorer`, `researcher`, `file_manager`,
`debugger`, `planner` (orchestrator, no tools), `verifier`.

```powershell
silvia skills list
silvia skills import C:\path\to\my-skill          # a folder with SKILL.md
silvia skills import C:\path\to\SKILL.md          # a single file
silvia skills import https://github.com/user/repo.git
silvia skills import C:\path\to\my-skill --force  # replace one with the same name
```

---

## 9. Benchmarks, meta-harness and tests

These run real tasks against the live models, so start the servers first.
For comparable numbers, set `$env:SILVIA_TEMPERATURE = "0"`.

```powershell
silvia benchmark run                                    # all 36 tasks
silvia --model worker benchmark run --label after-x     # pin the tier and name the run
silvia benchmark run --categories filesystem recovery   # some categories
silvia benchmark run --tasks BM-016 BM-091 --repeat 2   # some tasks, twice
silvia benchmark compare before-x after-x               # two runs, by label or id
silvia benchmark compare                                # the last five runs
```

```powershell
silvia meta-harness run --iterations 3     # experiments on SILVIA's configuration
silvia meta-harness status                 # past experiments
silvia meta-harness promote <id>           # applies to the running process only
silvia meta-harness rollback <id>
```

The unit tests need no models:

```powershell
.venv\Scripts\python -m pytest silvia/tests -q
.venv\Scripts\ruff check silvia --select F,E9 --exclude silvia/tests/fixtures
```

---

## 10. When something goes wrong

| Problem | Command |
|---|---|
| Nothing answers | `silvia models serve --wait`, then `silvia status` |
| Not sure what's wrong | `silvia doctor` |
| Router shows offline | `scripts\start_router.bat` (the worker must be running) |
| `silvia` not found | run step 1c again, then open a new terminal, or use `.venv\Scripts\silvia` |
| The interface misbehaves in this terminal | `silvia chat --plain` |
| Is the worker's service alive? | `llama.exe service status` |

**The worker won't start again** ("couldn't bind HTTP server socket …
service.sock" in `%APPDATA%\llama.cpp\service.log`). A stopped service can
leave a socket file that Windows refuses to delete. Close the worker window,
end any `llama.exe` in Task Manager, then move the folder aside:

```powershell
Rename-Item $env:APPDATA\llama.cpp llama.cpp.stale
```

```powershell
New-Item -ItemType Directory $env:APPDATA\llama.cpp
```

Then run `silvia models serve --wait` again. More causes and fixes are in
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

---

## 11. Settings

SILVIA reads settings from the environment, then from `.env` in the
repository root. For example:

```powershell
$env:SILVIA_PROFILE = "worker_only"    # this terminal only
silvia config show                     # check what is in effect
```

Every variable and its default is listed in
[docs/CLI_REFERENCE.md](docs/CLI_REFERENCE.md#environment-variables).
