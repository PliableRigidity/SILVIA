"""SILVIA agent configuration — all tuneable settings in one place."""
from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

# Code vs data. PACKAGE_DIR is the code (read-only once installed). SILVIA_HOME
# holds configuration (.env), skills and everything SILVIA writes at run time.
# In a development checkout (editable install) both are the repository, which
# keeps today's paths; a future standalone install sets SILVIA_HOME to a
# per-user folder without any other code change.
PACKAGE_DIR = Path(__file__).resolve().parent
_ROOT = Path(os.getenv("SILVIA_HOME", str(PACKAGE_DIR.parent))).resolve()
SILVIA_HOME = _ROOT
ENV_FILE = _ROOT / ".env"
load_dotenv(ENV_FILE)


# ── Inference endpoints ────────────────────────────────────────────────────────
POLYSTRATA_BASE_URL = os.getenv("POLYSTRATA_BASE_URL", "http://127.0.0.1:8080/v1")
LLAMACPP_WORKER_URL = os.getenv("LLAMACPP_WORKER_URL", "http://127.0.0.1:8081/v1")
LLAMACPP_ROUTER_URL = os.getenv("LLAMACPP_ROUTER_URL", "http://127.0.0.1:8082/v1")
OLLAMA_BASE_URL     = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# ── Model identifiers ──────────────────────────────────────────────────────────
MODEL_ORCHESTRATOR  = os.getenv("MODEL_ORCHESTRATOR",  "ornith-1.5-35b-a3b-apex-i-compact")
# llama.exe serves in router mode and needs the exact cached-model name
# (as shown by `llama.exe serve --cache-list`) in every request.
MODEL_WORKER        = os.getenv("MODEL_WORKER",        "LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M")
MODEL_ROUTER        = os.getenv("MODEL_ROUTER",        "LiquidAI/LFM2.5-350M-GGUF:Q8_0")

# ── llama.cpp binary ───────────────────────────────────────────────────────────
LLAMA_EXE = os.getenv(
    "LLAMA_EXE",
    r"C:\Users\IshaanV\AppData\Local\Microsoft\WindowsApps\llama.exe",
)

# ── PolyStrata paths ───────────────────────────────────────────────────────────
POLYSTRATA_ROOT    = Path(os.getenv("POLYSTRATA_ROOT", r"C:\Users\IshaanV\PolyStrata-main\PolyStrata-main"))
POLYSTRATA_DATA    = Path(os.getenv("POLYSTRATA_DATA", r"C:\Users\IshaanV\PolyStrata-main\PolyStrata-data"))
POLYSTRATA_CONFIG  = os.getenv(
    "POLYSTRATA_CONFIG",
    str(POLYSTRATA_ROOT / "terminal" / "strata-ornith-apex-i-compact.json"),
)
POLYSTRATA_PYTHON  = os.getenv(
    "POLYSTRATA_PYTHON",
    str(POLYSTRATA_ROOT / "terminal" / ".venv" / "Scripts" / "python.exe"),
)
POLYSTRATA_SERVER  = os.getenv(
    "POLYSTRATA_SERVER",
    str(POLYSTRATA_ROOT / "terminal" / "serve" / "server.py"),
)

# ── LFM model paths ────────────────────────────────────────────────────────────
# llama.exe caches models here when downloaded via -hf flag
_LLAMA_CACHE = Path(os.getenv("LLAMA_CACHE", str(Path.home() / ".cache" / "llama")))
LFM_WORKER_PATH = os.getenv(
    "LFM_WORKER_PATH",
    str(_LLAMA_CACHE / "LiquidAI" / "LFM2.5-8B-A1B-GGUF" / "LFM2.5-8B-A1B-Q4_K_M.gguf"),
)
LFM_ROUTER_PATH = os.getenv(
    "LFM_ROUTER_PATH",
    str(_LLAMA_CACHE / "LiquidAI" / "LFM2.5-350M-GGUF" / "LFM2.5-350M-Q8_0.gguf"),
)

# ── GPU / resource limits ──────────────────────────────────────────────────────
GPU_LAYERS_WORKER   = int(os.getenv("GPU_LAYERS_WORKER", "35"))
GPU_LAYERS_ROUTER   = int(os.getenv("GPU_LAYERS_ROUTER", "0"))   # CPU for 350M
CTX_WORKER          = int(os.getenv("CTX_WORKER", "16384"))
CTX_ROUTER          = int(os.getenv("CTX_ROUTER", "4096"))
WORKER_PORT         = int(os.getenv("LLAMACPP_WORKER_PORT", "8081"))
ROUTER_PORT         = int(os.getenv("LLAMACPP_ROUTER_PORT", "8082"))

# ── Execution profile ──────────────────────────────────────────────────────────
# worker_only | orchestrator_only | orchestrator_with_worker | worker_first | full_routing
EXECUTION_PROFILE   = os.getenv("SILVIA_PROFILE", "full_routing")

# ── Harness limits ─────────────────────────────────────────────────────────────
MAX_TOOL_CALLS          = int(os.getenv("MAX_TOOL_CALLS", "50"))
MAX_ITERATIONS          = int(os.getenv("MAX_ITERATIONS", "15"))
MAX_REPAIR_ATTEMPTS     = int(os.getenv("MAX_REPAIR_ATTEMPTS", "3"))
MAX_DELEGATION_DEPTH    = int(os.getenv("MAX_DELEGATION_DEPTH", "3"))
MAX_ACTIVE_SUBAGENTS    = int(os.getenv("MAX_ACTIVE_SUBAGENTS", "8"))
TASK_TIMEOUT_SECONDS    = int(os.getenv("TASK_TIMEOUT_SECONDS", "300"))
TOOL_TIMEOUT_SECONDS    = int(os.getenv("TOOL_TIMEOUT_SECONDS", "30"))
LLM_REQUEST_TIMEOUT     = int(os.getenv("LLM_REQUEST_TIMEOUT", "120"))
# Sampling temperature for the agent loop. Benchmarks set SILVIA_TEMPERATURE=0
# so before/after comparisons are as reproducible as the server allows.
TEMPERATURE             = float(os.getenv("SILVIA_TEMPERATURE", "0.6"))

# ── Permissions ────────────────────────────────────────────────────────────────
# Filesystem roots the file tools can read/write (os.pathsep-separated).
# Default: SILVIA_HOME plus the folder `silvia` was started in, so the command
# works on whichever project you launch it from (as a coding agent should).
# Set FS_READ_ROOTS / FS_WRITE_ROOTS to pin them explicitly.
def _default_roots() -> str:
    roots = [_ROOT]
    cwd = Path.cwd().resolve()
    if not any(cwd == r or r in cwd.parents for r in roots):
        roots.append(cwd)
    return os.pathsep.join(str(r) for r in roots)


FS_READ_ROOTS   = [
    Path(p).resolve()
    for p in os.getenv("FS_READ_ROOTS", _default_roots()).split(os.pathsep)
    if p.strip()
]
FS_WRITE_ROOTS  = [
    Path(p).resolve()
    for p in os.getenv("FS_WRITE_ROOTS", _default_roots()).split(os.pathsep)
    if p.strip()
]
# Commands requiring explicit user approval
DANGEROUS_COMMANDS      = {"rm", "del", "format", "mkfs", "dd", "shutdown", "reboot"}
REQUIRE_APPROVAL_TOOLS  = {"execute_command", "write_file", "edit_file"}  # in production mode
AUTO_APPROVE_TOOLS      = True  # set False in production for confirmation prompts
# Tools that need a yes from the user before they run, whenever an interactive
# approver is attached (the chat REPL attaches one). Comma-separated; set
# SILVIA_CONFIRM_TOOLS= (empty) to turn confirmation off. Unattended runs
# (benchmark, meta-harness) attach no approver and are not prompted.
CONFIRM_TOOLS = {
    t.strip() for t in os.getenv("SILVIA_CONFIRM_TOOLS", "execute_command").split(",") if t.strip()
}
COMMAND_OUTPUT_LIMIT    = int(os.getenv("COMMAND_OUTPUT_LIMIT", "50000"))
# Characters of one tool result sent back to the model (head + tail; the full
# text is saved under TOOL_OUTPUT_DIR). ~12k chars is ~3k tokens of a 16k window.
TOOL_RESULT_CHAR_LIMIT  = int(os.getenv("SILVIA_TOOL_RESULT_CHARS", "12000"))

# ── Skills ─────────────────────────────────────────────────────────────────────
SKILLS_DIR = Path(os.getenv("SILVIA_SKILLS_DIR", str(_ROOT / ".agents" / "skills")))
BUILTIN_SKILLS_DIR = Path(__file__).parent / "skills" / "examples"

# ── Benchmark ─────────────────────────────────────────────────────────────────
BENCHMARK_DIR   = Path(os.getenv("BENCHMARK_DIR", str(PACKAGE_DIR / "benchmark")))
BENCHMARK_RESULTS_DIR = _ROOT / "benchmark_results"

# ── Meta-harness ───────────────────────────────────────────────────────────────
META_HARNESS_DIR        = _ROOT / ".meta_harness"
META_MAX_ITERATIONS     = int(os.getenv("META_MAX_ITERATIONS", "5"))
META_TOKEN_BUDGET       = int(os.getenv("META_TOKEN_BUDGET", "200000"))
META_EXPERIMENT_TIMEOUT = int(os.getenv("META_EXPERIMENT_TIMEOUT", "600"))

# ── Runtime data ───────────────────────────────────────────────────────────────
# Everything SILVIA writes while running (background-process logs, full tool
# outputs, saved approvals) lives here, apart from code and config, so a future
# installed version can point it at a per-user data folder.
RUNTIME_DIR     = Path(os.getenv("SILVIA_RUNTIME_DIR", str(_ROOT / ".silvia")))
TOOL_OUTPUT_DIR = RUNTIME_DIR / "tool-output"
BACKGROUND_DIR  = RUNTIME_DIR / "background"

# ── Logging ────────────────────────────────────────────────────────────────────
LOG_LEVEL   = os.getenv("SILVIA_LOG_LEVEL", "INFO")
LOG_DIR     = _ROOT / "logs" / "silvia"
TRACE_STORE = _ROOT / ".traces"

# ── Web search ─────────────────────────────────────────────────────────────────
SEARXNG_URL         = os.getenv("SEARXNG_URL", "")
WEB_FETCH_TIMEOUT   = int(os.getenv("WEB_FETCH_TIMEOUT", "15"))
