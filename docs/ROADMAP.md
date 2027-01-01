# SILVIA agent roadmap

The current phase and the plan for the `silvia/` agent. The roadmap for the
older CMD-CTR backend is [backend/Roadmap.md](backend/Roadmap.md).

Legend:
- ✅ **Done:** implemented, tested and used live.
- 🟡 **Partial:** implemented with known gaps.
- 🔍 **Unverified:** implemented but not exercised against real models or
  systems.
- 📋 **Planned:** not implemented.

**Current position (2027-01-01):** Phase 1 is complete enough for a
checkpoint. Phase 2 has a foundation; Phases 3–6 are prototypes or plans.

```mermaid
flowchart LR
    P1["Phase 1<br/>Core agent<br/>✅ checkpoint"] --> P2["Phase 2<br/>Universal skill adapter<br/>🟡 foundation"]
    P2 --> P3["Phase 3<br/>Meta-harness optimisation<br/>🟡 prototype"]
    P3 --> P4["Phase 4<br/>Persistent memory,<br/>adaptive skills 📋"]
    P4 --> P5["Phase 5<br/>Model adaptation 📋"]
    P5 --> P6["Phase 6<br/>Deployment and<br/>distribution 🟡 groundwork"]
    P6 -.-> R["Optional: robotics 📋"]
```

## Phase 1: Core agent implementation and stabilisation (current)

| Item | Status | Notes |
|---|---|---|
| Harness agent loop (four reply endings, budgets, last-step summary) | ✅ | `test_harness_reliability.py` |
| Error handling: transient retry, overflow prune, tools-rejected retry, tier fallback | ✅ | |
| Escalation worker → orchestrator | ✅ | |
| Context budgeting from the server's real `n_ctx` | ✅ | |
| Rule-based routing, DIRECT local answers, `--model` / `/model` | ✅ | |
| Router-model routing (LFM2.5-350M) | 🟡 | on by default, served by the worker's llama service; profile and DIRECT handling unit-tested; live spot check 11 of 12 agree with the rules; not benchmarked |
| Execution profiles (`full_routing`, `worker_only`, `orchestrator_only`), validated | ✅ | the two no-op profiles were removed |
| Inference clients: llama.cpp and PolyStrata, streaming with tools | ✅ | identical results streamed and not |
| 17 tools with name/argument repair, schema validation, output truncation | ✅ | `web_search` 🔍 (no SearXNG here) |
| Permission engine: roots, credential files, dangerous-command block, approvals | ✅ | limitations in [SECURITY.md](SECURITY.md) |
| Subagents: 8 profiles, allowlists, budgets, timeouts, result blocks, session facts | ✅ | sequential only |
| CLI: chat, run, status, doctor, models, agents, tools, skills, benchmark, config | ✅ | |
| Interactive TUI, full screen (scrollable transcript, streaming, tool/subagent activity, status bar, slash commands, approvals) | ✅ | Windows Terminal and PowerShell (ConPTY) tested live; Linux and SSH 🔍 |
| Plain-chat fallback, `python -m silvia`, a system-wide `silvia` command | ✅ | |
| Event bus decoupling the UI | ✅ | |
| Persistent sessions (SQLite): incremental saving, resume, picker, search, rename, export, delete, crash recovery, redaction | ✅ | `test_sessions.py`; live restart test with real models |
| Benchmark: 36 tasks, behavioural grading, metrics, compare | ✅ | worker 70/72 (Dec 31), 32/36 single run at this checkpoint (variance) |
| Documentation checkpoint | ✅ | this docs set |

**Closing Phase 1:**
- ✅ fix the local-path `skills import`;
- ✅ remove the no-op execution profiles, and validate the profile;
- ✅ remove the unused settings and dead approval code;
- ✅ give subagents the session facts;
- ✅ full-screen TUI: alternate screen, scrollable transcript, restored shell
  screen on exit (tested live in Windows Terminal and PowerShell);
- 📋 test the full-screen TUI over SSH and on Linux with `.venv-linux`. This
  needs a manual session, and for Linux a package install into a new venv.

## Phase 2: Universal skill adapter and interoperability

| Item | Status |
|---|---|
| `SKILL.md` format (front matter, required tools, tool-name mapping) | ✅ |
| Built-in and user skill folders, `find_skill` / `load_skill`, prompt listing | ✅ |
| Import from git | 🔍 |
| Import from a local folder or file (persistent, name-checked, `--force` to replace) | ✅ |
| Adapters for other agents' skill and command formats (for example Claude Code and OpenCode skills/commands, Cursor rules), mapping their tool names to SILVIA's | 📋 |
| Skill enable/disable, versions, updates, provenance | 📋 |
| MCP (Model Context Protocol) client: use external tool servers through the same registry and permission path | 📋 |
| Interoperable event/API surface so other front ends can drive SILVIA (the event bus is the in-process basis) | 📋 |

## Phase 3: Advanced meta-harness optimisation

| Item | Status |
|---|---|
| Experiment loop: baseline → proposal → candidate → accept/reject, history | 🟡 prototype |
| Proposals by model or heuristic (execution profile only, validated) | 🟡 |
| Persistent promotion with backup; real rollback | 📋 |
| Candidates covering prompts and tool descriptions, evaluated in isolated snapshots or worktrees | 📋 |
| Repeats, variance and significance over the full suite; budgets | 📋 |

Basis: the manual snapshot-and-repeat method that produced the December 2026
gains (see [OPENCODE_HARNESS_COMPARISON.md](../OPENCODE_HARNESS_COMPARISON.md)).

## Phase 4: Persistent memory and adaptive skill learning

| Item | Status |
|---|---|
| Within-session history with tool exchanges, trimming, `/compact` | ✅ |
| Saved conversations, resumable across restarts (`silvia/sessions`) | ✅ |
| Memory across sessions (projects, decisions, user preferences) | 📋 |
| Learning skills from successful task traces, with human review before a skill is saved | 📋 |
| Retrieval of relevant memory and skills per request within the worker's 16k budget | 📋 |

The CMD-CTR backend has its own memory systems (Brain63, KOSINE provider
framework). Reusing them is an option, not a decision.

## Phase 5: Model adaptation and capability transfer

| Item | Status |
|---|---|
| Per-tier tool policy and prompts tuned for a small model | ✅ (manual) |
| Collecting benchmark and real traces as training and evaluation data | 📋 |
| Fine-tuning or distilling the worker on SILVIA's tool use (orchestrator → worker transfer) | 📋 |
| Swapping models per role without code changes (display names and context from the server) | 🟡 (endpoints and names are configurable; display names and orchestrator context are fixed) |

## Phase 6: Mature deployment and distribution

| Item | Status |
|---|---|
| `pyproject.toml` package, `silvia` entry point, editable install | ✅ |
| User-level command installer (Windows, Linux/WSL) | ✅ (Linux script 🔍: no `.venv-linux` yet) |
| Code/data separation through `SILVIA_HOME`, `SILVIA_RUNTIME_DIR` | ✅ groundwork |
| Standalone install (`pipx` / `uv tool` / installer), per-user data folder, first-run setup | 📋 |
| Versioned releases, changelog | 📋 |
| `silvia server` background service | 📋 (placeholder command exits 2) |
| Cross-platform model launchers (beyond the Windows `.bat` files) | 📋 |

## Optional: robotics integration

📋 Not started in the agent. The CMD-CTR backend has node, robot and telemetry
registries. A future SILVIA tool category could reach them through the same
permission and approval path. Physical actuation would need its own approval
level beyond the current yes/no.
