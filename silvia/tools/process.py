"""Process and shell execution tools.

Design notes (patterns adapted from OpenCode's shell tool, MIT, (c) 2025 opencode,
packages/core/src/tool/plugin/shell.ts @ 489521e; reimplemented, not copied):
  * The description names the OS and shell, so a small model doesn't send `ls`
    to cmd.exe, and says when to prefer the dedicated file tools.
  * Output is read incrementally, so a timeout returns what was printed so far.
  * Every result states the exit code; empty output says so explicitly.
  * Timeouts kill the whole process tree (cmd.exe's children too).
  * Background processes write to a log file that process_status can tail.
Output size is bounded by the harness (head + tail, full text saved to disk).
"""
from __future__ import annotations

import asyncio
import locale
import os
import platform
import re
import signal
import subprocess
import time
from pathlib import Path

from silvia.permissions import get_permission_engine

IS_WINDOWS = os.name == "nt"
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600
_HARD_OUTPUT_CAP = 2_000_000  # memory guard only; the harness truncates for the model

_managed_processes: dict[str, asyncio.subprocess.Process] = {}
_background_logs: dict[str, Path] = {}


def shell_name() -> str:
    return "cmd.exe" if IS_WINDOWS else os.environ.get("SHELL", "/bin/sh")


def _decode(data: bytes) -> str:
    """Decode console output: UTF-8 first, then the console's OEM code page on Windows."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in (("oem", "mbcs") if IS_WINDOWS else ()) + (locale.getpreferredencoding(False),):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


async def _spawn(command: str, cwd: str, stdout) -> asyncio.subprocess.Process:
    kwargs = {}
    if IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return await asyncio.create_subprocess_shell(
        command, cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
        stdout=stdout, stderr=asyncio.subprocess.STDOUT, **kwargs,
    )


async def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if IS_WINDOWS:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(proc.pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, OSError):
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
    except asyncio.TimeoutError:
        proc.kill()


# `cd <dir>` alone (a bare `cd` prints the current folder in cmd: still useful).
_BARE_CD = re.compile(r"^\s*(?:(?:cd|chdir|pushd|set-location|sl)\s+[^&|;<>\n]+|popd)\s*$", re.I)


def bare_cd_error(command: str) -> str | None:
    """A command that only changes directory does nothing lasting: each call
    starts a fresh shell. The model once ran `cd ..`, saw exit code 0, believed
    it had moved, and wrote a file in the original folder. Say so instead,
    before the user is asked to approve a no-op."""
    if not _BARE_CD.match(command or ""):
        return None
    return ("Not run: cd has no lasting effect, because every execute_command starts "
            "a fresh shell in working_directory. Use full paths in file tools, or pass "
            "working_directory (or `cd <dir> && <command>` in one call).")


def _format(output: str, rc: int | None, note: str = "") -> str:
    head = f"[exit code {rc}]" if rc is not None else "[still running]"
    body = output.rstrip("\n")
    if not body:
        body = "(no output)"
    return f"{head}{(' ' + note) if note else ''}\n{body}"


async def execute_command(
    command: str,
    working_directory: str = ".",
    timeout: int = DEFAULT_TIMEOUT,
    background: bool = False,
) -> str:
    perm = get_permission_engine()
    perm.check_command(command)
    perm.check_read(working_directory)
    if not Path(working_directory).is_dir():
        raise NotADirectoryError(f"working_directory does not exist: {working_directory}")

    if background:
        from silvia import config as cfg
        log_dir = cfg.BACKGROUND_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"proc_{int(time.time() * 1000)}.log"
        log_file = open(log_path, "wb")
        try:
            proc = await _spawn(command, working_directory, log_file)
        finally:
            log_file.close()  # the child keeps its own handle
        pid = str(proc.pid)
        _managed_processes[pid] = proc
        _background_logs[pid] = log_path
        perm.record("execute_command", command[:80], f"started pid={pid}", True)
        return (f"Started in the background (pid={pid}); output goes to {log_path}. "
                f"Check it later with process_status(pid={pid}); stop it with stop_process. "
                "Don't start it again.")

    try:
        timeout = int(timeout or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(1, min(timeout, MAX_TIMEOUT))

    proc = await _spawn(command, working_directory, asyncio.subprocess.PIPE)
    pid = str(proc.pid)
    _managed_processes[pid] = proc
    chunks: list[bytes] = []
    size = 0

    async def pump() -> None:
        nonlocal size
        assert proc.stdout is not None
        while True:
            block = await proc.stdout.read(65536)
            if not block:
                break
            if size < _HARD_OUTPUT_CAP:
                chunks.append(block)
                size += len(block)
        await proc.wait()

    timed_out = False
    try:
        await asyncio.wait_for(pump(), timeout=timeout)
    except asyncio.TimeoutError:
        timed_out = True
        await _kill_tree(proc)
    except asyncio.CancelledError:
        await _kill_tree(proc)  # never leave an orphan when the caller gives up
        raise
    finally:
        _managed_processes.pop(pid, None)

    output = _decode(b"".join(chunks))
    perm.record("execute_command", command[:80], "timeout" if timed_out else f"rc={proc.returncode}", True)
    if timed_out:
        return _format(output, None,
                       f"Timed out after {timeout}s and was stopped; output so far is below. "
                       "If it legitimately needs longer, rerun with a larger timeout (max "
                       f"{MAX_TIMEOUT}) or background=true.")
    return _format(output, proc.returncode)


async def process_status(pid: int, tail_lines: int = 40) -> str:
    pid_str = str(pid)
    proc = _managed_processes.get(pid_str)
    if proc is None:
        return f"No managed process with pid={pid}"
    state = "running" if proc.returncode is None else f"exited with code {proc.returncode}"
    log = _background_logs.get(pid_str)
    tail = ""
    if log and log.exists():
        lines = _decode(log.read_bytes()).splitlines()
        tail = "\n".join(lines[-tail_lines:]) or "(no output yet)"
        tail = f"\nLast {min(tail_lines, len(lines))} lines of {log}:\n{tail}"
    return f"Process pid={pid} is {state}.{tail}"


async def stop_process(pid: int) -> str:
    pid_str = str(pid)
    proc = _managed_processes.pop(pid_str, None)
    if proc is None:
        return f"No managed process with pid={pid}"
    await _kill_tree(proc)
    return f"Process pid={pid} stopped (exit code {proc.returncode})."


def _command_description() -> str:
    if IS_WINDOWS:
        env = (f"Commands run in cmd.exe on {platform.system()} {platform.release()}: use "
               "Windows commands (dir, type, where, findstr), not ls/cat/grep. For system "
               "and hardware details use PowerShell: powershell -NoProfile -Command \"...\" "
               "(e.g. Get-CimInstance Win32_VideoController). wmic is not available.")
    else:
        env = f"Commands run in {shell_name()} on {platform.system()}."
    return (
        "Run a shell command on this computer and return its exit code and output. "
        f"{env} Use it for anything the file tools can't do: system/hardware info, "
        "git, python, tests, package managers, network checks. To read, list or search "
        "files prefer read_file, list_directory, glob and grep. Commands must not wait "
        "for keyboard input and must not open GUI programs. Quote paths containing "
        f"spaces. Default timeout {DEFAULT_TIMEOUT}s (max {MAX_TIMEOUT}); start servers "
        "and other long-running programs with background=true."
    )


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="execute_command",
        description=_command_description(),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The command line to run"},
                "working_directory": {"type": "string", "default": ".",
                                      "description": "Folder to run in (instead of using cd)"},
                "timeout": {"type": "integer", "default": DEFAULT_TIMEOUT,
                            "description": f"Seconds before the command is stopped (max {MAX_TIMEOUT})"},
                "background": {"type": "boolean", "default": False,
                               "description": "Run without waiting, for servers/watchers"},
            },
            "required": ["command"],
        },
        handler=execute_command,
        requires_permission=True,
        timeout_seconds=MAX_TIMEOUT + 30,  # the tool enforces the per-call timeout itself
        category="process",
        tags=["shell", "exec", "command", "run", "terminal", "system", "hardware"],
    ))
    registry.register(ToolDefinition(
        name="process_status",
        description="Check a background process started by execute_command: running or exited, plus the end of its output.",
        parameters={
            "type": "object",
            "properties": {
                "pid": {"type": "integer", "description": "Process ID"},
                "tail_lines": {"type": "integer", "default": 40, "description": "Output lines to show"},
            },
            "required": ["pid"],
        },
        handler=process_status,
        category="process",
        tags=["process", "status", "pid"],
    ))
    registry.register(ToolDefinition(
        name="stop_process",
        description="Stop a background process started by execute_command (and its child processes).",
        parameters={
            "type": "object",
            "properties": {"pid": {"type": "integer", "description": "Process ID to stop"}},
            "required": ["pid"],
        },
        handler=stop_process,
        category="process",
        tags=["process", "stop", "kill"],
    ))
