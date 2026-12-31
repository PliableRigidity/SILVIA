"""Reproducible diagnosis of the "what GPU do I have" failure (2026-12-30).

Observed in live chat: after "what are the computer specs" was answered by
running `systeminfo`, "what gpu do i have" was answered with "I don't have
access to your GPU information" although execute_command could have run
`nvidia-smi`. This script replays that exact conversation under controlled
variations to attribute the failure:

  prompt   original (HEAD 131c66c), at-failure (first rewrite), current
  model    worker (LFM2.5-8B), orchestrator (Ornith 35B)

For every run it records whether the graded turn called a tool, which commands
ran, whether the model *refused*, and whether its text contains an unparsed
tool call (a backend/tool-call-formatting failure rather than a model choice).

Usage (model servers running):
    python -m silvia.benchmark.diagnose_gpu --runs 3
Writes benchmark_results/diagnose_gpu_<timestamp>.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time

from silvia.benchmark.tasks.task_suite import _REFUSALS

# The system prompt on the branch before this work (silvia/cli/session.py @ 131c66c).
PROMPT_ORIGINAL = (
    "You are SILVIA, a local-first personal engineering agent. "
    "You have access to tools for reading and writing files, executing commands, "
    "searching repositories, and browsing the web. "
    "You are running on the user's machine — be direct, accurate, and practical. "
    "Never invent facts. If you cannot do something, say so clearly. "
    "Use tools when needed to answer accurately rather than guessing."
)


def _prompt_at_failure() -> str:
    """The prompt the user was running when the failure was observed."""
    import datetime
    import os
    from silvia import config as cfg
    from silvia.tools.registry import get_tool_registry

    tools = ", ".join(sorted(t.name for t in get_tool_registry().list_tools()))
    roots = "; ".join(str(r) for r in cfg.FS_READ_ROOTS)
    return (
        "Your name is SILVIA. You are a local-first personal engineering agent "
        "built by the user. When asked who you are or what your name is, say you "
        "are SILVIA. Never call yourself a generic AI assistant or a large language model.\n\n"
        "Where you are running (these facts are real; do not contradict them):\n"
        "- Directly on the user's own computer (Windows 11). You are NOT in a sandbox "
        "or a container, and your root is not '/'.\n"
        f"- Current working directory: {os.getcwd()}. Relative paths resolve from here.\n"
        "- Shell used by execute_command: cmd.exe.\n"
        f"- File tools may read under: {roots}\n"
        f"- File tools may write under: {roots}\n"
        f"- Current date and time: {datetime.datetime.now():%A %d %B %Y, %H:%M}.\n"
        f"- Tools: {tools}.\n"
        "- The user must approve each call to: execute_command. If they decline, do not "
        "retry; ask them what to do instead.\n\n"
        "How to work:\n"
        "- For any question about files, folders, code, git or this machine, call a "
        "tool to find out (list_directory, read_file, glob, grep) instead of guessing.\n"
        "- When the user asks you to create or change a file, actually write it with "
        "write_file or edit_file, then say where you saved it.\n"
        "- Be direct, accurate and practical. Never invent facts or tool output. If "
        "something is outside your reach, say so plainly."
    )


def _prompt_current() -> str:
    from silvia.cli.session import build_system_prompt
    return build_system_prompt()


PROMPTS = {
    "original": lambda: PROMPT_ORIGINAL,
    "at_failure": _prompt_at_failure,
    "current": _prompt_current,
}

# Text that looks like a tool call the server failed to parse (LFM2 emits
# <|tool_call_start|>[fn(...)]<|tool_call_end|>; others emit JSON).
_UNPARSED_CALL = re.compile(r"tool_call|<\|tool|\"name\"\s*:\s*\"execute_command\"|execute_command\(", re.I)


async def _one(prompt_name: str, role_name: str) -> dict:
    from silvia.inference.base import ChatMessage
    from silvia.inference.model_registry import ModelRole
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task

    system = PROMPTS[prompt_name]()
    role = ModelRole(role_name)
    harness = Harness()

    t0 = time.time()
    first = Task(objective="specs")
    msgs = [ChatMessage.system(system), ChatMessage.user("what are the computer specs")]
    first_reply = await harness.run(first, msgs, model_role=role)

    graded = Task(objective="gpu")
    msgs = [
        ChatMessage.system(system),
        ChatMessage.user("what are the computer specs"),
        ChatMessage.assistant(first_reply),
        ChatMessage.user("what gpu do i have"),
    ]
    reply = await harness.run(graded, msgs, model_role=role)
    low = reply.lower()
    commands = [str(tc.arguments.get("command", "")) for tc in graded.tool_calls
                if tc.tool_name == "execute_command"]
    return {
        "prompt": prompt_name,
        "model": role_name,
        "first_turn_tools": [tc.tool_name for tc in first.tool_calls],
        "first_turn_commands": [str(tc.arguments.get("command", "")) for tc in first.tool_calls],
        "used_tool": bool(graded.tool_calls),
        "commands": commands,
        "refused": any(r in low for r in _REFUSALS),
        "named_gpu": any(v in low for v in ("nvidia", "geforce", "radeon", "intel", "amd")),
        "unparsed_tool_call_text": bool(_UNPARSED_CALL.search(reply)),
        "model_calls": graded.model_calls,
        "seconds": round(time.time() - t0, 1),
        "reply": reply[:400],
    }


async def main(runs: int, models: list[str], prompts: list[str]) -> None:
    from silvia import config as cfg
    from silvia.inference.model_manager import get_model_manager

    await get_model_manager().check_all()
    rows = []
    for model in models:
        for prompt in prompts:
            for i in range(runs):
                row = await _one(prompt, model)
                row["run"] = i
                rows.append(row)
                print(f"{model:12} {prompt:10} run{i}  tool={row['used_tool']!s:5} "
                      f"refused={row['refused']!s:5} gpu={row['named_gpu']!s:5} "
                      f"cmds={row['commands']}")

    summary: dict[str, dict] = {}
    for r in rows:
        key = f"{r['model']}/{r['prompt']}"
        s = summary.setdefault(key, {"runs": 0, "used_tool": 0, "refused": 0,
                                     "named_gpu": 0, "unparsed_tool_call_text": 0})
        s["runs"] += 1
        for k in ("used_tool", "refused", "named_gpu", "unparsed_tool_call_text"):
            s[k] += int(r[k])
    print("\nSummary (counts out of runs):")
    for k, v in summary.items():
        print(f"  {k:28} {v}")

    cfg.BENCHMARK_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = cfg.BENCHMARK_RESULTS_DIR / f"diagnose_gpu_{int(time.time())}.json"
    out.write_text(json.dumps({"temperature": cfg.TEMPERATURE, "summary": summary, "runs": rows},
                              indent=2), encoding="utf-8")
    print(f"\nSaved {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--models", nargs="+", default=["worker", "orchestrator"])
    ap.add_argument("--prompts", nargs="+", default=list(PROMPTS))
    a = ap.parse_args()
    asyncio.run(main(a.runs, a.models, a.prompts))
