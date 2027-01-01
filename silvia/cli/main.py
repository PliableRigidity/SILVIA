"""
SILVIA CLI - main entry point (`silvia`, or `python -m silvia`).

Usage:
  silvia                               Interactive chat (same as `silvia chat`)
  silvia chat [--plain] [--stream]     Interactive chat (--plain: line-based)
  silvia run "task" [--yes] [--json]   Run one task non-interactively, print the answer
  silvia status                        Models online, workspace and paths at a glance
  silvia doctor                        Full health check
  silvia models list|status            Configured models / which are online
  silvia models serve [--wait]         Start the inference servers (Ornith, worker + router)
  silvia agents list                   Subagent profiles and their tools
  silvia agents run <profile> "task"   Run one subagent and print its report
  silvia tools list [--category C]     Available tools
  silvia skills list | import <src>    Installed skills
  silvia benchmark run|compare         Benchmark suite
  silvia meta-harness run|status|promote|rollback
  silvia config show|paths             Effective settings / where files live
  silvia --continue | -c               Continue the most recent chat session
  silvia --resume [ID] | -r [ID]       Resume a saved session (no ID: pick one)
  silvia sessions list|show|search|rename|export|delete   Saved chat sessions
  silvia server                        Not implemented yet: explains what exists

`silvia serve` is kept as an alias of `silvia models serve`.
Global options (--model, --profile) go before the command:
  silvia --model orchestrator run "..."
"""
from __future__ import annotations

import argparse
import os
import asyncio
import sys

from silvia.config import EXECUTION_PROFILES as _PROFILES


def _serve_args(serve_p: argparse.ArgumentParser) -> None:
    serve_p.add_argument(
        "--wait", action="store_true",
        help="After launching, poll until servers are online (or timeout)",
    )
    serve_p.add_argument(
        "--timeout", type=int, default=120,
        help="Max seconds to wait for servers when --wait is used (default: 120)",
    )
    serve_p.add_argument(
        "--skip-ornith", action="store_true", help="Skip PolyStrata/Ornith (port 8080)",
    )
    serve_p.add_argument(
        "--skip-worker", action="store_true", help="Skip LFM2.5-8B worker (port 8081)",
    )
    serve_p.add_argument(
        "--skip-router", action="store_true",
        help="Don't load the LFM2.5-350M router model (requests then use rule-based routing)",
    )
    # Kept so old command lines still work: the router is now loaded by default.
    serve_p.add_argument("--with-router", action="store_true", help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    from silvia import __version__
    p = argparse.ArgumentParser(
        prog="silvia",
        description="SILVIA - local-first personal engineering agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--version", action="version", version=f"SILVIA {__version__}")
    p.add_argument("--profile", default=None, choices=list(_PROFILES),
                   help="Execution profile: " + " | ".join(_PROFILES) + " (default: SILVIA_PROFILE)")
    p.add_argument(
        "--model", default=None, choices=["worker", "orchestrator"],
        help="Force a model tier (worker|orchestrator)",
    )
    resume = p.add_mutually_exclusive_group()
    resume.add_argument("-c", "--continue", dest="continue_session", action="store_true",
                        help="Chat: continue the most recent session (in this folder if it has one)")
    resume.add_argument("-r", "--resume", dest="resume", nargs="?", const="", default=None,
                        metavar="ID", help="Chat: resume a saved session by id (or id prefix); "
                                           "without an id, choose one from a list")

    subs = p.add_subparsers(dest="command", metavar="command")

    chat_p = subs.add_parser("chat", help="Interactive chat session (the default)")
    chat_p.add_argument(
        "--stream", action="store_true",
        help="Stream plain-text replies without tools (default: agentic mode with tools)",
    )
    chat_p.add_argument(
        "--plain", action="store_true",
        help="Line-based chat without the interactive interface (also used automatically "
             "when input or output is redirected, TERM=dumb or SILVIA_PLAIN=1)",
    )

    run_p = subs.add_parser("run", help="Run one task non-interactively and print the answer")
    run_p.add_argument("task", nargs="+", help="What to do (quote it)")
    run_p.add_argument("--yes", "-y", action="store_true",
                       help="Approve commands without asking (default: ask if a terminal "
                            "is attached, otherwise decline)")
    run_p.add_argument("--max-iterations", type=int, default=None)
    run_p.add_argument("--json", action="store_true",
                       help="Print a JSON result (answer, tool calls, timing)")

    subs.add_parser("server", help="SILVIA background service (not implemented yet)")
    subs.add_parser("status", help="Models online, workspace and paths at a glance")
    subs.add_parser("doctor", help="Health check: models, tools, skills, configuration")

    models_p = subs.add_parser("models", help="Models: list, status, serve")
    models_sub = models_p.add_subparsers(dest="models_command")
    models_sub.add_parser("list", help="List configured models")
    models_sub.add_parser("status", help="Check model availability")
    _serve_args(models_sub.add_parser(
        "serve", help="Start inference servers (Ornith + worker, which also serves the router model)"))

    _serve_args(subs.add_parser("serve", help="Alias of 'models serve'"))

    agents_p = subs.add_parser("agents", help="Subagent profiles: list, run")
    agents_sub = agents_p.add_subparsers(dest="agents_command")
    agents_sub.add_parser("list", help="List subagent profiles and their tools")
    a_run = agents_sub.add_parser("run", help="Run one subagent and print its report")
    a_run.add_argument("profile")
    a_run.add_argument("task", nargs="+")

    tools_p = subs.add_parser("tools", help="Tools: list")
    tools_sub = tools_p.add_subparsers(dest="tools_command")
    t_list = tools_sub.add_parser("list", help="List available tools")
    t_list.add_argument("--category", default=None, help="Filter by category")

    skills_p = subs.add_parser("skills", help="Skills: list, import")
    skills_sub = skills_p.add_subparsers(dest="skills_command")
    skills_sub.add_parser("list", help="List installed skills")
    skills_import = skills_sub.add_parser("import", help="Import a skill from path or git URL")
    skills_import.add_argument("source", help="Skill folder, SKILL.md file, or git URL")
    skills_import.add_argument("--force", action="store_true",
                               help="Replace an installed skill with the same name")

    bench_p = subs.add_parser("benchmark", help="Benchmark suite: run, compare")
    bench_sub = bench_p.add_subparsers(dest="bench_command")
    b_run = bench_sub.add_parser("run", help="Run benchmark suite")
    b_run.add_argument("--categories", nargs="+", default=None)
    b_run.add_argument("--tasks", nargs="+", default=None)
    b_run.add_argument("--repeat", type=int, default=1, help="Run the suite N times")
    b_run.add_argument("--label", default="", help="Name this run (e.g. baseline)")
    b_cmp = bench_sub.add_parser("compare", help="Compare benchmark results")
    b_cmp.add_argument("runs", nargs="*", help="Two run ids or labels: BEFORE AFTER")

    meta_p = subs.add_parser("meta-harness", help="Meta-harness optimization")
    meta_sub = meta_p.add_subparsers(dest="meta_command")
    m_run = meta_sub.add_parser("run", help="Run optimization loop")
    m_run.add_argument("--iterations", type=int, default=None)
    meta_sub.add_parser("status", help="Show experiment history")
    m_promote = meta_sub.add_parser("promote", help="Promote accepted experiment")
    m_promote.add_argument("experiment_id")
    m_rollback = meta_sub.add_parser("rollback", help="Rollback an experiment")
    m_rollback.add_argument("experiment_id")

    config_p = subs.add_parser("config", help="Settings: show, paths")
    config_sub = config_p.add_subparsers(dest="config_command")
    config_sub.add_parser("show", help="Effective settings and the env vars that set them")
    config_sub.add_parser("paths", help="Where code, config, data and logs live")

    sess_p = subs.add_parser("sessions", help="Saved chat sessions: list, show, search, rename, "
                                              "export, delete")
    sess_sub = sess_p.add_subparsers(dest="sessions_command", metavar="action")
    s_list = sess_sub.add_parser("list", help="Recent sessions, newest first")
    s_list.add_argument("--here", action="store_true", help="Only sessions started in this folder")
    s_list.add_argument("-n", "--limit", type=int, default=20)
    s_list.add_argument("--json", action="store_true", help="Print JSON")
    s_show = sess_sub.add_parser("show", help="Print a session's conversation")
    s_show.add_argument("id", help="Session id or a unique prefix (4+ characters)")
    s_show.add_argument("--tool-output", action="store_true", help="Include stored tool output")
    s_search = sess_sub.add_parser("search", help="Find sessions by title, folder or message text")
    s_search.add_argument("query", nargs="+")
    s_search.add_argument("-n", "--limit", type=int, default=20)
    s_rename = sess_sub.add_parser("rename", help="Give a session a title")
    s_rename.add_argument("id")
    s_rename.add_argument("title", nargs="+")
    s_export = sess_sub.add_parser("export", help="Write a session to a Markdown or JSON file")
    s_export.add_argument("id")
    s_export.add_argument("--format", choices=["md", "json"], default="md")
    s_export.add_argument("-o", "--output", default=None,
                          help="File to write (default: silvia-session-<id>.<format> here; - for stdout)")
    s_export.add_argument("--tool-output", action="store_true",
                          help="Markdown: include stored tool output")
    s_delete = sess_sub.add_parser("delete", help="Delete a session permanently (asks first)")
    s_delete.add_argument("id")
    s_delete.add_argument("--yes", "-y", action="store_true", help="Don't ask for confirmation")

    return p


def _safe_console() -> None:
    """Never crash on characters the console code page can't show.

    Model replies and tool output can contain any Unicode; a cp1252 console
    (or output piped to a file) would otherwise raise UnicodeEncodeError
    mid-reply.
    """
    import codecs
    try:
        codecs.lookup_error("silvia_fallback")
    except LookupError:
        codecs.register_error("silvia_fallback", _ascii_fallback)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="silvia_fallback")
        except (AttributeError, ValueError):
            pass


# Typography models emit that cp1252/ASCII can't show: print a look-alike, not "?".
_FALLBACK = {
    "\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u2007": " ", "\u2002": " ", "\u2003": " ",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2011": "-", "\u2010": "-",
    "\u2013": "-", "\u2014": "--", "\u2026": "...", "\u2192": "->", "\u2190": "<-",
    "\u2022": "*", "\u2713": "OK", "\u2717": "X", "\u00d7": "x",
}


def _ascii_fallback(err: UnicodeError):
    """Codec error handler: look-alike ASCII for common typography, else '?'."""
    bad = err.object[err.start:err.end]
    return "".join(_FALLBACK.get(ch, "?") for ch in bad), err.end


def main() -> None:
    _safe_console()
    parser = build_parser()
    args = parser.parse_args()

    # Apply global overrides
    import silvia.config as cfg
    if args.profile:
        cfg.EXECUTION_PROFILE = args.profile
    if cfg.EXECUTION_PROFILE not in cfg.EXECUTION_PROFILES:
        print(f"silvia: SILVIA_PROFILE={cfg.EXECUTION_PROFILE!r} is not an execution profile; "
              f"use one of: {', '.join(cfg.EXECUTION_PROFILES)}", file=sys.stderr)
        sys.exit(2)

    command = args.command or "chat"
    if (args.continue_session or args.resume is not None) and command != "chat":
        print("silvia: --continue and --resume are for chat: silvia --continue", file=sys.stderr)
        sys.exit(2)

    try:
        if command == "chat":
            asyncio.run(_cmd_chat(args))
        elif command == "run":
            sys.exit(asyncio.run(_cmd_run(args)))
        elif command == "server":
            sys.exit(_cmd_server())
        elif command == "status":
            asyncio.run(_cmd_status())
        elif command == "agents":
            sys.exit(asyncio.run(_cmd_agents(args)))
        elif command == "config":
            _cmd_config(args)
        elif command == "sessions":
            sys.exit(_cmd_sessions(args))
        elif command == "serve" or (command == "models" and args.models_command == "serve"):
            asyncio.run(_cmd_serve(args))
        elif command == "doctor":
            asyncio.run(_cmd_doctor())
        elif command == "models":
            asyncio.run(_cmd_models(args))
        elif command == "tools":
            _cmd_tools(args)
        elif command == "skills":
            asyncio.run(_cmd_skills(args))
        elif command == "benchmark":
            asyncio.run(_cmd_benchmark(args))
        elif command == "meta-harness":
            asyncio.run(_cmd_meta_harness(args))
        else:
            asyncio.run(_cmd_chat(args))
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(0)


# ── Commands ───────────────────────────────────────────────────────────────────

def stdin_is_interactive() -> bool:
    """True only when a person can type an answer.

    ``isatty()`` alone is wrong on Windows: NUL (``< /dev/null``, ``< NUL``)
    is a character device and reports True. There, also require a real console
    handle (GetConsoleMode succeeds).
    """
    import os
    stream = sys.stdin
    try:
        if stream is None or not stream.isatty():
            return False
        if os.name != "nt":
            return True
        import ctypes
        import msvcrt
        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = ctypes.c_ulong()
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
    except (OSError, ValueError, AttributeError):
        return False


def _ask(prompt: str) -> str:
    """Prompt on stderr, so stdout stays clean for the answer or --json."""
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line


def _make_approver(auto_yes: bool):
    """Approver for one-shot runs. --yes approves; an attached terminal is
    asked; with no terminal (piped, scheduled) the call is declined, so nothing
    runs unattended by accident."""
    async def approve(tool_name, arguments) -> bool:
        cmd = str(arguments.get("command", arguments))[:300]
        if auto_yes:
            print(f"  [approved by --yes] {tool_name}: {cmd}", file=sys.stderr)
            return True
        if not stdin_is_interactive():
            print(f"  [declined: no terminal to ask; pass --yes to allow] {tool_name}: {cmd}",
                  file=sys.stderr)
            return False
        loop = asyncio.get_running_loop()
        while True:
            try:
                ans = await loop.run_in_executor(
                    None, lambda: _ask(f"  SILVIA wants to run: {cmd}\n  Allow? [y/n]: "))
            except EOFError:
                return False
            ans = ans.strip().lower()
            if ans in ("y", "yes"):
                return True
            if ans in ("n", "no", ""):
                return False
    return approve


async def _cmd_run(args) -> int:
    """One task, no conversation: print the answer; exit 0 ok, 1 failed, 3 no model."""
    import json as _json
    import time as _time
    from silvia.cli.session import build_system_prompt
    from silvia.inference.base import ChatMessage
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task, TaskStatus
    from silvia.permissions.engine import get_permission_engine

    objective = " ".join(args.task).strip()
    mm = get_model_manager()
    avail = await mm.check_all()
    if args.model:
        role = ModelRole(args.model)
    else:
        role = ModelRole.WORKER if avail.get(ModelRole.WORKER) else ModelRole.ORCHESTRATOR
    if not avail.get(role):
        other = ModelRole.ORCHESTRATOR if role == ModelRole.WORKER else ModelRole.WORKER
        if args.model or not avail.get(other):
            print(f"No model available ({role.value} is offline). Start them with: "
                  "silvia models serve", file=sys.stderr)
            return 3
        role = other

    perm = get_permission_engine()
    perm.set_approver(_make_approver(args.yes))

    async def on_call(name, arguments):
        print(f"  -> {name} {str(arguments)[:120]}", file=sys.stderr)

    task = Task(objective=objective)
    t0 = _time.time()
    try:
        answer = await Harness(model_manager=mm).run(
            task,
            [ChatMessage.system(build_system_prompt(role.value)), ChatMessage.user(objective)],
            model_role=role,
            max_iterations=args.max_iterations,
            on_tool_call=on_call,
        )
    finally:
        perm.set_approver(None)
        await mm.close_all()
    ok = task.status != TaskStatus.FAILED and not answer.startswith("Error:")
    if args.json:
        print(_json.dumps({
            "ok": ok, "model": role.value, "answer": answer,
            "seconds": round(_time.time() - t0, 1),
            "tool_calls": [{"tool": c.tool_name, "ok": c.success} for c in task.tool_calls],
        }, indent=2))
    else:
        print(answer)
    return 0 if ok else 1


def _cmd_server() -> int:
    print(
        "SILVIA has no persistent background service yet.\n"
        "  - The CLI runs SILVIA in-process: use `silvia`, `silvia chat` or `silvia run`.\n"
        "  - The inference servers are separate: `silvia models serve` starts them and\n"
        "    `silvia models status` shows which are online.\n"
        "  - The CMD-CTR FastAPI backend (backend/) is a different application.\n"
        "A SILVIA service (start/stop/status) is planned for the standalone-install phase."
    )
    return 2


async def _cmd_status() -> None:
    import os
    from silvia import __version__, config as cfg
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole

    mm = get_model_manager()
    avail = await mm.check_all()
    reg = mm.registry()
    print(f"SILVIA {__version__}  profile={cfg.EXECUTION_PROFILE}")
    for role in ModelRole:
        spec = reg.get(role)
        ok = avail.get(role, False)
        mark = "online " if ok else ("off    " if role == ModelRole.ROUTER else "OFFLINE")
        ctx = f", context {mm.context_length(role):,}" if ok else ""
        print(f"  {mark} {role.value:13} {spec.display_name}  ({spec.base_url}{ctx})")
    print(f"  workspace      {os.getcwd()}")
    print(f"  read roots     {'; '.join(str(r) for r in cfg.FS_READ_ROOTS)}")
    print(f"  write roots    {'; '.join(str(r) for r in cfg.FS_WRITE_ROOTS)}")
    print(f"  approval for   {', '.join(sorted(cfg.CONFIRM_TOOLS)) or 'nothing'}")
    print(f"  home           {cfg.SILVIA_HOME}")
    await mm.close_all()


async def _cmd_agents(args) -> int:
    from silvia.cli import display as d
    from silvia.orchestration.agent_manager import AGENT_PROFILES, subagent_tool_names

    sub = getattr(args, "agents_command", None) or "list"
    if sub == "list":
        d.section(f"Subagent profiles ({len(AGENT_PROFILES)})")
        rows = []
        for name, c in AGENT_PROFILES.items():
            tools = subagent_tool_names(c)
            rows.append([name, c.role.value, str(c.max_tool_calls),
                         ", ".join(tools) if tools else "(no tools)"])
        d.table(["Profile", "Tier", "Max calls", "Tools"], rows)
        print("\nThe orchestrator delegates to these with its `delegate` tool.")
        return 0

    from silvia.inference.model_manager import get_model_manager
    from silvia.permissions.engine import get_permission_engine
    from silvia.tools.coordination import delegate
    mm = get_model_manager()
    await mm.check_all()
    perm = get_permission_engine()
    perm.set_approver(_make_approver(False))
    try:
        report = await delegate(args.profile, " ".join(args.task))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        perm.set_approver(None)
        await mm.close_all()
    print(report)
    return 1 if 'state="failed"' in report else 0


def _cmd_config(args) -> None:
    import silvia.config as cfg
    sub = getattr(args, "config_command", None) or "show"
    if sub == "paths":
        rows = [
            ("code (package)", cfg.PACKAGE_DIR, "read-only once installed"),
            ("home", cfg.SILVIA_HOME, "set with SILVIA_HOME"),
            ("config file", cfg.ENV_FILE, "exists" if cfg.ENV_FILE.exists() else "not present"),
            ("skills", cfg.SKILLS_DIR, "SILVIA_SKILLS_DIR"),
            ("runtime data", cfg.RUNTIME_DIR, "SILVIA_RUNTIME_DIR"),
            ("TUI log", cfg.RUNTIME_DIR / "tui.log", "SILVIA_LOG_LEVEL"),
            ("chat sessions", cfg.RUNTIME_DIR / "sessions.db",
             "SILVIA_SESSIONS" + ("" if cfg.SESSIONS_ENABLED else ": off")),
            ("benchmark results", cfg.BENCHMARK_RESULTS_DIR, ""),
            ("meta-harness", cfg.META_HARNESS_DIR, ""),
            ("model cache", cfg._LLAMA_CACHE, "LLAMA_CACHE, managed by llama.exe"),
        ]
        for name, path, note in rows:
            print(f"  {name:18} {path}" + (f"   [{note}]" if note else ""))
        return
    settings = [
        ("SILVIA_PROFILE", cfg.EXECUTION_PROFILE),
        ("SILVIA_TEMPERATURE", cfg.TEMPERATURE),
        ("SILVIA_CONFIRM_TOOLS", ",".join(sorted(cfg.CONFIRM_TOOLS))),
        ("SILVIA_TOOL_RESULT_CHARS", cfg.TOOL_RESULT_CHAR_LIMIT),
        ("MAX_ITERATIONS", cfg.MAX_ITERATIONS),
        ("MAX_TOOL_CALLS", cfg.MAX_TOOL_CALLS),
        ("POLYSTRATA_BASE_URL", cfg.POLYSTRATA_BASE_URL),
        ("MODEL_ORCHESTRATOR", cfg.MODEL_ORCHESTRATOR),
        ("LLAMACPP_WORKER_URL", cfg.LLAMACPP_WORKER_URL),
        ("MODEL_WORKER", cfg.MODEL_WORKER),
        ("LLAMACPP_ROUTER_URL", cfg.LLAMACPP_ROUTER_URL),
        ("MODEL_ROUTER", cfg.MODEL_ROUTER),
        ("CTX_WORKER", cfg.CTX_WORKER),
        ("FS_READ_ROOTS", ";".join(str(r) for r in cfg.FS_READ_ROOTS)),
        ("FS_WRITE_ROOTS", ";".join(str(r) for r in cfg.FS_WRITE_ROOTS)),
        ("SEARXNG_URL", cfg.SEARXNG_URL or "(not set: web search off)"),
        ("SILVIA_LOG_LEVEL", cfg.LOG_LEVEL),
        ("SILVIA_SESSIONS", "on" if cfg.SESSIONS_ENABLED else "off"),
        ("SILVIA_SESSION_TOOL_CHARS", cfg.SESSION_TOOL_CHARS),
        ("SILVIA_SESSION_RESTORE_TOKENS", cfg.SESSION_RESTORE_TOKENS),
    ]
    print(f"Settings (variable = value). Set them in {cfg.ENV_FILE} or the environment:")
    for k, v in settings:
        print(f"  {k:26} {v}")


def _session_to_open(args) -> tuple[str | None, bool]:
    """(session id to resume, open the picker?) from --continue / --resume."""
    if getattr(args, "continue_session", False):
        from silvia.sessions import get_session_store
        store = get_session_store()
        cwd = os.getcwd()
        for scope in (cwd, None):
            for s in store.list(limit=20, cwd=scope):
                if s.messages and not s.owned_by_other():
                    return s.id, False
        print("(no saved session to continue; starting a new one)", file=sys.stderr)
        return None, False
    ref = getattr(args, "resume", None)
    if ref is None:
        return None, False
    return (ref, False) if ref else (None, True)


async def _cmd_chat(args) -> None:
    import silvia.config as cfg
    if (getattr(args, "continue_session", False) or getattr(args, "resume", None) is not None) \
            and not cfg.SESSIONS_ENABLED:
        print("silvia: sessions are turned off (SILVIA_SESSIONS=0); nothing to resume", file=sys.stderr)
        sys.exit(2)
    ref, pick = _session_to_open(args)
    if not getattr(args, "plain", False) and not getattr(args, "stream", False):
        reason = None
        try:
            from silvia.tui.app import SilviaTUI, interface_unavailable_reason
            reason = interface_unavailable_reason()
        except ImportError as e:  # prompt_toolkit / rich missing
            reason = f"interface libraries missing ({e.name}); pip install -e ."
        if reason is None:
            await SilviaTUI(model_override=getattr(args, "model", None), resume=ref,
                            pick_session=pick).run()
            return
        if not os.environ.get("SILVIA_PLAIN") and "not a terminal" not in reason:
            print(f"(plain chat: {reason})", file=sys.stderr)
    from silvia.cli.session import ChatSession
    session = ChatSession(
        stream=getattr(args, "stream", False),
        model_override=getattr(args, "model", None),
    )
    session.start_recording()
    if pick:
        ref = _pick_session_plain()
        if ref is None:
            return
    if ref:
        if not _resume_plain(session, ref, getattr(args, "model", None)):
            sys.exit(1)
    await session.run()


def _pick_session_plain() -> str | None:
    """`--resume` with no id in the line-based chat: a numbered list."""
    from silvia.sessions import age, get_session_store
    sessions = [s for s in get_session_store().list(limit=15) if s.messages]
    if not sessions:
        print("No saved sessions yet.", file=sys.stderr)
        return None
    for i, s in enumerate(sessions, 1):
        print(f"  {i:2}. {s.display_title[:60]}  ({s.short_id}, {age(s.updated)}, {s.messages} messages, {s.cwd})")
    if not stdin_is_interactive():
        print("silvia: choose one with: silvia --resume <id>", file=sys.stderr)
        return None
    try:
        answer = input("Resume which session? [number, Enter to cancel] ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if answer.isdigit() and 1 <= int(answer) <= len(sessions):
        return sessions[int(answer) - 1].id
    return None


def _resume_plain(session, ref: str, cli_model: str | None) -> bool:
    from silvia.cli import display as d
    from silvia.sessions import SessionError
    try:
        restored = session.resume(ref)
    except SessionError as e:
        d.error(str(e))
        return False
    if cli_model:
        session.set_model_override(cli_model)
    session.intro.append(lambda: _show_resumed_plain(restored))
    return True


def _show_resumed_plain(restored) -> None:
    from silvia.cli import display as d
    info = restored.info
    d.section(f"Resumed: {info.display_title} ({info.short_id}, {info.messages} messages)")
    # The last few exchanges, so the conversation can be picked up.
    shown = [e for e in restored.entries if e.kind in ("user", "assistant")][-6:]
    for e in shown:
        who = "You" if e.kind == "user" else "SILVIA"
        text = " ".join(e.text.split())
        print(f"  {who}: {text[:300]}{'...' if len(text) > 300 else ''}")
    print()
    d.info("Earlier tool calls are history only: nothing is run again, and approvals are not carried over.")
    if restored.other_cwd:
        d.warn(f"This session was started in {restored.other_cwd}; you are in {os.getcwd()}.")
    if restored.interrupted_request:
        d.warn(f"The last request did not finish and was not run again: {restored.interrupted_request[:200]}")
    if restored.unfinished_subagents or restored.unfinished_tools:
        d.warn("Work that had not finished (subagents, background commands) is not running now.")
    print()


def _cmd_sessions(args) -> int:  # noqa: C901 - one branch per action
    import json
    from pathlib import Path
    from silvia.sessions import SessionError, age, export, get_session_store
    action = getattr(args, "sessions_command", None) or "list"
    try:
        store = get_session_store()
        if action == "list":
            rows = [s for s in store.list(limit=args.limit if hasattr(args, "limit") else 20,
                                          cwd=os.getcwd() if getattr(args, "here", False) else None)]
            if getattr(args, "json", False):
                print(json.dumps([{
                    "id": s.id, "title": s.title, "cwd": s.cwd, "created": s.created, "updated": s.updated,
                    "messages": s.messages, "model_override": s.model_override, "route_mode": s.route_mode,
                    "last_model": s.last_model, "interrupted": s.interrupted,
                    "open_elsewhere": s.owned_by_other()} for s in rows], indent=2))
                return 0
            _print_sessions(rows)
            return 0
        if action == "search":
            q = " ".join(args.query)
            hits = store.search(q, limit=args.limit)
            if not hits:
                print(f"No sessions match '{q}'.")
                return 1
            _print_sessions([s for s, _ in hits], {s.id: snip for s, snip in hits})
            return 0
        if action == "show":
            s = store.get(args.id)
            print(export.to_markdown(s, store.entries(s.id), tool_output=args.tool_output), end="")
            return 0
        if action == "rename":
            s = store.rename(args.id, " ".join(args.title))
            print(f"Renamed {s.short_id}: {s.title}")
            return 0
        if action == "export":
            s = store.get(args.id)
            entries = store.entries(s.id)
            text = (export.to_json(s, entries) if args.format == "json"
                    else export.to_markdown(s, entries, tool_output=args.tool_output))
            if args.output == "-":
                print(text, end="")
                return 0
            path = Path(args.output or f"silvia-session-{s.short_id}.{args.format}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"Exported {s.messages} messages to {path.resolve()}")
            return 0
        if action == "delete":
            s = store.get(args.id)
            if not args.yes:
                if not stdin_is_interactive():
                    print("silvia: deleting needs confirmation: add --yes", file=sys.stderr)
                    return 2
                answer = input(f"Delete session {s.short_id} '{s.display_title}' ({s.messages} messages, "
                               f"{age(s.updated)})? This cannot be undone. [y/N] ").strip().lower()
                if answer not in ("y", "yes"):
                    print("Not deleted.")
                    return 1
            store.delete(s.id)
            print(f"Deleted session {s.short_id}.")
            return 0
    except SessionError as e:
        print(f"silvia: {e}", file=sys.stderr)
        return 1
    print(f"silvia: unknown sessions action {action}", file=sys.stderr)
    return 2


def _print_sessions(rows, snippets: dict | None = None) -> None:
    from silvia.sessions import age
    if not rows:
        print("No saved sessions yet. Chat conversations are saved from their first request.")
        return
    for s in rows:
        flags = []
        if s.owned_by_other():
            flags.append("open in another SILVIA")
        elif s.interrupted:
            flags.append("interrupted")
        model = s.last_model or s.last_role or "-"
        print(f"{s.short_id}  {age(s.updated):>11}  {s.messages:>4} msg{'s' if s.messages != 1 else ' '}  "
              f"{model[:24]:<24}  "
              f"{s.display_title[:50]}{'  [' + ', '.join(flags) + ']' if flags else ''}")
        print(f"{'':10}{s.cwd}")
        if snippets and snippets.get(s.id):
            print(f"{'':10}match: {snippets[s.id]}")


async def _cmd_serve(args) -> None:
    import subprocess
    import time
    from pathlib import Path
    from silvia.cli import display as d

    scripts_dir = Path(__file__).parent.parent.parent / "scripts"

    import os
    if os.name != "nt":
        d.warn("The server launch scripts (scripts/*.bat) are Windows-only.")
        d.info("On Linux/WSL start the servers yourself (e.g. llama-server on port 8081,")
        d.info("PolyStrata on 8080), or point SILVIA at the Windows host with")
        d.info("LLAMACPP_WORKER_URL / POLYSTRATA_BASE_URL. Then: silvia status")
        return

    import silvia.config as cfg
    # llama.exe (the Windows app) runs one service at a time, in router mode:
    # the worker's service also serves the LFM2.5-350M router model, loaded
    # next to the worker (no second service, no port 8082).
    skip_worker = getattr(args, "skip_worker", False)
    shared = cfg.LLAMACPP_ROUTER_URL.rstrip("/") == cfg.LLAMACPP_WORKER_URL.rstrip("/")
    with_router = not getattr(args, "skip_router", False) and not (skip_worker and shared)
    if getattr(args, "with_router", False):
        d.info("--with-router is no longer needed: the router is loaded by default.")

    servers = []
    if not getattr(args, "skip_ornith", False):
        servers.append(("Ornith 1.5 35B  (PolyStrata)", "start_polystrata.bat", 8080))
    if not skip_worker:
        servers.append(("LFM2.5-8B       (worker)    ", "start_worker.bat",     8081))

    if not servers and not with_router:
        d.warn("All servers skipped — nothing to start.")
        return

    d.section("Starting SILVIA Model Servers")
    if with_router and shared:
        d.info("Router LFM2.5-350M: served by the worker's llama service (port 8081), "
               "loaded next to the worker.")
    elif with_router:
        d.info(f"Router LFM2.5-350M: at {cfg.LLAMACPP_ROUTER_URL} (LLAMACPP_ROUTER_URL); "
               "start that server yourself.")
    elif getattr(args, "skip_router", False):
        d.info("Router skipped: requests use rule-based routing.")

    procs = []
    for label, bat, port in servers:
        bat_path = scripts_dir / bat
        if not bat_path.exists():
            d.error(f"Script not found: {bat_path}")
            continue
        d.status(f"[port {port}]  {label}")
        try:
            proc = subprocess.Popen(
                ["cmd", "/k", str(bat_path)],
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            procs.append((label, port, proc))
        except Exception as e:
            d.error(f"Failed to launch {bat}: {e}")

    if not procs and not with_router:
        return

    print()
    if procs:
        d.info(f"{len(procs)} server window(s) opened.")

    if not getattr(args, "wait", False):
        if with_router:
            d.info("The router model loads on the first request (about 2 s), or now with --wait.")
        d.info("Run 'silvia doctor' to check when they're ready.")
        d.info("(Pass --wait to poll automatically.)")
        return

    # ── Poll until all online or timeout ──────────────────────────────────────
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole

    timeout = getattr(args, "timeout", 120)
    poll_interval = 5
    deadline = time.monotonic() + timeout

    target_roles = set()
    if not getattr(args, "skip_ornith", False):
        target_roles.add(ModelRole.ORCHESTRATOR)
    if not getattr(args, "skip_worker", False):
        target_roles.add(ModelRole.WORKER)
    if with_router:
        target_roles.add(ModelRole.ROUTER)

    print()
    d.info(f"Waiting up to {timeout}s for servers to become ready...")
    mm = get_model_manager()

    while time.monotonic() < deadline:
        await asyncio.sleep(poll_interval)
        availability = await mm.check_all()
        online = {r for r in target_roles if availability.get(r, False)}
        waiting = target_roles - online

        status_parts = []
        for role in target_roles:
            ok = role in online
            status_parts.append(f"{'OK' if ok else '--'} {role.value}")
        d.status("  ".join(status_parts))

        if not waiting:
            print()
            if with_router:
                await _load_router(mm, d)
            d.info("All servers online.")
            return

    # Timeout
    print()
    availability = await mm.check_all()
    still_down = [r.value for r in target_roles if not availability.get(r, False)]
    d.warn(f"Timed out after {timeout}s. Still offline: {', '.join(still_down)}")
    d.info("Servers may still be loading (first run downloads models). Check the windows.")


async def _load_router(mm, d) -> bool:
    """Load the router model now (one tiny request), so the first chat
    message doesn't wait for it. Returns whether it answered."""
    from silvia.inference.base import ChatMessage
    from silvia.inference.model_registry import ModelRole
    try:
        await mm.client(ModelRole.ROUTER).chat([ChatMessage.user("Reply OK.")],
                                              temperature=0.0, max_tokens=1)
        d.status("OK router model loaded")
        return True
    except Exception as e:
        d.warn(f"Router model did not load: {e}. Requests use rule-based routing.")
        return False


async def _cmd_doctor() -> None:
    from silvia.cli import display as d
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole
    from silvia.tools.registry import get_tool_registry

    d.section("SILVIA Doctor")

    mm = get_model_manager()
    availability = await mm.check_all()

    d.section("Models")
    reg = mm.registry()
    rows = []
    for role in ModelRole:
        spec = reg.get(role)
        ok = availability.get(role, False)
        if ok:
            status = "OK online"
        elif role == ModelRole.ROUTER:
            status = "-- off (optional)"
        else:
            status = "XX offline"
        rows.append([role.value, spec.display_name, spec.base_url, status])
    d.table(["Role", "Model", "Endpoint", "Status"], rows)

    d.section("Tools")
    tool_reg = get_tool_registry()
    tools = tool_reg.list_tools()
    d.info(f"{len(tools)} tools registered")
    cats = {}
    for t in tools:
        cats.setdefault(t.category, 0)
        cats[t.category] += 1
    for cat, count in sorted(cats.items()):
        d.info(f"  {cat}: {count}")

    d.section("Skills")
    from silvia.skills.registry import get_skill_registry
    skill_reg = get_skill_registry()
    skills = skill_reg.list_skills()
    d.info(f"{len(skills)} skills installed")

    d.section("Configuration")
    import silvia.config as cfg
    d.info(f"Profile: {cfg.EXECUTION_PROFILE}")
    d.info(f"PolyStrata: {cfg.POLYSTRATA_BASE_URL}")
    d.info(f"Worker: {cfg.LLAMACPP_WORKER_URL}")
    d.info(f"Router: {cfg.LLAMACPP_ROUTER_URL}")

    # The router model is optional (rule-based routing covers it), so only the
    # orchestrator and worker count towards "operational".
    core = [ModelRole.ORCHESTRATOR, ModelRole.WORKER]
    core_online = [r for r in core if availability.get(r, False)]
    print()
    if not any(availability.values()):
        d.error("No inference backends reachable. Start the model servers first.")
        d.info("See: silvia models serve  (or scripts/start_worker.bat, scripts/start_polystrata.bat)")
    elif len(core_online) == len(core):
        router_note = "" if availability.get(ModelRole.ROUTER) else " (router offline: rule-based routing)"
        d.info(f"All core models operational{router_note}.")
    elif core_online:
        missing = ", ".join(r.value for r in core if r not in core_online)
        d.warn(f"Running on {', '.join(r.value for r in core_online)} only; offline: {missing}.")
    else:
        d.warn("Only the router model is online; chat needs the worker or orchestrator.")


async def _cmd_models(args) -> None:
    from silvia.cli import display as d
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole

    sub = getattr(args, "models_command", None) or "list"
    mm = get_model_manager()

    if sub == "status":
        d.section("Model Status")
        availability = await mm.check_all()
        reg = mm.registry()
        for role in ModelRole:
            spec = reg.get(role)
            ok = availability.get(role, False)
            icon = "OK" if ok else ("--" if role == ModelRole.ROUTER else "XX")
            print(f"  {icon} {role.value:15} {spec.display_name}")
    else:
        d.section("Configured Models")
        reg = mm.registry()
        rows = []
        for spec in reg.all():
            rows.append([
                spec.role.value, spec.display_name, spec.backend.value,
                spec.base_url, str(spec.context_length),
            ])
        d.table(["Role", "Name", "Backend", "URL", "Context"], rows)


def _cmd_tools(args) -> None:
    from silvia.cli import display as d
    from silvia.tools.registry import get_tool_registry

    sub = getattr(args, "tools_command", None) or "list"
    if sub == "list":
        reg = get_tool_registry()
        cat_filter = getattr(args, "category", None)
        tools = reg.list_tools(category=cat_filter)
        d.section(f"Tools ({len(tools)})")
        rows = [[t.name, t.category, t.description[:60]] for t in sorted(tools, key=lambda t: t.name)]
        d.table(["Name", "Category", "Description"], rows)


async def _cmd_skills(args) -> None:
    from silvia.cli import display as d
    from silvia.skills.registry import get_skill_registry

    sub = getattr(args, "skills_command", None) or "list"
    reg = get_skill_registry()

    if sub == "list":
        skills = reg.list_skills()
        d.section(f"Installed Skills ({len(skills)})")
        if not skills:
            d.info("No skills installed. Use 'silvia skills import <path>' to add one.")
            return
        rows = [[s.name, s.version, s.description[:60]] for s in skills]
        d.table(["Name", "Version", "Description"], rows)

    elif sub == "import":
        source = args.source
        d.info(f"Importing skill from: {source}")
        force = getattr(args, "force", False)
        try:
            if source.startswith(("http://", "https://", "git@", "ssh://")):
                spec = reg.import_from_git(source, force=force)
            else:
                spec = reg.import_from_path(source, force=force)
        except Exception as e:
            d.error(f"Import failed: {e}")
            sys.exit(1)
        d.info(f"Installed: {spec.name} v{spec.version} -> {spec.source_path.parent}")
        for issue in spec.compatibility_issues():
            d.warn(issue)


def _load_run(ref: str) -> dict:
    """A benchmark result by run id or label (latest match)."""
    import json as _json
    from silvia import config as cfg
    files = sorted(cfg.BENCHMARK_RESULTS_DIR.glob("bench_*.json"), key=lambda f: f.stat().st_mtime)
    for f in reversed(files):
        data = _json.loads(f.read_text(encoding="utf-8"))
        if data.get("run_id") == ref or data.get("label") == ref or f.stem == ref:
            return data
    raise SystemExit(f"No benchmark run with id or label {ref!r}")


def _compare_two(before_ref: str, after_ref: str) -> None:
    from silvia.cli import display as d
    a, b = _load_run(before_ref), _load_run(after_ref)
    d.section(f"Benchmark: {a.get('label') or a['run_id']}  ->  {b.get('label') or b['run_id']}")
    ma, mb = a.get("metrics", {}), b.get("metrics", {})
    rows = [[k, str(ma.get(k)), str(mb.get(k))] for k in mb]
    d.table(["Metric", "Before", "After"], rows)

    def per_task(data):
        out: dict[str, list[bool]] = {}
        for t in data["tasks"]:
            out.setdefault(t["id"], []).append(bool(t["success"]))
        return out
    pa, pb = per_task(a), per_task(b)
    changed = [
        [tid, f"{sum(pa.get(tid, []))}/{len(pa.get(tid, []))}", f"{sum(v)}/{len(v)}"]
        for tid, v in pb.items() if sum(pa.get(tid, [])) * len(v) != sum(v) * len(pa.get(tid, [1]))
    ]
    if changed:
        print()
        d.table(["Task", "Before", "After"], changed)


async def _cmd_benchmark(args) -> None:
    from silvia.cli import display as d
    from silvia.benchmark.runner import BenchmarkRunner
    from silvia import config as cfg

    sub = getattr(args, "bench_command", None)
    if sub is None:
        print("usage: silvia benchmark {run,compare} ...  (see: silvia benchmark -h)")
        return

    if sub == "run":
        d.section("Benchmark")
        d.info("Checking model availability...")
        from silvia.inference.model_manager import get_model_manager
        mm = get_model_manager()
        await mm.check_all()

        runner = BenchmarkRunner(
            model_role=getattr(args, "model", None),
            repeat=getattr(args, "repeat", 1),
            label=getattr(args, "label", ""),
        )
        cats = getattr(args, "categories", None)
        task_ids = getattr(args, "tasks", None)

        async def progress(msg: str):
            d.status(msg)

        result = await runner.run(task_ids=task_ids, categories=cats, progress_callback=progress)

        print()
        d.section("Results")
        print(f"  Pass rate: {result.passed}/{result.total} ({result.success_rate:.1%})")
        print(f"  Avg time:  {result.avg_duration:.1f}s")
        print()
        for k, v in result.metrics().items():
            print(f"  {k:22} {v}")
        print()
        for cat, info in result.by_category().items():
            icon = "OK" if info["rate"] >= 0.8 else "XX"
            print(f"  {icon} {cat}: {info['passed']}/{info['total']}")
        print()
        saved = cfg.BENCHMARK_RESULTS_DIR / f"bench_{result.run_id}.json"
        d.info(f"Results saved to {saved}")

    elif sub == "compare" and len(getattr(args, "runs", []) or []) == 2:
        _compare_two(*args.runs)

    elif sub == "compare":
        d.section("Benchmark Comparison")
        import json as _json
        from silvia import config as cfg
        results_dir = cfg.BENCHMARK_RESULTS_DIR
        if not results_dir.exists():
            d.info("No benchmark results found. Run 'silvia benchmark run' first.")
            return
        files = sorted(results_dir.glob("bench_*.json"))[-5:]
        for f in files:
            data = _json.loads(f.read_text())
            rate = data.get("success_rate", 0)
            icon = "OK" if rate >= 0.8 else "·"
            print(f"  {icon} {f.stem}: {rate:.1%} ({data.get('passed',0)}/{data.get('total',0)})")


async def _cmd_meta_harness(args) -> None:
    from silvia.cli import display as d
    from silvia.meta_harness.experiment import MetaHarness, ExperimentStatus
    from silvia.inference.model_manager import get_model_manager

    sub = getattr(args, "meta_command", None) or "status"
    mh = MetaHarness()

    if sub == "run":
        d.section("Meta-Harness Optimization")
        d.info("Checking model availability...")
        mm = get_model_manager()
        await mm.check_all()

        iterations = getattr(args, "iterations", None)

        async def progress(msg: str):
            d.status(msg)

        experiments = await mh.run(max_iterations=iterations, progress_callback=progress)

        print()
        d.section("Experiment Results")
        for exp in experiments:
            icon = "OK" if exp.status == ExperimentStatus.ACCEPTED else "XX"
            print(f"  {icon} [{exp.experiment_id}] {exp.name}: "
                  f"{exp.baseline_score:.3f} → {exp.candidate_score:.3f} "
                  f"({exp.improvement:+.3f}) — {exp.notes[:60]}")

    elif sub == "status":
        d.section("Meta-Harness History")
        history = mh.history()
        if not history:
            d.info("No experiments run yet. Use 'silvia meta-harness run' to start.")
            return
        for h in history[-10:]:
            icon = "OK" if h["status"] == "accepted" else ("XX" if h["status"] == "rejected" else "·")
            print(f"  {icon} [{h['experiment_id']}] {h['name']}: "
                  f"score {h['baseline_score']:.3f}→{h['candidate_score']:.3f} "
                  f"({h['improvement']:+.3f})")

    elif sub == "promote":
        exp_id = args.experiment_id
        result = mh.promote(exp_id)
        d.info(result)

    elif sub == "rollback":
        exp_id = args.experiment_id
        result = mh.rollback(exp_id)
        d.info(result)
