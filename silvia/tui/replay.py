"""A stored session drawn again in the transcript.

Each stored entry becomes the same kind of line the live interface printed
(request, routing, tool lines, subagents, notices, reply), built from the
record only: nothing is run again. Tool calls that never got a result and
subagents that never reported are shown as not finished.
"""
from __future__ import annotations

import datetime
from typing import Any

from rich.rule import Rule
from rich.text import Text

from . import render as r
from .state import SubagentInfo, ToolRecord
from .transcript import BLANK


def _when(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def replay(entries) -> tuple[list[Any], list[ToolRecord]]:  # noqa: C901 - one branch per kind
    """(transcript items, tool records for the details view)."""
    from silvia.sessions.restore import tool_key
    G = r.G
    items: list[Any] = []
    tools: list[ToolRecord] = []
    pending: dict[tuple, ToolRecord] = {}
    agents: dict[str, SubagentInfo] = {}
    for e in entries:
        d = e.data
        k = e.kind
        if k == "user":
            items.append(r.user_message(e.text))
        elif k == "route":
            items.append(r.route_line(d))
        elif k == "text":
            items.append(r.interim_text(e.text))
        elif k == "tool":
            key = tool_key(d)
            if d.get("phase") == "call":
                rec = ToolRecord(id=d.get("id", ""), name=d.get("name", "?"),
                                 arguments=dict(d.get("arguments") or {}), source=d.get("source", "main"))
                pending[key] = rec
                tools.append(rec)
                continue
            rec = pending.pop(key, None)
            if rec is None:
                rec = ToolRecord(id=d.get("id", ""), name=d.get("name", "?"), arguments={},
                                 source=d.get("source", "main"))
                tools.append(rec)
            rec.ok, rec.text, rec.error = bool(d.get("ok")), e.text, d.get("error", "")
            rec.duration_ms, rec.invalid = int(d.get("duration_ms") or 0), bool(d.get("invalid"))
            sa = agents.get(rec.source)
            items.append(r.tool_line(rec, indent="  " if sa else "", label=sa.profile if sa else ""))
        elif k == "subagent":
            aid = d.get("agent_id") or "?"
            if d.get("phase") == "spawn":
                sa = SubagentInfo(agent_id=aid, profile=d.get("profile") or "?", objective=e.text,
                                  status="running")
                agents[aid] = sa
                items.append(r.subagent_spawn_line(sa))
            else:
                sa = agents.get(aid) or SubagentInfo(agent_id=aid, profile="?", objective="")
                sa.status = d.get("state") or "completed"
                items.append(r.subagent_result_line(sa, {"state": d.get("state"), "preview": e.text,
                                                         "tool_calls": d.get("tool_calls", 0)}))
        elif k == "notice":
            kind = d.get("kind", "notice")
            if kind == "permission" and d.get("decision") == "approved":
                continue            # the tool line that follows shows it
            items.append(r.notice_line(kind, d))
        elif k == "assistant":
            who = d.get("who")
            if who == "local":
                label = "answered locally"
            elif d.get("model"):
                label = f"{who} {G.sep} {d['model']}"
            else:
                label = who or "silvia"
            items.append(r.assistant_reply(e.text, label))
        elif k == "turn_end":
            st = d.get("status")
            # Tool calls still open when the turn ended never finished.
            for key, rec in list(pending.items()):
                rec.ok, rec.error = False, "did not finish (not run again)"
                sa = agents.get(rec.source)
                items.append(r.tool_line(rec, indent="  " if sa else "", label=sa.profile if sa else ""))
            pending.clear()
            if st == "interrupted":
                if d.get("partial"):
                    items.append(r.interim_text(d["partial"]))
                if d.get("reason") == "exited":
                    items.append(r.info_line("Interrupted: SILVIA exited before this request finished. "
                                             "It was not run again."))
                else:
                    items.append(r.info_line("Interrupted: this request was stopped."))
            elif st == "error":
                items.append(r.error_line(d.get("error") or "the request failed"))
        elif k == "marker":
            a = d.get("action")
            if a == "clear":
                items.append(r.info_line("Conversation cleared here (/clear): the model forgot what came before."))
            elif a == "compact":
                items.append(r.info_line(f"History compacted here (/compact): the model kept the last "
                                         f"{d.get('keep_turns', 4)} turns."))
            elif a == "setting":
                parts = []
                if "model_override" in d:
                    parts.append(f"model {d['model_override'] or 'auto'}")
                if "route_mode" in d:
                    parts.append(f"route {d['route_mode']}")
                if parts:
                    items.append(r.info_line(f"{', '.join(parts)} (changed)"))
        elif k == "resumed":
            items += [BLANK, Rule(Text(f"resumed {_when(e.ts)}", style="dim"), style="rule.line",
                                  characters=G.rule)]
    for sa in agents.values():
        if sa.status == "running":
            items.append(r.info_line(f"{G.agent} {sa.profile} subagent ({sa.agent_id}) had not finished "
                                     "when the session ended; it is not running now."))
    return items, tools
