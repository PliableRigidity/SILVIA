"""Session export: Markdown for reading, JSON for tools."""
from __future__ import annotations

import datetime
import json
from typing import Any

from .store import Entry, SessionInfo


def _when(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def to_json(info: SessionInfo, entries: list[Entry]) -> str:
    doc = {
        "format": "silvia-session", "version": 1,
        "session": {
            "id": info.id, "title": info.title, "cwd": info.cwd,
            "created": _when(info.created), "updated": _when(info.updated),
            "model_override": info.model_override, "route_mode": info.route_mode,
            "last_role": info.last_role, "last_model": info.last_model, "messages": info.messages,
        },
        "entries": [{"seq": e.seq, "time": _when(e.ts), "kind": e.kind, "text": e.text, "data": e.data}
                    for e in entries],
    }
    return json.dumps(doc, indent=2, ensure_ascii=False)


def _args(a: dict[str, Any]) -> str:
    for k in ("command", "pattern", "query", "path", "file_path", "url", "agent", "name"):
        if a.get(k) not in (None, ""):
            return " ".join(str(a[k]).split())[:200]
    return ", ".join(f"{k}={v!r}" for k, v in a.items())[:200]


def to_markdown(info: SessionInfo, entries: list[Entry], *, tool_output: bool = False) -> str:
    out = [f"# {info.display_title}", "",
           f"- Session: `{info.id}`",
           f"- Folder: `{info.cwd}`",
           f"- Started: {_when(info.created)}",
           f"- Last activity: {_when(info.updated)}",
           f"- Messages: {info.messages}",
           ""]
    calls: dict[tuple, dict] = {}

    def para(*lines: str) -> None:
        if out and out[-1] != "":
            out.append("")
        out.extend(lines)
        out.append("")

    for e in entries:
        d = e.data
        if e.kind == "user":
            para("## You", "", e.text.strip())
        elif e.kind == "assistant":
            who = "answered locally" if d.get("who") == "local" else " · ".join(
                x for x in (d.get("who"), d.get("model")) if x)
            para(f"## SILVIA ({who})", "", e.text.strip())
        elif e.kind == "text":
            para(e.text.strip())
        elif e.kind == "tool":
            key = (d.get("source", "main"), d.get("id", ""))
            if d.get("phase") == "call":
                calls[key] = d
                continue
            call = calls.pop(key, {})
            who = "" if d.get("source", "main") == "main" else f"[{d.get('source')}] "
            mark = "ok" if d.get("ok") else "failed"
            line = f"- {who}`{d.get('name')}` {_args(call.get('arguments') or {})} → {mark}"
            if not d.get("ok") and d.get("error"):
                line += f": {d['error'].splitlines()[0][:200]}"
            out.append(line)
            if tool_output and e.text:
                out += ["", "  ```", *("  " + ln for ln in e.text.splitlines()), "  ```"]
        elif e.kind == "subagent":
            if d.get("phase") == "spawn":
                out.append(f"- subagent `{d.get('profile')}` ({d.get('agent_id')}): {e.text[:200]}")
            else:
                out.append(f"- subagent {d.get('agent_id')} {d.get('state')}: {e.text[:200]}")
        elif e.kind == "turn_end" and d.get("status") != "ok":
            if d.get("status") == "interrupted":
                if d.get("partial"):
                    para(d["partial"].strip())
                para(f"_Interrupted ({d.get('reason', '')}); not run again._")
            else:
                para(f"_Failed: {d.get('error', '')}_")
        elif e.kind == "marker":
            a = d.get("action")
            if a in ("clear", "compact"):
                para(f"_/{a}: the model's context was {'cleared' if a == 'clear' else 'compacted'} here._")
        elif e.kind == "resumed":
            para("---", "", f"_Resumed {_when(e.ts)}_")
    for key, call in calls.items():
        out.append(f"- `{call.get('name')}` {_args(call.get('arguments') or {})} → did not finish")
    return "\n".join(out).rstrip() + "\n"
