"""Facts about the session that every agent's system prompt states.

The main agent (cli/session.py build_system_prompt) and subagents
(orchestration/agent_manager.py) share this block, so a subagent knows the
working directory, shell, file roots and date instead of guessing them.
"""
from __future__ import annotations

import datetime
import os
import platform


def computer() -> str:
    """'Windows 11' / 'Linux 6.6...': the OS the commands run on."""
    return f"{platform.system()} {platform.release()}"


def session_facts(*, include_computer: bool = False) -> str:
    """The 'Session facts:' block, ending in a newline.

    Only the date is included (not the time): a prompt that changes every
    minute defeats llama.cpp's prompt-prefix cache.
    """
    from silvia import config as cfg

    shell = "cmd.exe" if os.name == "nt" else "/bin/sh"
    now = datetime.datetime.now().astimezone()
    read_roots = "; ".join(str(r) for r in cfg.FS_READ_ROOTS)
    write_roots = "; ".join(str(r) for r in cfg.FS_WRITE_ROOTS)
    lines = ["Session facts:"]
    if include_computer:
        lines.append(f"- Computer: the user's own {computer()} PC (not a sandbox or container)")
    lines += [
        f"- Working directory: {os.getcwd()} (relative paths start here)",
        f"- Shell for execute_command: {shell}",
        f"- File tools can read under {read_roots} and write under {write_roots}",
        f"- Today: {now.strftime('%A %d %B %Y')} ({now.strftime('%Z')})",
    ]
    return "\n".join(lines) + "\n"
