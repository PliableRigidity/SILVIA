"""Process and shell execution tools."""
from __future__ import annotations

import asyncio
import os
import signal
from dataclasses import dataclass
from typing import Optional

from silvia.permissions import get_permission_engine

_managed_processes: dict[str, asyncio.subprocess.Process] = {}


async def execute_command(
    command: str,
    working_directory: str = ".",
    timeout: int = 30,
    background: bool = False,
) -> str:
    perm = get_permission_engine()
    perm.check_command(command)
    perm.check_read(working_directory)

    from silvia import config as cfg
    max_out = cfg.COMMAND_OUTPUT_LIMIT

    if background:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=working_directory,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        pid_str = str(proc.pid)
        _managed_processes[pid_str] = proc
        perm.record("execute_command", command[:80], f"started pid={proc.pid}", True)
        return f"Started background process (pid={proc.pid}). Use process_status({proc.pid}) to check."

    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=working_directory,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        pid_str = str(proc.pid)
        _managed_processes[pid_str] = proc

        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            _managed_processes.pop(pid_str, None)
            raise TimeoutError(f"Command timed out after {timeout}s: {command[:60]}")

        _managed_processes.pop(pid_str, None)
        output = stdout.decode("utf-8", errors="replace")
        if len(output) > max_out:
            output = output[:max_out] + f"\n... (truncated, {len(output)} total chars)"

        rc = proc.returncode
        perm.record("execute_command", command[:80], f"rc={rc}", True)
        prefix = "" if rc == 0 else f"[exit code {rc}]\n"
        return prefix + output

    except TimeoutError:
        raise
    except Exception as e:
        raise RuntimeError(f"Command execution failed: {e}") from e


async def process_status(pid: int) -> str:
    pid_str = str(pid)
    proc = _managed_processes.get(pid_str)
    if proc is None:
        return f"No managed process with pid={pid}"
    if proc.returncode is None:
        return f"Process pid={pid} is running."
    return f"Process pid={pid} has exited with code {proc.returncode}."


async def stop_process(pid: int) -> str:
    pid_str = str(pid)
    proc = _managed_processes.pop(pid_str, None)
    if proc is None:
        return f"No managed process with pid={pid}"
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except asyncio.TimeoutError:
        proc.kill()
    return f"Process pid={pid} stopped."


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="execute_command",
        description=(
            "Execute a shell command. Returns stdout+stderr. "
            "Set background=true for long-running processes."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute"},
                "working_directory": {"type": "string", "default": ".", "description": "Working directory"},
                "timeout": {"type": "integer", "default": 30, "description": "Max seconds"},
                "background": {"type": "boolean", "default": False, "description": "Run in background"},
            },
            "required": ["command"],
        },
        handler=execute_command,
        requires_permission=True,
        timeout_seconds=60,
        category="process",
        tags=["shell", "exec", "command", "run"],
    ))
    registry.register(ToolDefinition(
        name="process_status",
        description="Check status of a background process started by execute_command.",
        parameters={
            "type": "object",
            "properties": {"pid": {"type": "integer", "description": "Process ID"}},
            "required": ["pid"],
        },
        handler=process_status,
        category="process",
        tags=["process", "status", "pid"],
    ))
    registry.register(ToolDefinition(
        name="stop_process",
        description="Stop a background process started by execute_command.",
        parameters={
            "type": "object",
            "properties": {"pid": {"type": "integer", "description": "Process ID to stop"}},
            "required": ["pid"],
        },
        handler=stop_process,
        category="process",
        tags=["process", "stop", "kill"],
    ))
