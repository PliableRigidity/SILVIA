# SILVIA CLI reference

Every `silvia` command, option, interface key, slash command, exit code and
setting, as implemented in `silvia/cli/main.py`, `silvia/cli/session.py` and
`silvia/tui/`. For installation see [GETTING_STARTED.md](GETTING_STARTED.md).

`silvia` and `python -m silvia` are the same program and take the same arguments.

## Global options

Global options go **before** the command:

| Option | Effect |
|---|---|
| `--version` | print the version (`4.0.0.dev0`) |
| `--model worker\|orchestrator` | force the model tier for `chat` and `run` |
| `--profile NAME` | override `SILVIA_PROFILE` for this run: `full_routing`, `worker_only` or `orchestrator_only` (see [ORCHESTRATION.md](ORCHESTRATION.md#execution-profiles)). Any other value exits with code 2 |
| `-c`, `--continue` | chat: continue the most recent saved session started in this folder (otherwise the most recent anywhere). Sessions open in another running SILVIA are skipped. With none saved, a new session starts |
| `-r`, `--resume [ID]` | chat: resume a saved session by id or a unique id prefix (4+ characters). Without an ID: the TUI opens the session picker; plain chat prints a numbered list |

`--continue` and `--resume` are for chat only (`silvia --continue status`
exits with code 2). `--model` given with them wins over the model saved in the
session.

Example: `silvia --model orchestrator run "summarise the README"`.

## Commands

| Command | What it does | Status |
|---|---|---|
| `silvia` | interactive chat (same as `silvia chat`) | Working |
| `silvia chat [--plain] [--stream]` | interactive chat with tools, in the TUI when input and output are a terminal. `--plain`: line-based chat. `--stream`: stream plain text **without tools** | Working |
| `silvia run "task" [--yes] [--json] [--max-iterations N]` | one task, no conversation: print the answer and exit | Working |
| `silvia status` | which models are online (with the context the server reports), workspace, file roots, approval policy, home folder | Working |
| `silvia doctor` | health check: models, tools per category, skills, configuration, next steps | Working |
| `silvia models list` | configured models: role, name, backend, endpoint | Working |
| `silvia models status` | which models are online | Working |
| `silvia models serve [--wait] [--timeout N] [--skip-ornith] [--skip-worker] [--skip-router]` | launch the inference servers (Windows `.bat` scripts, new console windows). The router model is served by the worker's llama service; `--wait` also loads it. `--skip-router` leaves it out (rule-based routing). `silvia serve` is an alias; the old `--with-router` is accepted and does nothing | Working on Windows; prints instructions elsewhere |
| `silvia agents list` | subagent profiles: tier, tool budget, exact tools | Working |
| `silvia agents run <profile> "task"` | run one subagent and print its `<subagent-result>` report | Working |
| `silvia tools list [--category C]` | registered tools by category | Working |
| `silvia skills list` | installed skills | Working |
| `silvia skills import <source> [--force]` | install a skill folder, a skill's `.md` file, or a git URL into the skills folder. An installed skill of the same name is replaced only with `--force`. Exit code 1 on failure | Working (git import: unverified) |
| `silvia benchmark run [--categories ...] [--tasks ...] [--repeat N] [--label L]` | run the benchmark suite (see [BENCHMARKING.md](BENCHMARKING.md)) | Working |
| `silvia benchmark compare A B` | compare two saved runs by id or label | Working |
| `silvia meta-harness run [--iterations N]` | run meta-harness experiments (see [META_HARNESS.md](META_HARNESS.md)) | Partial (prototype) |
| `silvia meta-harness status` | experiment history | Working |
| `silvia meta-harness promote <id>` / `rollback <id>` | accept or reject an experiment. Promotion affects only that process | Partial |
| `silvia config show` | effective settings, each with the variable that sets it | Working |
| `silvia config paths` | where code, config, skills, runtime data, the TUI log, results and models live | Working |
| `silvia sessions list [--here] [-n N] [--json]` | saved chat sessions, newest first: id, age, messages, last model, title, folder; `[interrupted]` / `[open in another SILVIA]` flags. `silvia sessions` alone is the same | Working |
| `silvia sessions show <id> [--tool-output]` | print a session as Markdown | Working |
| `silvia sessions search <text> [-n N]` | sessions whose title, folder or messages contain the text (case-insensitive), with the matching line | Working |
| `silvia sessions rename <id> <title>` | give a session a title (otherwise it is named after its first request) | Working |
| `silvia sessions export <id> [--format md\|json] [-o FILE\|-] [--tool-output]` | write a session to a file (default `silvia-session-<id>.<format>` in this folder; `-o -` prints it) | Working |
| `silvia sessions delete <id> [--yes]` | delete a session permanently. Asks first; without a console it refuses unless `--yes` is given. A session open in another running SILVIA can't be deleted | Working |
| `silvia server` | **not implemented**: says SILVIA has no background service yet, exits 2 | Placeholder, by design |

### `silvia run`

- **Model:** the worker, or the orchestrator if the worker is offline, or the
  tier `--model` names. `run` does **not** route, so even "what time is it" goes
  to a model.
- **Exit codes:** 0 answered, 1 failed, 3 no model online. If `--model` names
  an offline tier it exits 3 and does not fall back.
- **Output:** tool calls are logged to stderr (`  -> tool {args}`). stdout
  carries only the answer, or only JSON with `--json`:

  ```json
  {"ok": true, "model": "worker", "answer": "...", "seconds": 4.5,
   "tool_calls": [{"tool": "execute_command", "ok": false}]}
  ```
- **Approvals:**
  - `--yes` approves every call and logs each to stderr.
  - Without `--yes`, a real console is asked.
  - With no console (piped, scheduled, stdin from `NUL` or `/dev/null`, Git
    Bash/mintty), the call is **declined**, so nothing runs unattended unless
    you said so.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | the task failed (`run`), a subagent report said `state="failed"` (`agents run`), or a `sessions` action failed (unknown id, nothing matched, delete declined) |
| 2 | `silvia server` (not implemented); `--continue`/`--resume` with a command other than chat; `sessions delete` with no console and no `--yes` |
| 3 | no model online (`run`) |

## The interactive interface (TUI)

`silvia` with no command, or `silvia chat`, opens the interactive interface when
both input and output are a terminal. It is a full-screen terminal application.
It runs in the same terminal window (no new window or tab), fills it and
follows resizes. It uses the alternate screen buffer where the terminal has
one, so the shell's earlier output is hidden while SILVIA runs and comes back
unchanged when you exit. On exit the cursor, input modes and colours are
restored, and control returns to the shell.

Top to bottom:

- **Transcript:** the startup block (models, endpoints, context sizes), then
  every finished message, tool line and reply. It scrolls inside SILVIA (keys
  below, or the mouse wheel) and follows new output until you scroll up. While
  you are scrolled up, a line above the input says how many newer lines are
  below.
- **Live area:** the streaming reply, "thinking" with the model's reasoning,
  running tools with their arguments, and running subagents.
- **Input:** multi-line, with history and `/command` completion.
- **Status bar:** model and role, backend, routing mode, context used and
  limit, running subagents, current state, and the main keys.

The status bar shows the context figure only after a model has reported its
token counts. Nothing is estimated.

What a turn shows:
- which model the request went to, and why;
- each tool call with a one-line result (`✓ grep  class Foo in src | 2 lines | 1.2s`);
- subagents: spawn, their own tool calls (indented), result;
- escalations and fallbacks between models;
- the reply, rendered as Markdown (tables, lists, highlighted code).

Press **Ctrl+O** to pick any tool call and see its full arguments and output.

| Key | Action |
|---|---|
| Enter | send (accepts the highlighted completion first) |
| Alt+Enter, Ctrl+J, or `\` at the end of a line | new line |
| Up / Down | move between lines, then through history |
| Ctrl+R | search history (saved in `.silvia/chat_history`) |
| Tab | complete a `/command` |
| Ctrl+C | stop the running request; the session continues. When idle: clear the line, twice to exit |
| Ctrl+O | tool call details |
| PgUp / PgDn | scroll the transcript a page |
| Ctrl+Home / Ctrl+End | top of the transcript / back to the newest output |
| mouse wheel | scroll the transcript (see `SILVIA_TUI_MOUSE`) |
| Ctrl+L | redraw |
| Ctrl+D | exit (on an empty line) |

Messages sent while a request is running are queued and run in order. Ctrl+C
drops the queue along with the running request.

| Command | What it does |
|---|---|
| `/help` | commands and keys |
| `/model [auto\|worker\|orchestrator]` | pick the model for the next requests (menu without an argument) |
| `/route [auto\|rules]` | routing strategy: the LFM2.5-350M router when it is online, or the deterministic rules |
| `/agents` | subagent profiles and this session's subagent runs; open a run's report |
| `/tools` | every tool: which ones the current model is offered, and which ask first |
| `/skills` | installed skills |
| `/status` | re-check the model servers |
| `/config` | effective settings and paths |
| `/permissions` | read/write folders, which tools ask, and revoke an "always" answer |
| `/new` | start a new conversation: empty history, no "always" approvals, a fresh screen. The previous one stays saved |
| `/resume [id or text]` | the session picker (below); with an id or id prefix, resume that session directly; with other text, the picker opens already searching for it |
| `/sessions [text]` | list the 20 most recent saved sessions, or search them |
| `/rename <title>` | rename the current session |
| `/export [md\|json] [path]` | write the current session to a file (default `silvia-session-<id>.md` in the current folder) |
| `/clear` | forget the conversation so far (the model's context only: the saved session keeps it) |
| `/compact` | shrink the history without a model call: keep the last 4 turns, clip old tool output. The saved session keeps everything |
| `/exit` | quit (also `/quit`, `/q`) |

**Approvals** appear as a menu above the input. The menu shows:
- for commands: the exact command, its absolute working directory, and its
  timeout or background mode;
- for file tools: the absolute path and the other arguments.

The choices are *Yes*, *Yes, and don't ask again for this tool this session*,
and *No*. Esc and Ctrl+C mean No. For half a second after the menu opens, keys
are ignored, so an Enter typed ahead can't approve by accident. Which tools ask
is still decided by the permission engine, exactly as in plain chat.

The model's `ask_user` questions are answered the same way: a menu when it
offers choices, otherwise the next thing you type.

**The session picker** (`/resume`, or `silvia --resume` with no id) lists
saved sessions newest first, six at a time. Each entry shows the title, then
how long ago it was used, the number of messages, the last model, the folder
and the id, with "last request interrupted" or "open in another SILVIA" where
that applies. Type to search titles, folders and message text (the matching
line is shown), Backspace to edit the search, Tab to switch between this
folder and all folders, Up/Down and PgUp/PgDn to move, Enter to resume, Esc to
cancel.

A **resumed session** is drawn again in the transcript from the record (requests,
routing lines, tool lines, subagents, notices, replies, earlier resumes), followed
by a summary of what the model continues with. See [Sessions](#sessions).

Logs go to `.silvia/tui.log`, not the screen. Anything written to the
terminal would tear the full-screen layout.

When you exit, the conversation is not left on the shell's screen, because the
shell's own screen is restored. It is saved, though: `silvia --continue`
brings it back, and `silvia sessions show <id>` prints it. To keep the output in
the terminal's scrollback, or to select text freely, use `silvia chat --plain`.

**Plain chat** (line-based, as before) is used:
- automatically when input or output is redirected, when `TERM=dumb`, or when
  `SILVIA_PLAIN=1` is set;
- with `silvia chat --plain`;
- with `silvia chat --stream`.

Piping still works: `echo "what time is it" | silvia chat`.

Glyphs: Windows Terminal and UTF-8 terminals on Linux and macOS get Unicode
symbols. The classic Windows console gets ASCII. To choose, set
`SILVIA_GLYPHS=unicode` or `SILVIA_GLYPHS=ascii`.

## Plain chat

`silvia chat --plain` (also used automatically for pipes, `TERM=dumb` and
`SILVIA_PLAIN=1`) is line-based:
- approval prompts are `y` (yes), `n` (no) and `a` (always for this tool this
  session);
- its commands are `/help`, `/clear`, `/new`, `/status` and `/exit` (or
  `exit` / `quit`; Ctrl+D also leaves). The TUI's other slash commands are not
  available there;
- it saves sessions too, and takes `--continue` and `--resume`: a resumed
  session prints its last few exchanges after the banner.

## Sessions

Every chat conversation (TUI and plain chat) is saved as it happens to
`<SILVIA_RUNTIME_DIR>/sessions.db`, a local SQLite file. `silvia run`, `agents
run` and benchmarks are not saved.

**What is saved**, each item as soon as it happens, in its own committed write:
- each request, before the model is called;
- routing, tool calls (name and arguments) and their results (output clipped
  to `SILVIA_SESSION_TOOL_CHARS`), text written before tool calls, subagent
  starts and reports, notices, declined approvals;
- each reply with the model role and name that produced it, then the end of
  the turn (finished, failed with its error, or interrupted, with the text
  streamed so far if you pressed Ctrl+C);
- the model-context messages of each finished turn (tool results at 600
  characters, as the live history keeps them);
- `/model` and `/route` changes, `/clear` and `/compact`, and each resume;
- per session: id, title, folder, creation and last-activity times, message
  count, model choice, routing mode, last model.

A session is created with its first request, so starting SILVIA and leaving
again saves nothing. Text that looks like a secret (private keys; `sk-`,
`ghp_`, `AKIA`, `xox`, `hf_` and `AIza` tokens; `Authorization:` headers;
`password=`, `api_key:`, `token=` and similar assignments; arguments named
like a password, secret, token or key) is replaced with `[redacted]` before
anything is written. The conversation in progress is not changed. This is
pattern matching: a secret in a form it doesn't recognise is stored as
written. `SILVIA_SESSIONS=0` turns saving off.

**Resuming** (`/resume`, `--continue`, `--resume`) restores:
- the model context: the history the live session had (finished turns with
  their tool exchanges, interrupted ones as a short note, failed ones not at
  all, with `/clear` and `/compact` applied where they happened), trimmed
  from the oldest turn to `SILVIA_SESSION_RESTORE_TOKENS`. Older turns stay
  on screen and in the file but are not sent;
- the model choice and routing mode (a `--model` flag wins);
- the transcript, and the tool records behind Ctrl+O.

It does **not** run anything again. Stored tool calls are context the model
can read. "Always" approvals are not restored: approval starts fresh. Subagents,
background commands and requests that had not finished are shown as not
running. The system prompt is built fresh (today's date, the current folder).
If you resume in a different folder, a warning says which folder the session
was started in.

**Interrupted sessions.** If SILVIA exits or is killed mid-request (terminal
closed, crash, power loss), the request is already saved. On the next resume,
the unfinished turn is marked interrupted. In the TUI the request is put back
in the input box: Enter sends it again as a new request, Ctrl+C clears it.
Text that was streaming when the process died is not saved. Only a Ctrl+C
interruption keeps the partial text.

**Several SILVIAs at once.** Each session belongs to the process that has it
open, recorded by process id and start time. Another SILVIA won't resume or
delete it while that process runs, and `--continue` skips it. Once the owner
has exited, or was killed, the session is free again. The file uses SQLite WAL
mode with a busy timeout, so processes can write to it at the same time.

**Storage format.** The schema version is in `PRAGMA user_version` (now 1). A
file written by a newer SILVIA is refused, not changed. A file SQLite can't
read is renamed to `sessions.db.damaged-<time>` and a new one is started.

Colours are switched off when output is piped, or when `NO_COLOR=1` or
`TERM=dumb` is set. When the console or a pipe can't show a character (a
cp1252 pipe on Windows), SILVIA prints a look-alike instead of `?`.

## Environment variables

SILVIA reads them from the environment, then from `<SILVIA_HOME>/.env`.
`silvia config show` prints the main ones with their current values.

| Variable | Default | Used for |
|---|---|---|
| `SILVIA_HOME` | repository root | home for `.env`, skills, runtime data |
| `SILVIA_PROFILE` | `full_routing` | execution profile: `full_routing`, `worker_only` or `orchestrator_only` |
| `SILVIA_TEMPERATURE` | `0.6` | sampling temperature (benchmarks: `0`) |
| `SILVIA_CONFIRM_TOOLS` | `execute_command` | tools that ask before running |
| `SILVIA_TOOL_RESULT_CHARS` | `12000` | characters of one tool result sent to the model |
| `MAX_ITERATIONS` | `15` | model calls per task |
| `MAX_TOOL_CALLS` | `50` | tool calls per task |
| `MAX_ACTIVE_SUBAGENTS` | `8` | subagents running at once |
| `MAX_DELEGATION_DEPTH` | `3` | nesting limit for subagents |
| `POLYSTRATA_BASE_URL` | `http://127.0.0.1:8080/v1` | orchestrator endpoint |
| `LLAMACPP_WORKER_URL` | `http://127.0.0.1:8081/v1` | worker endpoint |
| `LLAMACPP_ROUTER_URL` | `LLAMACPP_WORKER_URL` (`http://127.0.0.1:8081/v1`) | router endpoint; by default the worker's llama service, which serves both models |
| `MODEL_ORCHESTRATOR` | `ornith-1.5-35b-a3b-apex-i-compact` | model name sent to PolyStrata |
| `MODEL_WORKER` | `LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M` | model name sent to the worker server |
| `MODEL_ROUTER` | `LiquidAI/LFM2.5-350M-GGUF:Q8_0` | model name sent to the router server |
| `CTX_WORKER` / `CTX_ROUTER` | `16384` / `4096` | assumed context when the server doesn't report it |
| `GPU_LAYERS_WORKER` / `GPU_LAYERS_ROUTER` | `35` / `0` | recorded in the model registry (the `.bat` scripts set their own) |
| `LLAMA_CACHE` | `~/.cache/llama` | where llama.exe caches GGUF files |
| `LFM_WORKER_PATH` / `LFM_ROUTER_PATH` | inside `LLAMA_CACHE` | model file paths in the registry |
| `POLYSTRATA_DATA` | machine-specific path | PolyStrata model folder (registry path for Ornith) |
| `FS_READ_ROOTS` / `FS_WRITE_ROOTS` | home + start folder | folders the file tools may use (`os.pathsep`-separated) |
| `SEARXNG_URL` | empty | SearXNG base URL; enables `web_search` |
| `SILVIA_SKILLS_DIR` | `<home>/.agents/skills` | user-installed skills |
| `SILVIA_RUNTIME_DIR` | `<home>/.silvia` | tool outputs, background logs, input history, TUI log, `sessions.db` |
| `SILVIA_SESSIONS` | `1` | `0` turns off saving chat sessions |
| `SILVIA_SESSION_TOOL_CHARS` | `4000` | characters of each tool result kept in the saved session (`0`: none). The model's history of earlier turns keeps 600 either way |
| `SILVIA_SESSION_RESTORE_TOKENS` | `8000` | at most this many tokens (estimate) of a resumed conversation go back into the model's context |
| `SILVIA_LOG_LEVEL` | `INFO` | log level of the TUI log file |
| `META_MAX_ITERATIONS` | `5` | default meta-harness iterations |
| `SILVIA_PLAIN` | unset | force plain chat |
| `SILVIA_TUI_MOUSE` | `1` | `0` leaves the mouse to the terminal: plain click-drag selects text, and the transcript scrolls with PgUp/PgDn only. With it on, most terminals (Windows Terminal, iTerm2, GNOME Terminal) still select text with Shift+drag |
| `SILVIA_GLYPHS` | auto | `unicode` or `ascii` TUI symbols |
| `NO_COLOR` | unset | no colours in plain output |

Every variable above is read by the code. Settings that nothing read were
removed after the 2027-01-01 checkpoint: `OLLAMA_BASE_URL`, `LLAMA_EXE`,
`POLYSTRATA_ROOT`/`_CONFIG`/`_PYTHON`/`_SERVER`, `LLAMACPP_WORKER_PORT`/`_ROUTER_PORT`,
`LLM_REQUEST_TIMEOUT`, `TOOL_TIMEOUT_SECONDS`, `TASK_TIMEOUT_SECONDS`,
`MAX_REPAIR_ATTEMPTS`, `COMMAND_OUTPUT_LIMIT`, `WEB_FETCH_TIMEOUT`,
`META_TOKEN_BUDGET`, `META_EXPERIMENT_TIMEOUT` and `BENCHMARK_DIR`. Setting
them never had an effect. The model launch scripts carry their own paths in
their `set` lines.
