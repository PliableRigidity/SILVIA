"""Writes one conversation to the session store while it happens.

The Conversation calls the recorder at the points it already has (a request
arrives, a reply is ready, a turn fails or is interrupted, the history is
cleared or compacted, a setting changes). Everything in between (tool calls
and results, subagents, routing, notices) comes from the event bus, so the
harness needs no changes. Each item is committed as it happens: a crash
loses at most the reply that was still being written.

The session row is created on the first request, so opening SILVIA and
leaving again leaves nothing behind.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from silvia.events import Event, get_event_bus

from . import redact
from .history import message_to_dict
from .store import SessionInfo, SessionStore

log = logging.getLogger(__name__)

HISTORY_TOOL_CHARS = 600    # what the model keeps of old tool output (see Conversation)


class SessionRecorder:
    def __init__(self, store: SessionStore, *, cwd: str | None = None,
                 session: SessionInfo | None = None, tool_chars: int | None = None) -> None:
        from silvia import config as cfg
        self.store = store
        self.cwd = cwd or os.getcwd()
        self.info: SessionInfo | None = session
        self.tool_chars = cfg.SESSION_TOOL_CHARS if tool_chars is None else tool_chars
        self._settings: dict[str, Any] = {}
        self._unsubscribe = None
        self._text = ""            # main-agent text of the current model call
        self._model = ""           # model of the current main call
        self.failed = False        # the store stopped working; recording is off

    # ── Lifetime ──────────────────────────────────────────────────────────────

    @property
    def id(self) -> str | None:
        return self.info.id if self.info else None

    def attach(self) -> "SessionRecorder":
        if self._unsubscribe is None:
            self._unsubscribe = get_event_bus().subscribe(self.on_event)
        return self

    def detach(self) -> None:
        """Stop listening, keep the session open in this process."""
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None

    def close(self) -> None:
        self.detach()
        if self.info:
            self._safe(self.store.release, self.info.id)

    def _safe(self, fn, *a, **kw):
        """A storage failure is logged and switches recording off; it never
        breaks the conversation."""
        if self.failed:
            return None
        try:
            return fn(*a, **kw)
        except Exception:
            log.exception("session store write failed; recording stopped for this session")
            self.failed = True
            return None

    def _ensure(self) -> bool:
        if self.info is None and not self.failed:
            self.info = self._safe(self.store.create, cwd=self.cwd,
                                   model_override=self._settings.get("model_override"),
                                   route_mode=self._settings.get("route_mode", "auto"))
        return self.info is not None

    def _add(self, kind: str, text: str = "", data: dict[str, Any] | None = None) -> None:
        if self.info is not None:
            self._safe(self.store.append, self.info.id, kind, text, data)

    # ── Called by the Conversation ────────────────────────────────────────────

    def setting(self, **fields: Any) -> None:
        """model_override / route_mode changed."""
        self._settings.update(fields)
        if self.info is not None:
            self._safe(self.store.update, self.info.id, **fields)
            self._add("marker", "", {"action": "setting", **fields})

    def user(self, text: str) -> None:
        if self._ensure():
            self._text = ""
            self._add("user", redact.redact(text))

    def assistant(self, text: str, *, who: str, exchange: list | None = None) -> None:
        """The turn finished: its tool exchange (what the model keeps) and the reply."""
        for m in exchange or []:
            d = message_to_dict(m)
            d["content"] = redact.clean(d["content"], HISTORY_TOOL_CHARS if m.tool_call_id else None)
            if d.get("tool_calls"):
                for tc in d["tool_calls"]:
                    tc["arguments"] = redact.clean_value(tc["arguments"])
            self._add("message", "", d)
        model = "" if who == "local" else self._model
        self._add("assistant", redact.redact(text), {"who": who, "model": model})
        self._add("turn_end", "", {"status": "ok"})
        if self.info is not None and who != "local":
            self._safe(self.store.update, self.info.id, last_role=who, last_model=model or None)

    def interrupted(self, reason: str = "cancelled") -> None:
        partial = self._text.strip()
        data: dict[str, Any] = {"status": "interrupted", "reason": reason}
        if partial:
            data["partial"] = redact.clean(partial, 20000)
        self._add("turn_end", "", data)

    def failed_turn(self, error: str) -> None:
        self._add("turn_end", "", {"status": "error", "error": redact.clean(error, 2000)})

    def marker(self, action: str, **data: Any) -> None:
        self._add("marker", "", {"action": action, **data})

    def resumed(self) -> None:
        self._add("resumed", "", {"pid": os.getpid(), "cwd": os.getcwd()})

    # ── From the event bus ────────────────────────────────────────────────────

    def on_event(self, ev: Event) -> None:  # noqa: C901 - one branch per event kind
        if self.info is None or self.failed:
            return
        d, k, main = ev.data, ev.kind, ev.source == "main"
        if k == "model_call":
            if main:
                self._text, self._model = "", d.get("model", "") or self._model
        elif k == "token":
            if main and not d.get("reasoning"):
                self._text += d.get("text", "")
        elif k == "model_result":
            if main and d.get("tool_calls") and self._text.strip():
                # Text the model wrote before calling tools (not part of the reply).
                self._add("text", redact.redact(self._text.strip()))
            if main and d.get("tool_calls"):
                self._text = ""
        elif k == "route":
            if main:
                self._add("route", "", dict(d))
        elif k == "tool_call":
            self._add("tool", "", {"phase": "call", "id": d.get("id", ""), "name": d.get("name", ""),
                                   "arguments": redact.clean_value(dict(d.get("arguments") or {})),
                                   "source": ev.source})
        elif k == "tool_result":
            text = redact.clean(d.get("text", ""), self.tool_chars) if self.tool_chars > 0 else ""
            self._add("tool", text, {"phase": "result", "id": d.get("id", ""), "name": d.get("name", ""),
                                     "ok": bool(d.get("ok")), "error": redact.clean(d.get("error", ""), 2000),
                                     "duration_ms": int(d.get("duration_ms") or 0),
                                     "invalid": bool(d.get("invalid")), "source": ev.source,
                                     "stored_chars": len(text), "chars": len(d.get("text", "") or "")})
        elif k == "subagent_spawn":
            self._add("subagent", redact.redact(d.get("objective", "")),
                      {"phase": "spawn", "agent_id": d.get("agent_id"), "profile": d.get("profile"),
                       "parent": d.get("parent", "main")})
        elif k == "subagent_result":
            self._add("subagent", redact.clean(d.get("preview", ""), 2000),
                      {"phase": "result", "agent_id": d.get("agent_id"), "state": d.get("state"),
                       "tool_calls": d.get("tool_calls", 0)})
        elif k == "subagent_status" and d.get("status") == "cancelled":
            self._add("subagent", "", {"phase": "result", "agent_id": d.get("agent_id"),
                                       "state": "cancelled", "tool_calls": 0})
        elif k in ("notice", "escalation", "fallback", "permission"):
            self._add("notice", "", {"kind": k, **{x: redact.clean(v, 500) if isinstance(v, str) else v
                                                   for x, v in d.items()}})
