"""Live display state built from runtime events (no terminal code here).

``LiveState.handle(event)`` updates what the bottom of the screen shows (the
streaming reply, running tools, subagents, the status bar) and queues
"commits": finished items to print once into the terminal's scrollback.

The rule that keeps output free of duplication: streamed text belongs to one
model call. It is committed when that call ends in tool calls (the text came
before them) or is followed by another call (a continuation), discarded when
the call failed and is retried, and otherwise left for the final reply, which
the app prints from the turn's return value.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from silvia.events import Event


@dataclass
class ToolRecord:
    id: str
    name: str
    arguments: dict[str, Any]
    source: str = "main"
    started: float = field(default_factory=time.monotonic)
    ok: bool | None = None          # None while running
    text: str = ""
    error: str = ""
    duration_ms: int = 0
    invalid: bool = False

    @property
    def running(self) -> bool:
        return self.ok is None


@dataclass
class SubagentInfo:
    agent_id: str
    profile: str
    objective: str
    status: str = "pending"         # pending | running | completed | failed | cancelled
    tool_calls: int = 0
    current: str = ""               # what it is doing now


# The argument that best identifies a call (shown in one-line summaries).
# A search's pattern says more than its folder, so it comes first.
_PRIMARY_ARG = ("command", "pattern", "query", "path", "file_path", "url", "agent", "name",
                "base_path", "directory", "pid")
_WHERE_ARG = ("path", "base_path", "directory")


def summarize_args(name: str, args: dict[str, Any], width: int = 70) -> str:
    if not args:
        return ""
    if "_raw" in args:
        return "(malformed arguments)"
    for key in _PRIMARY_ARG:
        if key in args and args[key] not in (None, ""):
            s = str(args[key])
            if name == "delegate" and "task" in args:
                s = f"{args[key]}: {args['task']}"
            elif key in ("pattern", "query"):
                where = next((str(args[w]) for w in _WHERE_ARG if args.get(w) not in (None, "", ".")), "")
                if where:
                    s = f"{s}  in {where}"
            break
    else:
        s = ", ".join(f"{k}={v!r}" for k, v in args.items())
    s = " ".join(s.split())
    return s if len(s) <= width else s[: width - 3] + "..."


def _lines(n: int) -> str:
    return f"{n} line" if n == 1 else f"{n} lines"


def summarize_result(rec: ToolRecord) -> str:
    """A few words about the outcome: line count, exit code, or the error."""
    if rec.ok is False:
        first = (rec.error or rec.text).strip().splitlines()
        return first[0][:90] if first else "failed"
    text = rec.text.strip()
    if not text:
        return "no output"
    if text.startswith("[exit code"):
        return text.split("]", 1)[0].strip("[") + ", " + _lines(max(0, len(text.splitlines()) - 1))
    lines = text.splitlines()
    if len(lines) == 1:
        return lines[0][:90]
    return _lines(len(lines))


class LiveState:
    def __init__(self) -> None:
        self.status = "idle"            # idle | routing | thinking | streaming | tool | approval
        self.busy = False
        self.role: str | None = None
        self.model: str = ""
        self.route: dict[str, Any] = {}
        self.ctx_used = 0
        self.ctx_limit = 0
        self.stream_text = ""
        self.reasoning = ""
        self.turn_started = 0.0
        self.call_started = 0.0
        self.tools: list[ToolRecord] = []           # every call this session (for details)
        self.subagents: dict[str, SubagentInfo] = {}
        self.commits: list[tuple[str, Any]] = []    # (kind, payload) to print to scrollback
        self._call_done = True                       # the current call's text is complete
        self._call_had_tools = False
        self.version = 0                             # bumps on every change (redraw hint)

    # ── Turn bracketing, driven by the app ───────────────────────────────────

    def begin_turn(self) -> None:
        self.busy = True
        self.status = "routing"
        self.turn_started = time.monotonic()
        self.stream_text = self.reasoning = ""
        self._call_done, self._call_had_tools = True, False
        self.version += 1

    def end_turn(self) -> None:
        """The app prints the final reply itself; drop the live copy of it."""
        self.busy = False
        self.status = "idle"
        self.stream_text = self.reasoning = ""
        for rec in self.tools:
            if rec.running:  # interrupted mid-call
                rec.ok, rec.error = False, "interrupted"
        self.version += 1

    # ── Events ────────────────────────────────────────────────────────────────

    @property
    def running_tools(self) -> list[ToolRecord]:
        return [t for t in self.tools if t.running]

    @property
    def active_subagents(self) -> list[SubagentInfo]:
        return [s for s in self.subagents.values() if s.status == "running"]

    @property
    def queued_subagents(self) -> list[SubagentInfo]:
        return [s for s in self.subagents.values() if s.status == "pending"]

    def _flush_text(self) -> None:
        if self.stream_text.strip():
            self.commits.append(("text", self.stream_text.strip()))
        self.stream_text = ""

    def handle(self, ev: Event) -> None:  # noqa: C901 - one branch per event kind
        d, main = ev.data, ev.source == "main"
        k = ev.kind
        if k == "route" and main:
            self.route = dict(d)
            self.commits.append(("route", dict(d)))
        elif k == "model_call":
            if main:
                if self._call_done and not self._call_had_tools:
                    self._flush_text()      # continuation of a reply that was cut off
                else:
                    self.stream_text = ""   # a failed attempt being retried
                self.reasoning = ""
                self._call_done, self._call_had_tools = False, False
                self.role, self.model = d.get("role"), d.get("model", "")
                self.ctx_limit = d.get("context_limit") or self.ctx_limit
                self.status = "thinking"
                self.call_started = time.monotonic()
            elif ev.source in self.subagents:
                self.subagents[ev.source].current = "thinking"
        elif k == "token" and main:
            if d.get("reasoning"):
                self.reasoning += d.get("text", "")
            else:
                self.stream_text += d.get("text", "")
                self.status = "streaming"
        elif k == "model_result" and main:
            self._call_done = True
            self._call_had_tools = bool(d.get("tool_calls"))
            self.ctx_used = int(d.get("prompt_tokens") or 0) + int(d.get("completion_tokens") or 0)
            if self._call_had_tools:
                self._flush_text()          # text written before its tool calls
        elif k == "tool_call":
            rec = ToolRecord(id=d.get("id", ""), name=d.get("name", "?"),
                             arguments=dict(d.get("arguments") or {}), source=ev.source)
            self.tools.append(rec)
            if main:
                self.status = "tool"
            elif ev.source in self.subagents:
                sa = self.subagents[ev.source]
                sa.tool_calls += 1
                sa.current = f"{rec.name} {summarize_args(rec.name, rec.arguments, 40)}"
        elif k == "tool_result":
            rec = next((t for t in reversed(self.tools)
                        if t.id == d.get("id") and t.running), None)
            if rec is None:
                rec = ToolRecord(id=d.get("id", ""), name=d.get("name", "?"), arguments={},
                                 source=ev.source)
                self.tools.append(rec)
            rec.ok = bool(d.get("ok"))
            rec.text, rec.error = d.get("text", ""), d.get("error", "")
            rec.duration_ms, rec.invalid = int(d.get("duration_ms") or 0), bool(d.get("invalid"))
            self.commits.append(("tool", rec))
            if main and not self.running_tools:
                self.status = "thinking"
        elif k == "subagent_spawn":
            sa = SubagentInfo(agent_id=d["agent_id"], profile=d.get("profile", "?"),
                              objective=d.get("objective", ""))
            self.subagents[sa.agent_id] = sa
            self.commits.append(("subagent_spawn", sa))
        elif k == "subagent_status":
            sa = self.subagents.get(d.get("agent_id"))
            if sa:
                sa.status = d.get("status", sa.status)
        elif k == "subagent_result":
            sa = self.subagents.get(d.get("agent_id"))
            if sa:
                self.commits.append(("subagent_result", (sa, dict(d))))
        elif k in ("escalation", "fallback", "notice") or (
                k == "permission" and d.get("decision") != "approved"):
            # An approval is shown by the tool line that follows; a decline isn't.
            self.commits.append((k, dict(d)))
            if k == "escalation" and main:
                self.role = d.get("to_role", self.role)
        self.version += 1

    def take_commits(self) -> list[tuple[str, Any]]:
        out, self.commits = self.commits, []
        return out

    # ── For the details view ──────────────────────────────────────────────────

    @staticmethod
    def details(rec: ToolRecord, max_chars: int = 6000) -> str:
        args = json.dumps(rec.arguments, indent=2, ensure_ascii=False) if rec.arguments else "{}"
        body = rec.text if rec.ok else (rec.error or rec.text)
        if len(body) > max_chars:
            body = body[:max_chars] + f"\n… [{len(body) - max_chars:,} more characters]"
        return f"arguments:\n{args}\n\nresult:\n{body or '(empty)'}"
