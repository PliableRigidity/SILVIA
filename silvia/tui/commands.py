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
