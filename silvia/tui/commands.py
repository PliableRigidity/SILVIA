"""Slash commands for the TUI. Every command listed here does real work.

A handler gets the running app (see app.SilviaTUI) and the text after the
command name. Commands that choose between options open a selector instead
of expecting the user to remember arguments.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from prompt_toolkit.completion import Completer, Completion
from rich.table import Table
from rich.text import Text

from . import render as r


@dataclass
class Command:
    name: str
    help: str
    handler: Callable[..., Awaitable[None]]
    usable_while_busy: bool = False


async def cmd_help(app, arg: str) -> None:
    t = Table.grid(padding=(0, 2))
    t.add_column(style="accent", no_wrap=True)
    t.add_column()
    for c in COMMANDS.values():
        t.add_row("/" + c.name, c.help)
    keys = Table.grid(padding=(0, 2))
    keys.add_column(style="accent", no_wrap=True)
    keys.add_column()
    for k, v in KEYS:
        keys.add_row(k, v)
    app.print(Text("Commands", style="bold"), t, Text(""), Text("Keys", style="bold"), keys)


async def cmd_model(app, arg: str) -> None:
    from silvia.inference.model_registry import ModelRole
    mm = app.conv._mm
    current = app.conv.model_override

    def label(role: str) -> str:
        spec = mm.registry().get(ModelRole(role))
        state = "online" if mm.is_available(ModelRole(role)) else "offline"
        return f"{role}: {spec.display_name} ({state})"

    options = [("auto", "auto: the router picks worker or orchestrator per request"),
               ("worker", label("worker")), ("orchestrator", label("orchestrator"))]
    choice = arg.strip().lower() or await app.select(
        "Model for your next requests", options, default=current or "auto")
    if choice is None:
        return
    if choice not in ("auto", "worker", "orchestrator"):
        app.print(r.error_line(f"unknown model '{choice}': auto, worker or orchestrator"))
        return
    app.conv.set_model_override(None if choice == "auto" else choice)
    note = ""
    if choice != "auto" and not mm.is_available(ModelRole(choice)):
        note = " (offline: requests fall back to the other tier until it is up)"
    app.print(r.info_line(f"model: {choice}{note}"))


async def cmd_route(app, arg: str) -> None:
    from silvia.inference.model_registry import ModelRole
    router_on = app.conv._mm.is_available(ModelRole.ROUTER)
    options = []
    for key, desc in app.conv.ROUTE_MODES.items():
        if key == "auto" and not router_on:
            desc += " (router offline now: rules are used)"
        options.append((key, f"{key}: {desc}"))
    last = app.state.route
    body = []
    if last:
        body.append(f"last request: {last.get('category')} via {last.get('method')}"
                    + (f" ({last['reason']})" if last.get("reason") else ""))
    choice = arg.strip().lower() or await app.select(
        "Routing strategy", options, default=app.conv.route_mode, body=body)
    if choice is None:
        return
    if choice not in app.conv.ROUTE_MODES:
        app.print(r.error_line(f"unknown routing mode '{choice}': {', '.join(app.conv.ROUTE_MODES)}"))
        return
    app.conv.route_mode = choice
    app.print(r.info_line(f"routing: {choice}"))


async def cmd_agents(app, arg: str) -> None:
    from silvia.orchestration.agent_manager import AGENT_PROFILES, get_agent_manager, subagent_tool_names
    t = Table.grid(padding=(0, 2))
    t.add_column(style="accent", no_wrap=True)
    t.add_column(overflow="fold")
    for name, cfg in AGENT_PROFILES.items():
        tools = subagent_tool_names(cfg)
        desc = Text(f"{cfg.system_instructions.split('.')[0]}. ")
        desc.append(f"{len(tools)} tools, up to {cfg.max_tool_calls} calls", style="dim")
        t.add_row(name, desc)
    items = [Text("Subagent profiles", style="bold"), t]
    runs = get_agent_manager().list_agents()
    if runs:
        rt = Table.grid(padding=(0, 2))
        for _ in range(4):
            rt.add_column(no_wrap=True)
        for s in runs:
            rt.add_row(s["agent_id"], s.get("role", ""), s["status"], (s.get("objective") or "")[:60])
        items += [Text(""), Text("This session's subagents", style="bold"), rt]
    else:
        items.append(r.info_line("No subagents have run in this session. The orchestrator "
                                 "starts them with the delegate tool."))
    app.print(*items)
    done = [s for s in runs if s["status"] in ("completed", "failed")]
    if done:
        pick = await app.select("Show a subagent's report?",
                                [(s["agent_id"], f"{s['agent_id']}  {s['status']}  {(s.get('objective') or '')[:50]}")
                                 for s in done] + [("", "no")], default="")
        if pick:
            mgr = get_agent_manager()
            st = mgr.agent_status(pick)
            body = mgr.get_result(pick) or st.get("error") or "(no report)"
            app.print(Text(f"report from {pick}", style="bold"), r.markdown(body))


async def cmd_tools(app, arg: str) -> None:
    import silvia.config as cfg
    from silvia.tools.registry import get_tool_registry
    reg = get_tool_registry()
    role = app.state.role or app.conv.model_override or "worker"
    offered = set(reg.names_for_role(role))
    t = Table.grid(padding=(0, 2))
    t.add_column(style="dim", no_wrap=True)
    t.add_column(style="accent", no_wrap=True)
    t.add_column(overflow="fold")
    for tool in sorted(reg.list_tools(), key=lambda x: (x.category, x.name)):
        flags = []
        if tool.name in cfg.CONFIRM_TOOLS:
            flags.append("asks first")
        if tool.name not in offered:
            flags.append(f"not offered to {role}")
        desc = tool.description.split(". ")[0][:90]
        cell = Text(desc)
        if flags:
            cell.append(f"  ({', '.join(flags)})", style="dim")
        t.add_row(tool.category, tool.name, cell)
    app.print(Text(f"Tools ({len(offered)} offered to the {role})", style="bold"), t)


async def cmd_skills(app, arg: str) -> None:
    from silvia.skills.registry import get_skill_registry
    skills = get_skill_registry().list_skills()
    if not skills:
        app.print(r.info_line("No skills installed. Import some with: silvia skills import <path>"))
        return
    t = Table.grid(padding=(0, 2))
    t.add_column(style="accent", no_wrap=True)
    t.add_column(overflow="fold")
    for sk in skills:
        t.add_row(sk.name, (sk.description or "")[:110])
    app.print(Text(f"Skills ({len(skills)}): the model loads one with load_skill", style="bold"), t)


async def cmd_status(app, arg: str) -> None:
    await app.refresh_models()
    app.print(app.startup_renderable())


async def cmd_config(app, arg: str) -> None:
    import silvia.config as cfg
    rows = [
        ("profile", cfg.EXECUTION_PROFILE),
        ("temperature", str(cfg.TEMPERATURE)),
        ("asks before", ", ".join(sorted(cfg.CONFIRM_TOOLS)) or "nothing"),
        ("max iterations", str(cfg.MAX_ITERATIONS)),
        ("max tool calls", str(cfg.MAX_TOOL_CALLS)),
        ("orchestrator", f"{cfg.MODEL_ORCHESTRATOR} at {cfg.POLYSTRATA_BASE_URL}"),
        ("worker", f"{cfg.MODEL_WORKER} at {cfg.LLAMACPP_WORKER_URL}"),
        ("router", f"{cfg.MODEL_ROUTER} at {cfg.LLAMACPP_ROUTER_URL}"),
        ("web search", cfg.SEARXNG_URL or "not set up"),
        ("home", str(cfg.SILVIA_HOME)),
        ("config file", f"{cfg.ENV_FILE}" + ("" if cfg.ENV_FILE.exists() else " (not present)")),
        ("runtime data", str(cfg.RUNTIME_DIR)),
        ("TUI log", str(app.log_path)),
    ]
    app.print(r.kv_table(rows, "Configuration (change it in the config file or environment)"))


async def cmd_permissions(app, arg: str) -> None:
    import silvia.config as cfg
    always = sorted(app.conv._always_allowed)
    rows = [
        ("read", "; ".join(str(p) for p in cfg.FS_READ_ROOTS)),
        ("write", "; ".join(str(p) for p in cfg.FS_WRITE_ROOTS)),
        ("asks before", ", ".join(sorted(cfg.CONFIRM_TOOLS)) or "nothing"),
        ("always allowed", ", ".join(always) or "nothing (this session)"),
        ("blocked", "recursive deletes, format, shutdown and similar (never run)"),
    ]
    app.print(r.kv_table(rows, "Permissions"),
              r.info_line("Folders: FS_READ_ROOTS / FS_WRITE_ROOTS. Approvals: SILVIA_CONFIRM_TOOLS."))
    if always:
        pick = await app.select("Stop auto-approving a tool?",
                                [(t, f"ask again before {t}") for t in always] + [("", "keep as is")],
                                default="")
        if pick:
            app.conv._always_allowed.discard(pick)
            app.print(r.info_line(f"SILVIA will ask again before {pick}."))


async def cmd_clear(app, arg: str) -> None:
    n = sum(1 for m in app.conv.history if m.role.value == "user")
    app.conv.clear()
    app.state.tools.clear()
    app.print(r.info_line(f"Conversation cleared ({n} turns forgotten). The screen above is kept."))


async def cmd_compact(app, arg: str) -> None:
    turns = sum(1 for m in app.conv.history if m.role.value == "user")
    before, after = app.conv.compact()
    kept = sum(1 for m in app.conv.history if m.role.value == "user")
    app.print(r.info_line(
        f"History compacted: {turns} {r.G.arrow} {kept} turns, old tool output clipped, "
        f"~{r.k_tokens(before)} {r.G.arrow} ~{r.k_tokens(after)} tokens (estimate; no model call)."))


async def cmd_exit(app, arg: str) -> None:
    app.exit()


# ── Sessions ──────────────────────────────────────────────────────────────────

def _store(app):
    """The session store, or None (with a message) when sessions are off."""
    import silvia.config as cfg
    if app.conv.recorder is not None:
        return app.conv.recorder.store
    if not cfg.SESSIONS_ENABLED:
        app.print(r.info_line("Sessions are turned off (SILVIA_SESSIONS=0): nothing is saved."))
        return None
    from silvia.sessions import get_session_store
    return get_session_store()


async def cmd_new(app, arg: str) -> None:
    old = app.conv.session_id
    app.conv.new_session()
    note = ("New conversation. The previous one is saved: /resume opens it again."
            if old else "New conversation.")
    app.new_screen(r.info_line(note))


async def pick_session(app, query: str = "") -> str | None:
    """The session picker: type to search titles, folders and messages; Tab
    switches between this folder and all folders."""
    import os
    store = _store(app)
    if store is None:
        return None
    scope = {"here": False}
    cwd = os.getcwd()

    def search(q: str):
        hits = store.search(q, limit=200)
        if scope["here"]:
            hits = [(s, snip) for s, snip in hits
                    if os.path.normcase(s.cwd) == os.path.normcase(cwd)]
        return [(s.id, r.session_label(s, app.conv.session_id, snip if q else ""))
                for s, snip in hits if s.messages or s.id == app.conv.session_id]

    def tab():
        scope["here"] = not scope["here"]

    title = "Resume a session (newest first)"
    if not search(""):
        app.print(r.info_line("No saved sessions yet. Conversations are saved from their first request."))
        return None
    return await app.select(title, [], search=search, query=query, visible=6, on_tab=tab,
                            hint="type to search, Tab this folder/all")


async def cmd_resume(app, arg: str) -> None:
    from silvia.sessions import SessionError
    store = _store(app)
    if store is None:
        return
    ref = arg.strip()
    target = None
    if ref:
        try:
            target = store.get(ref).id             # an id or id prefix
        except SessionError:
            target = None
    if target is None:
        target = await pick_session(app, ref)
    if not target:
        return
    if target == app.conv.session_id:
        app.print(r.info_line("That is the session you are in."))
        return
    app.resume_session(target)


async def cmd_sessions(app, arg: str) -> None:
    from silvia.sessions import age
    store = _store(app)
    if store is None:
        return
    q = arg.strip()
    hits = store.search(q, limit=20) if q else [(s, "") for s in store.list(limit=20)]
    hits = [(s, snip) for s, snip in hits if s.messages or s.id == app.conv.session_id]
    if not hits:
        app.print(r.info_line(f"No saved sessions match '{q}'." if q else "No saved sessions yet."))
        return
    t = Table.grid(padding=(0, 2))
    t.add_column(style="accent", no_wrap=True)
    t.add_column(style="dim", no_wrap=True)
    t.add_column(style="dim", no_wrap=True, justify="right")
    t.add_column(min_width=16, ratio=3, overflow="fold")
    t.add_column(style="dim", no_wrap=True, overflow="ellipsis", ratio=2, max_width=48)
    for s, snip in hits:
        title = s.display_title + ("  (this session)" if s.id == app.conv.session_id else "")
        if s.interrupted:
            title += "  [interrupted]"
        t.add_row(s.short_id, age(s.updated), str(s.messages), title, r.short_path(s.cwd))
    head = f"Sessions matching '{q}'" if q else "Recent sessions"
    app.print(Text(head, style="bold"), t,
              r.info_line(f"/resume <id> opens one {r.G.sep} /resume alone opens the picker {r.G.sep} "
                          f"stored in {store.path}"))


async def cmd_rename(app, arg: str) -> None:
    title = arg.strip()
    if not title:
        app.print(r.error_line("give the new title: /rename <title>"))
        return
    sid = app.conv.session_id
    if sid is None:
        app.print(r.info_line("Nothing is saved yet: this conversation is saved from its first request."))
        return
    info = app.conv.recorder.store.rename(sid, title)
    app.conv.recorder.info = info
    app.print(r.info_line(f"Session renamed: {info.title}"))


async def cmd_export(app, arg: str) -> None:
    import os
    from pathlib import Path
    from silvia.sessions import export
    sid = app.conv.session_id
    if sid is None:
        app.print(r.info_line("Nothing is saved yet: this conversation is saved from its first request."))
        return
    parts = arg.split(maxsplit=1)
    fmt = "md"
    if parts and parts[0].lower() in ("md", "markdown", "json"):
        fmt = "json" if parts[0].lower() == "json" else "md"
        parts = parts[1:]
    dest = parts[0].strip().strip('"') if parts else ""
    store = app.conv.recorder.store
    info, entries = store.get(sid), store.entries(sid)
    path = Path(dest) if dest else Path(os.getcwd()) / f"silvia-session-{info.short_id}.{fmt}"
    text = export.to_json(info, entries) if fmt == "json" else export.to_markdown(info, entries)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    app.print(r.info_line(f"Exported {info.messages} messages to {path}"))


COMMANDS: dict[str, Command] = {c.name: c for c in [
    Command("help", "commands and keys", cmd_help, True),
    Command("model", "pick the model: auto, worker or orchestrator", cmd_model, True),
    Command("route", "pick the routing strategy: router model or rules", cmd_route, True),
    Command("agents", "subagent profiles and this session's runs", cmd_agents, True),
    Command("tools", "tools the model can use", cmd_tools, True),
    Command("skills", "installed skills", cmd_skills, True),
    Command("status", "re-check the model servers", cmd_status, True),
    Command("config", "effective settings and paths", cmd_config, True),
    Command("permissions", "folders, approvals, revoke 'always'", cmd_permissions, True),
    Command("new", "start a new conversation (the current one stays saved)", cmd_new),
    Command("resume", "pick a saved session and continue it", cmd_resume),
    Command("sessions", "list saved sessions, or search them: /sessions <text>", cmd_sessions, True),
    Command("rename", "rename this session: /rename <title>", cmd_rename, True),
    Command("export", "save this session as Markdown or JSON: /export [md|json] [path]", cmd_export, True),
    Command("clear", "forget the conversation so far", cmd_clear),
    Command("compact", "shrink history: keep the last 4 turns, clip old tool output", cmd_compact),
    Command("exit", "quit SILVIA", cmd_exit, True),
]}
ALIASES = {"quit": "exit", "q": "exit", "?": "help"}

KEYS = [
    ("Enter", "send"),
    ("Alt+Enter / Ctrl+J", "new line (or end a line with \\)"),
    ("Up / Down", "move between lines, then through history"),
    ("Ctrl+R", "search history"),
    ("Tab", "complete a /command"),
    ("Ctrl+C", "interrupt the running request (twice when idle: exit)"),
    ("Ctrl+O", "tool details: pick a call to see its full arguments and output"),
    ("Ctrl+L", "redraw the screen"),
    ("Ctrl+D", "exit (on an empty line)"),
]


def lookup(name: str) -> Command | None:
    name = name.lower()
    return COMMANDS.get(ALIASES.get(name, name))


class SlashCompleter(Completer):
    """Completes "/co" to /config, /compact; also matches inside names ("/mit")."""

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/") or " " in text or "\n" in text:
            return
        q = text[1:].lower()
        ranked = sorted(COMMANDS.values(),
                        key=lambda c: (not c.name.startswith(q), c.name))
        for c in ranked:
            if q in c.name:
                yield Completion("/" + c.name, start_position=-len(text),
                                 display="/" + c.name, display_meta=c.help)
