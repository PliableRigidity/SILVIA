"""Rich rendering for scrollback output, plus the glyph and colour choices.

SILVIA's look: dark-neutral text, one warm-gold accent, dim metadata. No
boxes around messages, no banners; colour carries meaning (gold = SILVIA,
green/red = tool outcome, yellow = needs attention).
"""
from __future__ import annotations

import io
import os
import sys
from typing import Any

from rich.console import Console, Group
from rich.markdown import Markdown
from rich.padding import Padding
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

GOLD = "#d7a95b"
THEME = Theme({
    "brand": f"bold {GOLD}",
    "accent": GOLD,
    "dim": "grey50",
    "user": "bold",
    "ok": "green",
    "fail": "red",
    "warn": "yellow",
    "tool": "grey70",
    "agent": "cyan",
    "markdown.code": f"{GOLD}",
})


def _fancy_glyphs() -> bool:
    """Symbols like ✓ and braille spinners need a font that has them: Windows
    Terminal (WT_SESSION) and UTF-8 terminals elsewhere do; the legacy Windows
    console's default fonts often don't. SILVIA_GLYPHS=ascii|unicode overrides."""
    forced = os.environ.get("SILVIA_GLYPHS", "").lower()
    if forced in ("ascii", "unicode"):
        return forced == "unicode"
    enc = (getattr(sys.stdout, "encoding", "") or "").lower()
    if os.name == "nt":
        return bool(os.environ.get("WT_SESSION")) or os.environ.get("TERM_PROGRAM") == "vscode"
    return "utf" in enc


class Glyphs:
    def __init__(self, fancy: bool | None = None) -> None:
        fancy = _fancy_glyphs() if fancy is None else fancy
        self.fancy = fancy
        self.prompt = "› " if fancy else "> "
        self.ok = "✓" if fancy else "+"
        self.fail = "✗" if fancy else "x"
        self.dot_on = "●" if fancy else "*"
        self.dot_off = "○" if fancy else "-"
        self.tool = "⏺" if fancy else "*"
        self.agent = "◆" if fancy else "#"
        self.arrow = "→" if fancy else "->"
        self.up = "↑" if fancy else "^"
        self.down = "↓" if fancy else "v"
        self.bar = "│" if fancy else "|"
        self.sep = "·" if fancy else "|"
        self.ellipsis = "…" if fancy else "~"
        self.rule = "─" if fancy else "-"
        self.spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" if fancy else "|/-\\"


G = Glyphs()


def make_console(file=None, width: int | None = None) -> Console:
    # markup=False: shown strings are data (paths, objectives, tool text);
    # "[/x]" in one must print as is, not raise MarkupError.
    return Console(file=file or sys.stdout, theme=THEME, highlight=False, markup=False,
                   width=width, soft_wrap=False, emoji=False)


def to_ansi(renderable, width: int) -> str:
    """Render to an ANSI string (for prompt_toolkit's live area)."""
    buf = io.StringIO()
    c = Console(file=buf, theme=THEME, width=max(20, width), force_terminal=True,
                color_system="truecolor", highlight=False, markup=False, emoji=False,
                legacy_windows=False)
    c.print(renderable, end="")
    return buf.getvalue()


def markdown(text: str) -> Markdown:
    return Markdown(text, code_theme="monokai", hyperlinks=False)


def short_path(p: str, home: str | None = None) -> str:
    home = home or os.path.expanduser("~")
    return "~" + p[len(home):] if p.lower().startswith(home.lower()) else p


def k_tokens(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


# ── Scrollback items ──────────────────────────────────────────────────────────

def user_message(text: str) -> Text:
    t = Text("\n")
    t.append(G.prompt, style="accent")
    t.append(text, style="user")
    return t


def assistant_reply(text: str, who: str) -> Group:
    head = Text(f"silvia {G.sep} {who}", style="dim")
    return Group(head, Padding(markdown(text), (0, 0, 0, 2)))


def interim_text(text: str) -> Padding:
    """Text the model wrote before calling tools."""
    return Padding(markdown(text), (0, 0, 0, 2))


def tool_line(rec, indent: str = "", label: str = "") -> Text:
    from .state import summarize_args, summarize_result
    t = Text(indent + "  ")
    mark, style = (G.ok, "ok") if rec.ok else (G.fail, "fail")
    t.append(mark + " ", style=style)
    if label:
        t.append(label + " ", style="agent")
    t.append(rec.name, style="bold")
    arg = summarize_args(rec.name, rec.arguments)
    if arg:
        t.append("  " + arg, style="tool")
    t.append(f"  {G.sep} {summarize_result(rec)}", style="dim" if rec.ok else "fail")
    if rec.duration_ms >= 100:
        t.append(f" {G.sep} {rec.duration_ms / 1000:.1f}s", style="dim")
    return t


def route_line(d: dict[str, Any]) -> Text:
    cat, role, method = d.get("category"), d.get("role"), d.get("method")
    if cat == "DIRECT":
        msg = "answered locally (no model)"
    else:
        how = {"llm": "router model", "rules": "rules", "forced": "your /model choice"}.get(method, method)
        msg = f"{role or 'no model online'} {G.sep} chosen by {how}"
        if d.get("reason") and method != "forced":
            msg += f" ({d['reason']})"
    return Text("  " + msg, style="dim")


def notice_line(kind: str, d: dict[str, Any]) -> Text:
    if kind == "escalation":
        return Text(f"  {G.up} escalated {d.get('from_role')} {G.arrow} {d.get('to_role')}: {d.get('reason', '')}",
                    style="warn")
    if kind == "fallback":
        return Text(f"  {G.up} {d.get('from_role')} failed, switched to {d.get('to_role')}: "
                    f"{d.get('error', '')[:120]}", style="warn")
    if kind == "permission":
        ok = d.get("decision") == "approved"
        return Text(f"  {G.ok if ok else G.fail} {d.get('tool')} {d.get('decision')}: {d.get('summary', '')}",
                    style="dim" if ok else "warn")
    style = "warn" if d.get("level") == "warning" else "dim"
    return Text(f"  {d.get('text', '')}", style=style)


def subagent_spawn_line(sa) -> Text:
    t = Text(f"  {G.agent} ", style="agent")
    t.append(f"{sa.profile} subagent", style="agent")
    t.append(f" ({sa.agent_id})  ", style="dim")
    t.append(sa.objective[:120].replace("\n", " "), style="tool")
    return t


def subagent_result_line(sa, d: dict[str, Any]) -> Text:
    ok = d.get("state") == "completed"
    t = Text(f"  {G.agent} ", style="agent")
    t.append(f"{sa.profile} ", style="agent")
    t.append(f"{'finished' if ok else 'failed'}", style="ok" if ok else "fail")
    t.append(f" {G.sep} {d.get('tool_calls', 0)} tool calls", style="dim")
    preview = " ".join((d.get("preview") or "").split())[:140]
    if preview:
        t.append(f" {G.sep} {preview}", style="dim")
    return t


def error_line(text: str) -> Text:
    return Text(f"  {G.fail} {text}", style="fail")


def info_line(text: str) -> Text:
    return Text(f"  {text}", style="dim")


def kv_table(rows: list[tuple[str, str]], title: str = "") -> Table:
    t = Table.grid(padding=(0, 2))
    t.add_column(style="accent", no_wrap=True)
    t.add_column(overflow="fold")
    for k, v in rows:
        t.add_row(k, v)
    if title:
        return Group(Text(title, style="bold"), Padding(t, (0, 0, 0, 2)))
    return t


def startup_block(version: str, cwd: str, profile: str, models: list[dict[str, Any]],
                  route_mode: str, model_override: str | None) -> Group:
    head = Text()
    head.append("SILVIA", style="brand")
    head.append(f" {version}", style="dim")
    head.append(f"  {short_path(cwd)}", style="")
    head.append(f"  {G.sep} profile {profile}", style="dim")
    table = _ModelTable(models)
    choice = model_override or "auto"
    foot = Text(f"route {route_mode} {G.sep} model {choice} {G.sep} /help for commands {G.sep} "
                "Ctrl+C interrupts {sep} Ctrl+D exits".replace("{sep}", G.sep), style="dim")
    return Group(head, table, foot)


class _ModelTable:
    """The startup model list, laid out at the real terminal width: role,
    state and context always show in full; on a narrow terminal the endpoint
    goes first, then the model name is shortened."""

    def __init__(self, models: list[dict[str, Any]]):
        self.models = models

    def __rich_console__(self, console, options):
        ms = self.models
        if not ms:
            return
        ctxs = [f"ctx {k_tokens(m['context'])}" if m["online"] and m.get("context")
                else ("offline" if not m["online"] else "") for m in ms]
        ends = [f"{m['backend']} {m['endpoint']}" for m in ms]
        rw = max(len(m["role"]) for m in ms)
        cw = max(len(c) for c in ctxs)
        nw = max(len(m["name"]) for m in ms)
        ew = max(len(e) for e in ends)
        width = options.max_width
        fixed = 2 + rw + 2 + 1 + 2 + 2 + cw     # indent, role, dot, gaps, ctx
        show_end = fixed + nw + 2 + ew <= width or fixed + 16 + 2 + ew <= width
        room = width - fixed - (ew + 2 if show_end else 0)
        nw = max(8, min(nw, room))
        for m, ctx, end in zip(ms, ctxs, ends):
            on = m["online"]
            name = m["name"] if len(m["name"]) <= nw else m["name"][: nw - 1] + G.ellipsis
            t = Text("  ")
            t.append(m["role"].ljust(rw), style="dim")
            t.append("  ")
            t.append(G.dot_on if on else G.dot_off, style="ok" if on else "dim")
            t.append("  ")
            t.append(name.ljust(nw), style="" if on else "dim")
            if show_end:
                t.append("  " + end.ljust(ew), style="dim")
            t.append("  " + ctx, style="dim")
            t.no_wrap, t.overflow = True, "ellipsis"
            yield t


# ── Sessions ──────────────────────────────────────────────────────────────────

def resumed_block(restored, conv) -> Group:
    """What the user needs to know after /resume (no claims beyond the record)."""
    import datetime
    from silvia.orchestration.harness import estimate_tokens
    info = restored.info
    started = datetime.datetime.fromtimestamp(info.created).strftime("%Y-%m-%d %H:%M")
    head = Text()
    head.append(f"{G.ok} Resumed ", style="ok")
    head.append(info.display_title, style="bold")
    head.append(f"  ({info.short_id} {G.sep} {plural(info.messages, 'message')} {G.sep} started {started})",
                style="dim")
    lines: list[Any] = [head]
    kept = sum(1 for m in restored.history if m.role.value == "user")
    ctx = (f"The model continues with {kept} of {plural(restored.turns, 'earlier request')} "
           f"(~{k_tokens(estimate_tokens(restored.history))} tokens)")
    if kept < restored.turns:
        ctx += "; older ones are shown above but not sent"
    lines.append(info_line(ctx + f". model {conv.model_override or 'auto'} {G.sep} route {conv.route_mode}."))
    lines.append(info_line("Earlier tool calls are history only: nothing is run again, and approvals "
                           "given before are not carried over."))
    if restored.unfinished_subagents or restored.unfinished_tools:
        lines.append(Text(f"  {G.up} Work that had not finished (subagents, background commands) is not "
                          "running now.", style="warn"))
    if restored.other_cwd:
        lines.append(Text(f"  {G.up} This session was started in {short_path(restored.other_cwd)}; "
                          f"you are in {short_path(os.getcwd())}. Paths in earlier turns refer to the first.",
                          style="warn"))
    if restored.interrupted_request:
        lines.append(Text(f"  {G.up} The last request did not finish. It is in the input box: Enter sends it "
                          "again, Ctrl+C clears it.", style="warn"))
    return Group(*lines)


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def session_label(s, current: str | None = None, snippet: str = "") -> str:
    """Two lines for the session picker: title, then the details."""
    from silvia.sessions import age
    title = s.display_title
    if s.id == current:
        title += "  (this session)"
    bits = [age(s.updated), plural(s.messages, "message")]
    model = s.last_model or s.last_role or ""
    if model:
        bits.append(model.split(" (")[0])
    bits.append(short_path(s.cwd))
    bits.append(s.short_id)
    if s.owned_by_other():
        bits.append("open in another SILVIA")
    elif s.interrupted:
        bits.append("last request interrupted")
    label = f"{title}\n{f' {G.sep} '.join(bits)}"
    if snippet and snippet.strip("…").lower()[:40] not in s.title.lower():
        label += f"\nmatch: {snippet}"
    return label
