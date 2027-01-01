# Developing SILVIA

How to work on the `silvia/` package: layout, workflow, tests, benchmarks,
extension points and debugging. Install it first with
[GETTING_STARTED.md](GETTING_STARTED.md).

## Repository layout

The repository holds several applications. This work concerns `silvia/`.

```
CMD-CTR/
├── silvia/                     SILVIA agent (this documentation)
│   ├── __init__.py, __main__.py   version; `python -m silvia`
│   ├── config.py               every setting (env vars / .env)
│   ├── events.py               event bus for the UI
│   ├── cli/                    main.py (argparse commands), session.py (Conversation, plain chat), display.py
│   ├── tui/                    app.py (full-screen prompt_toolkit app), transcript.py (scrollable conversation), state.py (LiveState), render.py (Rich), commands.py (slash commands)
│   ├── orchestration/          harness.py (agent loop), agent_manager.py (subagents), context.py (session facts), task.py
│   ├── routing/                router.py (rules + the LFM2.5-350M router model)
│   ├── inference/              base.py (types, streaming), llamacpp.py, polystrata.py, model_registry.py, model_manager.py
│   ├── tools/                  registry.py + fs.py, process.py, system.py, research.py, coordination.py
│   ├── permissions/            engine.py
│   ├── skills/                 loader.py, registry.py, examples/git-helper/SKILL.md
│   ├── benchmark/              runner.py, tasks/task_suite.py, fixtures/, diagnose_gpu.py
│   ├── meta_harness/           experiment.py
│   ├── sessions/               store.py (SQLite), recorder.py, history.py, restore.py, export.py, redact.py
│   └── tests/                  pytest suite (273 tests)
├── scripts/                    model launchers (.bat), install_silvia_command.ps1/.sh
├── docs/                       this documentation; docs/backend/ = the older CMD-CTR backend docs
├── pyproject.toml              packaging for silvia/ only
├── backend/, frontend/, agent/, magi_ui/, silvia-agent/ …   the separate CMD-CTR application and earlier generations
└── OPENCODE_HARNESS_COMPARISON.md, PROGRESS_AGENT_ARCH.md, OPEN_SILVIA_*.md   records of past work
```

`silvia/` imports nothing from `backend/`, and the backend imports nothing
from `silvia/`.

## Workflow

1. Work on a branch (this phase: `next/agent-architecture`).
2. Make the change with a test (`silvia/tests/`).
3. Run the unit tests (seconds).
4. If the change touches prompts, tool descriptions, routing or the harness
   loop, run the worker benchmark and compare it with a baseline from the
   same tree.
5. Update the relevant page in `docs/`.

The editable install means edits apply immediately, with no reinstall
(except after `pyproject.toml` changes).

## Tests

```powershell
.venv\Scripts\python -m pytest silvia/tests -q          # SILVIA: 273 tests, ~15 s, no models needed
python -m pytest backend/tests -q                        # CMD-CTR backend: 377 tests (system Python: needs FastAPI, not in .venv)
```

| File | Covers |
|---|---|
| `test_harness_reliability.py` | loop endings, budgets, escalation, retries, context trimming, tool scope (scripted fake models) |
| `test_tui.py` | event bus, streamed-completion assembly, harness events, LiveState, slash commands, approvals, plain fallback, the app driven through a pipe |
| `test_tools.py`, `test_permissions.py` | tools, argument repair, roots, the dangerous-command block |
| `test_cli_commands.py`, `test_cli_regressions.py` | CLI commands, approvals in `run` and chat, regressions from manual testing |
| `test_routing.py`, `test_agent_manager.py`, `test_inference.py`, `test_skills.py` | their modules |

Tests use scripted fake models (`Scripted`, `MM` in
`test_harness_reliability.py`), `httpx.MockTransport` for HTTP, and
prompt_toolkit's `create_pipe_input` and `DummyOutput` for the TUI. Pitfalls:
- `silvia.cli.session` binds `get_model_manager` at import. A test that
  monkeypatches the module function before session is first imported can
  leak its stub, so give a `Conversation` in a test a fresh `ModelManager()`.
- `Harness()` creates the permission-engine singleton from the current
  `cfg.FS_*_ROOTS`. A test that patches the roots and builds a harness must
  also patch `silvia.permissions.engine._instance` to `None`, or later tests
  inherit its temporary roots.
- Tests that touch files use the `ws` fixture, which points the roots at
  `tmp_path`.

## Static checks

No linter is configured in `pyproject.toml`. The checkpoint uses:

```powershell
python -m ruff check silvia --select F,E9 --exclude silvia/benchmark/fixtures   # pyflakes errors and syntax
python -m compileall -q silvia
```

## Benchmarks

See [BENCHMARKING.md](BENCHMARKING.md). The minimal before/after procedure:

```powershell
$env:SILVIA_TEMPERATURE = "0"
silvia --model worker benchmark run --label before --repeat 2
# ...change...
silvia --model worker benchmark run --label after --repeat 2
silvia benchmark compare before after
```

## Extending SILVIA

| To add | See |
|---|---|
| a tool | [TOOLS.md](TOOLS.md#adding-a-tool) |
| a skill | [SKILLS.md](SKILLS.md#writing-a-skill) |
| a subagent profile | [SUBAGENTS.md](SUBAGENTS.md#adding-a-profile) |
| an inference backend | [MODELS_AND_INFERENCE.md](MODELS_AND_INFERENCE.md#adding-an-inference-backend) |
| harness behaviour | [ORCHESTRATION.md](ORCHESTRATION.md#harness-extension-points) |
| a benchmark task | [BENCHMARKING.md](BENCHMARKING.md#adding-a-task) |
| a TUI slash command | `silvia/tui/commands.py`: write `async def cmd_x(app, arg)` and add a `Command` to `COMMANDS`. Only add commands that work |
| something the TUI should show | emit an event from the core (`silvia.events.emit(kind, **data)`), handle it in `tui/state.py LiveState.handle`, render it in `tui/render.py` |

Rules that kept the harness reliable:
- Deterministic tools beat prompt hints.
- Fail loudly with an error, never a guess.
- Put task hints in tool descriptions, not the system prompt.
- Keep core modules free of UI code.
- Rich consoles in the TUI use `markup=False`: shown text is data. Build
  styled cells with `rich.text.Text`, never `"[dim]...[/dim]"` strings.

## Logging and debugging

| Where | What |
|---|---|
| `.silvia/tui.log` | the TUI's log, all modules, at `SILVIA_LOG_LEVEL` (default INFO). The TUI logs to a file so output doesn't tear the screen |
| stderr | the plain CLI: Python's default logging (warnings and errors) |
| `.silvia/tool-output/` | full text of every tool result that was truncated for the model |
| `.silvia/background/` | output of background processes |
| `benchmark_results/*.json` | per-task traces: tool, arguments, ok, result |
| Ctrl+O in the TUI | full arguments and output of any tool call this session |
| `silvia status`, `silvia doctor` | model availability, real context size, roots, configuration |
| `silvia run --json` | machine-readable answer plus tool-call outcomes |

`silvia config paths` lists these locations, including the TUI log.

The headless TUI driver used during development sends keys through a pipe
and reads the renderer's screen buffer; see `test_tui.py` for the pattern.

## Code conventions

- Python ≥ 3.11, `from __future__ import annotations`, async throughout the
  core.
- Ideas adapted from OpenCode (MIT) carry an attribution comment. OpenCode is
  a read-only reference, and no code was copied. Code from AGPL projects
  (World Monitor) must never be copied or ported.
- Configuration lives in `silvia/config.py`. Read settings at call time
  (`from silvia import config as cfg; cfg.X`), so tests and `--profile` can
  override them.
