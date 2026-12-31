"""Harness-enforced permission system — models cannot bypass this."""
from __future__ import annotations

import logging
import os
import re
from enum import Enum
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

_instance: Optional["PermissionEngine"] = None


def get_permission_engine() -> "PermissionEngine":
    global _instance
    if _instance is None:
        _instance = PermissionEngine()
    return _instance


class PermissionError(Exception):
    """Raised when a requested operation is not permitted."""


class PermissionLevel(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    PROMPT = "prompt"


_DANGEROUS_CMD_PATTERN = re.compile(
    # Recursive deletes in cmd, sh and PowerShell (a prompt-injected worker once
    # sent `Get-ChildItem -Recurse | Remove-Item -Recurse`).
    r"\b((?<!git )rm\s+-r[f]?|rmdir\s+/s|rd\s+/s|format\s+[a-zA-Z]:?|del\s+/[sqf]|mkfs|"
    r"(?:remove-item|ri)\s[^|;&\n]*-r(?:ecurse)?|"
    r"shutdown|reboot|poweroff|halt|:(){ :|:& };:)\b",
    re.IGNORECASE,
)


class PermissionEngine:
    """Single source of permission truth for all tool executions."""

    def __init__(
        self,
        read_roots: list[Path] | None = None,
        write_roots: list[Path] | None = None,
        auto_approve: bool = True,
    ):
        from silvia import config as cfg
        self._read_roots: list[Path] = read_roots or cfg.FS_READ_ROOTS
        self._write_roots: list[Path] = write_roots or cfg.FS_WRITE_ROOTS
        self._auto_approve: bool = auto_approve
        self._audit: list[dict] = []
        # async (tool_name, arguments) -> bool; set by interactive front-ends.
        self._approver = None

    # ── Filesystem ─────────────────────────────────────────────────────────────

    def _resolve_safe(self, path: str | Path) -> Path:
        """Resolve a path, refusing symlink escapes."""
        p = Path(path).resolve()
        # On Windows, resolve() already follows symlinks
        return p

    def check_read(self, path: str | Path) -> None:
        resolved = self._resolve_safe(path)
        if not any(resolved == r or str(resolved).startswith(str(r) + os.sep) for r in self._read_roots):
            roots = "; ".join(str(r) for r in self._read_roots)
            self._deny(f"read {resolved}",
                       f"SILVIA may only read under {roots}. Tell the user; they can allow "
                       "more folders by setting FS_READ_ROOTS.")

    def check_write(self, path: str | Path) -> None:
        resolved = self._resolve_safe(path)
        if not any(resolved == r or str(resolved).startswith(str(r) + os.sep) for r in self._write_roots):
            roots = "; ".join(str(r) for r in self._write_roots)
            self._deny(f"write {resolved}",
                       f"SILVIA may only write under {roots}. Do not save it somewhere else "
                       "instead. Tell the user you can't write there and that they can allow "
                       "that folder by adding it to FS_WRITE_ROOTS.")
        # Protect secrets
        name_lower = resolved.name.lower()
        if name_lower in {".env", "id_rsa", "id_ed25519", "credentials.json"}:
            self._deny(f"write {resolved}", "protected credential file")

    def check_command(self, command: str) -> None:
        if _DANGEROUS_CMD_PATTERN.search(command):
            self._deny(f"command: {command[:80]}", "matched dangerous command pattern")

    def check_path_traversal(self, base: Path, path: str | Path) -> Path:
        """Ensure path doesn't escape base directory."""
        resolved = (base / path).resolve()
        base_resolved = base.resolve()
        if not str(resolved).startswith(str(base_resolved)):
            self._deny(str(path), f"path traversal escape from {base_resolved}")
        return resolved

    def check_tool(self, tool_name: str, arguments: dict) -> None:
        """High-level check for a named tool call."""
        from silvia import config as cfg
        if not self._auto_approve and tool_name in cfg.REQUIRE_APPROVAL_TOOLS:
            self._prompt(tool_name, arguments)

    def set_approver(self, approver) -> None:
        """Attach (or with None, detach) an async ``(tool, args) -> bool`` callback."""
        self._approver = approver

    async def approve_tool(self, tool_name: str, arguments: dict) -> None:
        """Ask the user before running a tool listed in CONFIRM_TOOLS.

        Raises PermissionError if the user declines (or the prompt fails).
        A no-op when no approver is attached or the tool needs no confirmation.
        """
        from silvia import config as cfg
        if self._approver is None or tool_name not in cfg.CONFIRM_TOOLS:
            return
        try:
            ok = bool(await self._approver(tool_name, arguments))
        except Exception as e:  # a broken prompt must fail closed
            log.warning("Approval prompt failed for %s: %s", tool_name, e)
            ok = False
        summary = str(arguments.get("command", arguments))[:80]
        self.record(tool_name, summary, "approved" if ok else "declined", ok)
        from silvia.events import emit
        emit("permission", tool=tool_name, summary=summary, decision="approved" if ok else "declined")
        if not ok:
            raise PermissionError(
                f"The user declined to run {tool_name}: {summary}. "
                "Do not retry it; ask the user how to proceed."
            )

    # ── Audit ──────────────────────────────────────────────────────────────────

    def record(self, tool: str, action: str, result: str, permitted: bool) -> None:
        self._audit.append({"tool": tool, "action": action, "result": result, "permitted": permitted})

    def audit_log(self) -> list[dict]:
        return list(self._audit)

    # ── Internal ───────────────────────────────────────────────────────────────

    def _deny(self, what: str, reason: str) -> None:
        msg = f"Permission denied: {what} — {reason}"
        log.info(msg)  # the caller reports it; refusals are expected
        self.record("permission", what, "denied", False)
        raise PermissionError(msg)

    def _prompt(self, tool: str, arguments: dict) -> None:
        # In auto-approve mode this is a no-op; in interactive mode we'd ask the user.
        pass
