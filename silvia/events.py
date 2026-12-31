"""Structured runtime events: what the agent is doing, for any presentation layer.

The harness, the subagent manager and the permission engine publish events
here; interfaces (the TUI, logs, tests) subscribe. Publishing never depends
on a subscriber: with none, ``emit`` is a cheap no-op, so the core runs the
same with or without an interface.

Each event carries ``source``: "main" for the user's own turn, or a subagent
id. It comes from a context variable, so events from a subagent's harness are
tagged without the harness knowing it is one.

Event kinds and their data (all JSON-friendly):
  route             category, role, reason, method ("rules" | "llm" | "forced")
  turn_start        objective, role
  turn_end          status ("completed" | "failed" | "cancelled"), model_calls, tool_calls
  model_call        role, model, iteration, context_limit, streaming
  token             text                      (only when the harness streams)
  model_result      role, prompt_tokens, completion_tokens, finish_reason, latency_ms, tool_calls
  tool_call         id, name, arguments
  tool_result       id, name, ok, text, error, duration_ms, invalid
  escalation        from_role, to_role, reason
  fallback          from_role, to_role, error
  notice            text, level ("info" | "warning")
  subagent_spawn    agent_id, profile, objective, parent
  subagent_status   agent_id, status            ("running" | "completed" | "failed" | "cancelled")
  subagent_result   agent_id, state, tool_calls, preview
  permission        tool, summary, decision   ("approved" | "declined")
"""
from __future__ import annotations

import contextvars
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger(__name__)

current_source: contextvars.ContextVar[str] = contextvars.ContextVar("silvia_event_source", default="main")


@dataclass
class Event:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)
    source: str = "main"
    ts: float = field(default_factory=time.time)


Subscriber = Callable[[Event], None]


class EventBus:
    def __init__(self) -> None:
        self._subs: list[Subscriber] = []

    def subscribe(self, fn: Subscriber) -> Callable[[], None]:
        """Add a subscriber; returns a function that removes it."""
        self._subs.append(fn)

        def unsubscribe() -> None:
            if fn in self._subs:
                self._subs.remove(fn)
        return unsubscribe

    @property
    def active(self) -> bool:
        return bool(self._subs)

    def emit(self, kind: str, **data: Any) -> None:
        if not self._subs:
            return
        ev = Event(kind=kind, data=data, source=current_source.get())
        for fn in list(self._subs):
            try:
                fn(ev)
            except Exception:  # an interface bug must never break a task
                log.exception("Event subscriber failed on %s", kind)


_bus = EventBus()


def get_event_bus() -> EventBus:
    return _bus


def emit(kind: str, **data: Any) -> None:
    _bus.emit(kind, **data)
