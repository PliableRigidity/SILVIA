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
| `--profile NAME` | override `SILVIA_PROFILE` for this run. The name is not validated, and only `worker_only` and `orchestrator_only` change anything (see [ORCHESTRATION.md](ORCHESTRATION.md#execution-profiles)) |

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
| `silvia models serve [--wait] [--timeout N] [--skip-ornith] [--skip-worker] [--with-router]` | launch the inference servers (Windows `.bat` scripts, new console windows). `silvia serve` is an alias | Working on Windows; prints instructions elsewhere |
| `silvia agents list` | subagent profiles: tier, tool budget, exact tools | Working |
| `silvia agents run <profile> "task"` | run one subagent and print its `<subagent-result>` report | Working |
| `silvia tools list [--category C]` | registered tools by category | Working |
| `silvia skills list` | installed skills | Working |
| `silvia skills import <path-or-git-url>` | import a skill. **Git URLs are copied into the skills folder; local paths are registered for that process only and do not persist** (known bug) | Partial |
| `silvia benchmark run [--categories ...] [--tasks ...] [--repeat N] [--label L]` | run the benchmark suite (see [BENCHMARKING.md](BENCHMARKING.md)) | Working |
| `silvia benchmark compare A B` | compare two saved runs by id or label | Working |
| `silvia meta-harness run [--iterations N]` | run meta-harness experiments (see [META_HARNESS.md](META_HARNESS.md)) | Partial (prototype) |
| `silvia meta-harness status` | experiment history | Working |
| `silvia meta-harness promote <id>` / `rollback <id>` | accept or reject an experiment. Promotion affects only that process | Partial |
| `silvia config show` | effective settings, each with the variable that sets it | Working |
| `silvia config paths` | where code, config, runtime data, logs and models live | Working |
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
| 1 | the task failed (`run`), or a subagent report said `state="failed"` (`agents run`) |
| 2 | `silvia server` (not implemented) |
| 3 | no model online (`run`) |

## The interactive interface (TUI)

`silvia` with no command, or `silvia chat`, opens the interactive interface when
both input and output are a terminal. It keeps the terminal's own scrollback, so
scrolling, selecting and copying work as usual. Finished messages are printed
once. Only the bottom of the screen is redrawn:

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
| `/clear` | forget the conversation so far |
| `/compact` | shrink the history without a model call: keep the last 4 turns, clip old tool output |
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

Logs go to `.silvia/tui.log`, not the screen.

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
- its commands are `/help`, `/clear`, `/status` and `/exit` (or `exit` /
  `quit`; Ctrl+D also leaves). The TUI's other slash commands are not
  available there.

Colours are switched off when output is piped, or when `NO_COLOR=1` or
`TERM=dumb` is set. When the console or a pipe can't show a character (a
cp1252 pipe on Windows), SILVIA prints a look-alike instead of `?`.

## Environment variables

SILVIA reads them from the environment, then from `<SILVIA_HOME>/.env`.
`silvia config show` prints the main ones with their current values.

| Variable | Default | Used for |
|---|---|---|
| `SILVIA_HOME` | repository root | home for `.env`, skills, runtime data |
| `SILVIA_PROFILE` | `full_routing` | execution profile |
| `SILVIA_TEMPERATURE` | `0.6` | sampling temperature (benchmarks: `0`) |
| `SILVIA_CONFIRM_TOOLS` | `execute_command` | tools that ask before running |
| `SILVIA_TOOL_RESULT_CHARS` | `12000` | characters of one tool result sent to the model |
| `MAX_ITERATIONS` | `15` | model calls per task |
| `MAX_TOOL_CALLS` | `50` | tool calls per task |
| `MAX_ACTIVE_SUBAGENTS` | `8` | subagents running at once |
| `MAX_DELEGATION_DEPTH` | `3` | nesting limit for subagents |
| `POLYSTRATA_BASE_URL` | `http://127.0.0.1:8080/v1` | orchestrator endpoint |
| `LLAMACPP_WORKER_URL` | `http://127.0.0.1:8081/v1` | worker endpoint |
| `LLAMACPP_ROUTER_URL` | `http://127.0.0.1:8082/v1` | router endpoint |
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
| `SILVIA_RUNTIME_DIR` | `<home>/.silvia` | tool outputs, background logs, chat history, TUI log |
| `SILVIA_LOG_LEVEL` | `INFO` | log level of the TUI log file |
| `META_MAX_ITERATIONS` | `5` | default meta-harness iterations |
| `SILVIA_PLAIN` | unset | force plain chat |
| `SILVIA_GLYPHS` | auto | `unicode` or `ascii` TUI symbols |
| `NO_COLOR` | unset | no colours in plain output |

**Defined in `config.py` but not read by any code at this checkpoint:**
`OLLAMA_BASE_URL`, `LLAMA_EXE`, `POLYSTRATA_ROOT`, `POLYSTRATA_CONFIG`,
`POLYSTRATA_PYTHON`, `POLYSTRATA_SERVER`, `LLAMACPP_WORKER_PORT`,
`LLAMACPP_ROUTER_PORT`, `LLM_REQUEST_TIMEOUT`, `TOOL_TIMEOUT_SECONDS`,
`TASK_TIMEOUT_SECONDS`, `MAX_REPAIR_ATTEMPTS`, `COMMAND_OUTPUT_LIMIT`,
`WEB_FETCH_TIMEOUT`, `META_TOKEN_BUDGET`, `META_EXPERIMENT_TIMEOUT`,
`BENCHMARK_DIR`, plus the constants `DANGEROUS_COMMANDS`,
`AUTO_APPROVE_TOOLS` and `TRACE_STORE`. Setting them has no effect. The launch
scripts carry their own paths. `REQUIRE_APPROVAL_TOOLS` is read only by an
inactive branch of `PermissionEngine.check_tool`; approvals are driven by
`SILVIA_CONFIRM_TOOLS`.
