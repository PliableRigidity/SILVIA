"""Opening a stored session again.

``load`` takes a session for this process (refused while another SILVIA has
it open), closes a turn left unfinished by a crash as interrupted, and
returns what an interface needs: the timeline to show, the model context,
the settings, and what was left unfinished. It never runs anything.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from silvia.inference.base import ChatMessage

from .history import build_history
from .store import Entry, SessionInfo, SessionStore


@dataclass
class Restored:
    info: SessionInfo
    entries: list[Entry]                 # everything stored, in order
    history: list[ChatMessage]           # the model context to continue with
    interrupted_request: str = ""        # the last request, if it never finished
    unfinished_subagents: list[dict[str, Any]] = field(default_factory=list)
    unfinished_tools: list[dict[str, Any]] = field(default_factory=list)
    other_cwd: str = ""                  # the session's folder, if not the current one

    @property
    def turns(self) -> int:
        return sum(1 for e in self.entries if e.kind == "user")


def load(store: SessionStore, ref: str, *, claim: bool = True) -> Restored:
    from silvia import config as cfg
    info = store.claim(ref) if claim else store.get(ref)
    entries = store.entries(info.id)
    history = build_history(entries, budget_tokens=cfg.SESSION_RESTORE_TOKENS)
    return Restored(
        info=info, entries=entries, history=history,
        interrupted_request=_interrupted_request(entries),
        unfinished_subagents=_unfinished(entries, "subagent", lambda d: d.get("agent_id"), "spawn"),
        unfinished_tools=_unfinished(entries, "tool", tool_key, "call"),
        other_cwd=info.cwd if os.path.normcase(os.path.abspath(info.cwd)) != os.path.normcase(os.getcwd()) else "",
    )


def _interrupted_request(entries: list[Entry]) -> str:
    """The text of the last request if its turn ended interrupted."""
    last_user, status = None, None
    for e in entries:
        if e.kind == "user":
            last_user, status = e, None
        elif e.kind == "turn_end":
            status = e.data.get("status")
    return last_user.text if last_user is not None and status == "interrupted" else ""


def tool_key(d: dict[str, Any]) -> tuple[str, str]:
    """Tool call ids repeat across turns and between agents; pair a call with
    its result by agent and id, in order."""
    return (d.get("source", "main"), d.get("id", ""))


def _unfinished(entries: list[Entry], kind: str, key, start_phase: str) -> list[dict[str, Any]]:
    started: dict[Any, Entry] = {}
    for e in entries:
        if e.kind != kind:
            continue
        k = key(e.data)
        if e.data.get("phase") == start_phase:
            started[k] = e
        else:
            started.pop(k, None)
    return [{**e.data, "text": e.text, "seq": e.seq} for e in started.values()]
