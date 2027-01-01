# SILVIA

> **S**trategic **I**ntelligence, **L**ogistics, **V**oice & **I**ntegrated **A**ssistant

This repository (CMD-CTR) holds two generations of SILVIA:

| | What | Where | Docs |
|---|---|---|---|
| **SILVIA agent** (this branch's focus) | a local-first engineering agent for the terminal: interactive TUI and CLI, model routing between a fast 8B worker and a 35B orchestrator, tools, subagents, skills, benchmark | `silvia/` | [docs/](docs/ARCHITECTURE.md) |
| **CMD-CTR backend** | the earlier web/voice "personal AI OS": FastAPI backend, React frontend, voice pipeline, hardware board, node registry | `backend/`, `frontend/` | [docs/backend/](docs/backend/README.md) |

The two share the repository and the root `.env`, but no code.

---

## SILVIA agent

SILVIA runs on your own computer. It reads and edits files, runs commands
(with your approval), inspects the machine, and delegates to subagents. It
uses local models served by llama.cpp and PolyStrata, with nothing sent to
the cloud.

```text
SILVIA 4.0.0.dev0  ~\Documents\GitHub\CMD-CTR  · profile full_routing
  orchestrator  ●  Ornith 1.5 35B-A3B (APEX-I-COMPACT)  PolyStrata 127.0.0.1:8080  ctx 131.1k
  worker        ●  LFM2.5-8B-A1B (Q4_K_M)               llama.cpp 127.0.0.1:8081   ctx 16.4k
  router        ●  LFM2.5-350M (Q8_0)                   llama.cpp 127.0.0.1:8081   ctx 4.1k
```

### Quick start

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1   # `silvia` in every terminal
silvia models serve --wait        # start the model servers (Windows)
silvia status                     # check what is online
silvia                            # interactive interface
silvia run "what GPU do I have?"  # one task, then exit
```

All the commands on one page: [COMMANDS.md](COMMANDS.md). Full instructions,
including Linux and WSL: [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

### Status at the 2027-01-01 checkpoint

| Area | Status |
|---|---|
| Agent loop, error handling, escalation, context budgeting | ✅ working |
| Rule-based routing, local answers, execution profiles, tier override and fallback | ✅ working (router model: on by default, spot-checked, not benchmarked) |
| llama.cpp and PolyStrata clients, streaming with tools | ✅ working |
| 17 tools, permission engine, approvals | ✅ working |
| 8 subagent profiles via `delegate` | ✅ working (sequential, not parallel) |
| CLI and full-screen interactive TUI, plain fallback, system-wide command | ✅ working (Windows Terminal and PowerShell tested) |
| Persistent chat sessions: saved as they happen, `--continue` / `--resume`, picker, search, export, crash recovery | ✅ working (tested live with the worker and orchestrator) |
| Skills (`SKILL.md`): list, find, load, import from a folder, file or git | ✅ working (git import: unverified) |
| Benchmark (36 tasks) | ✅ working: worker 70/72 on Dec 31 (60/72 before the harness work), 32/36 in this checkpoint's single run (variance; see [BENCHMARKING.md](docs/BENCHMARKING.md)) |
| Meta-harness | 🟡 prototype: promotion doesn't persist |
| Persistent memory, skill learning, model adaptation, standalone install | 📋 planned ([ROADMAP.md](docs/ROADMAP.md)) |

Tests: 273 SILVIA tests and 377 backend tests pass.

### Documentation

**Start with the [engineering case study](docs/SILVIA_CASE_STUDY.md).** It
covers what SILVIA is, how it evolved from MAGI and CMD-CTR, its architecture
in diagrams, the models, the measured results, a status matrix and the
roadmap. The pages below are the reference.

| Page | Covers |
|---|---|
| [COMMANDS.md](COMMANDS.md) | every command to install, start and use SILVIA, on one page |
| [SILVIA_CASE_STUDY.md](docs/SILVIA_CASE_STUDY.md) | engineering case study: motivation, evolution, architecture diagrams, decisions, results, status, roadmap |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | system overview, request lifecycle, components, data flow, design decisions |
| [GETTING_STARTED.md](docs/GETTING_STARTED.md) | requirements, install, `silvia` command, models, servers, configuration, platforms |
| [CLI_REFERENCE.md](docs/CLI_REFERENCE.md) | every command, option, TUI key, slash command, exit code and environment variable |
| [MODELS_AND_INFERENCE.md](docs/MODELS_AND_INFERENCE.md) | model roles, clients, streaming, context, server setup, adding a backend |
| [ORCHESTRATION.md](docs/ORCHESTRATION.md) | routing strategies, execution profiles, the agent loop, history, prompting |
| [SUBAGENTS.md](docs/SUBAGENTS.md) | delegation, profiles, limits |
| [TOOLS.md](docs/TOOLS.md) | the 17 tools, the execution path, adding a tool |
| [SKILLS.md](docs/SKILLS.md) | skill format, sources, usage, writing one |
| [META_HARNESS.md](docs/META_HARNESS.md) | the experiment loop and its limits |
| [BENCHMARKING.md](docs/BENCHMARKING.md) | tasks, grading, metrics, results on record, fair comparisons |
| [SECURITY.md](docs/SECURITY.md) | what is enforced, approvals, known limitations |
| [DEVELOPMENT.md](docs/DEVELOPMENT.md) | layout, workflow, tests, static checks, extending, debugging |
| [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | fixes for common problems; the full known-issues list |
| [ROADMAP.md](docs/ROADMAP.md) | Phases 1–6 and robotics, with status |

Records of past work, kept at the root:
- [OPENCODE_HARNESS_COMPARISON.md](OPENCODE_HARNESS_COMPARISON.md): the
  December 2026 harness improvements, with benchmark evidence;
- [PROGRESS_AGENT_ARCH.md](PROGRESS_AGENT_ARCH.md): the initial agent build;
- [SILVIA_ARCHITECTURE_GUIDE.md](SILVIA_ARCHITECTURE_GUIDE.md): an
  evidence-based study of the repository's generations;
- `OPEN_SILVIA_*.md`: the backend orchestration rebuild.

---

## CMD-CTR backend

The FastAPI and React application, with voice, hardware, nodes and Brain63,
is documented unchanged in [docs/backend/README.md](docs/backend/README.md).
It was not re-verified at this checkpoint. Its tests run with the system
Python: `python -m pytest backend/tests`.

## License

No LICENSE file is included in the repository. The earlier README stated
MIT. *SILVIA is a personal project.*
