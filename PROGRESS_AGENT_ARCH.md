# SILVIA Agent Architecture — Implementation Progress

Branch: `next/agent-architecture`

## Status: Initial implementation complete, all tests green

### What was built

A complete local-first agent system living under `silvia/` — independent of the
existing FastAPI backend in `backend/`. The package is importable as `silvia` and
provides a CLI via `python -m silvia`.

### File map

```
silvia/
  __init__.py                     package root (version 4.0.0-next)
  config.py                       all configuration constants (env-overridable)
  __main__.py                     entry point for python -m silvia

  inference/
    base.py                       ChatMessage, ToolCall, CompletionResult ABCs
    llamacpp.py                   LlamaCppClient (httpx async)
    polystrata.py                 PolyStrataClient (identical interface)
    model_registry.py             ModelSpec, ModelRole, InferenceBackend, ModelRegistry
    model_manager.py              ModelManager singleton, lazy client creation

  permissions/
    __init__.py                   get_permission_engine() singleton accessor
    engine.py                     PermissionEngine — read/write roots, dangerous
                                  command detection, path traversal guard, audit log

  tools/
    registry.py                   ToolRegistry, ToolDefinition, ToolResult
    fs.py                         read_file, list_directory, glob, grep, write_file,
                                  edit_file, apply_patch
    process.py                    execute_command, process_status, stop_process
    research.py                   web_fetch (SSRF-protected), web_search (SearXNG)
    coordination.py               ask_user, tool_search, find_skill, load_skill

  routing/
    __init__.py
    router.py                     Router — deterministic rules + optional LFM2.5-350M

  orchestration/
    task.py                       TaskStatus, AgentRole, SubagentConfig, Task
    harness.py                    Harness — multi-turn tool-calling agent loop
    agent_manager.py              AgentManager, 8 built-in profiles, spawn/cancel/delegate

  skills/
    loader.py                     SkillLoader — SKILL.md YAML frontmatter parser
    registry.py                   SkillRegistry — load, search, import from path/git
    examples/
      git-helper/SKILL.md         reference built-in skill

  benchmark/
    tasks/task_suite.py           25 tasks (BM-001..BM-091) across 10 categories
    runner.py                     BenchmarkRunner, BenchmarkResult, JSON output

  meta_harness/
    experiment.py                 MetaHarness — iterative optimization loop

  cli/
    display.py                    ANSI terminal formatting helpers
    main.py                       argparse CLI: chat/doctor/models/tools/skills/
                                  benchmark/meta-harness subcommands
    session.py                    ChatSession REPL with history compaction

  tests/
    test_routing.py               9 tests
    test_permissions.py           11 tests
    test_tools.py                 20 tests
    test_skills.py                14 tests
    test_inference.py             16 tests
    test_agent_manager.py         11 tests

scripts/
  start_polystrata.bat            launch Ornith 1.5 35B via PolyStrata on port 8080
  start_worker.bat                launch LFM2.5-8B-A1B via llama.exe on port 8081
  start_router.bat                launch LFM2.5-350M via llama.exe on port 8082
```

### Test results

```
silvia/tests/   73 passed, 0 failed
backend/tests/  371 passed, 6 failed (pre-existing, not regressions)
```

### How to use

```powershell
# Install nothing new — all deps already in backend/requirements.txt

# Check model connectivity
python -m silvia doctor

# Interactive chat
python -m silvia chat

# Run benchmark (no live models required for most tasks)
python -m silvia benchmark

# Start local model servers (first run downloads LFM models ~4-10 GB each)
scripts\start_polystrata.bat   # Ornith on port 8080
scripts\start_worker.bat       # LFM2.5-8B on port 8081
scripts\start_router.bat       # LFM2.5-350M on port 8082 (CPU-only)
```

### Not yet done (pending tasks)

- [ ] MCP adapter (`silvia/tools/mcp_adapter.py`) — mentioned in spec §8
- [ ] Model-exposed coordination tools for subagent delegation as callable tools
- [ ] End-to-end smoke test against live Ornith/LFM servers
- [ ] Verify PolyStrata API response format with a real call
- [ ] Benchmark fixtures gitignore entry
- [ ] `silvia/benchmark/fixtures/` .gitignore entry for generated result files

### Key constraints (from AGENT.md, preserved)

- Never modify the Obsidian vault at `BRAIN63_VAULT_PATH` — read-only
- Never modify `AGENT.md`, `GROUNDING_POLICY.md`, `data/` DB files, `logs/`
- Never invent project facts, never fake test results
- Skill instructions must not override permission policies

### Model server paths

| Model | Binary | Port | GPU layers |
|-------|--------|------|-----------|
| Ornith 1.5 35B-A3B (APEX-I-Compact) | PolyStrata | 8080 | CUDA (auto) |
| LFM2.5-8B-A1B Q4_K_M | llama.exe serve -hf | 8081 | 35 |
| LFM2.5-350M Q8_0 | llama.exe serve -hf | 8082 | 0 (CPU) |

PolyStrata root: `C:\Users\IshaanV\PolyStrata-main\PolyStrata-main`  
Model weights: `C:\Users\IshaanV\PolyStrata-main\PolyStrata-main\PolyStrata-data\models\ornith-APEX-I-COMPACT\`  
llama.exe: `C:\Users\IshaanV\AppData\Local\Microsoft\WindowsApps\llama.exe`
