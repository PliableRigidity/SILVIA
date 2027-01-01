"""SILVIA's interactive terminal interface (prompt_toolkit + Rich).

A full-screen application: it takes over the terminal's viewport (the
alternate screen buffer, where the terminal has one), fills it, follows
resizes, and gives the previous shell screen back on exit. Layout, top to
bottom:

    transcript     startup block, then finished messages, tool lines and
                   replies; scrollable (PgUp/PgDn, Ctrl+Home/End, mouse wheel)
    ↓ indicator    when scrolled up: how many newer lines are below
    live area      streaming reply / thinking / running tools / subagents
    selector       approvals and menus, when one is open
    ──────────────
    › input        multi-line editor with history and /command completion
    ──────────────
    status bar     model · backend · route · context · agents · state · keys

It is a presentation layer only: it drives silvia.cli.session.Conversation
and draws what the event bus (silvia.events) reports. Permission checks stay
in the permission engine; this only supplies the approval prompt.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition, has_completions, is_done
from prompt_toolkit.formatted_text import ANSI, FormattedText
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from prompt_toolkit.key_binding.defaults import load_key_bindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.margins import ScrollbarMargin
from prompt_toolkit.layout.menus import CompletionsMenuControl
from prompt_toolkit.layout.scrollable_pane import ScrollOffsets
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import SearchToolbar
from rich.console import Group
from rich.text import Text

from silvia.events import get_event_bus

from . import commands as cmds
from . import render as r
from .state import LiveState, summarize_args
from .transcript import BLANK, Transcript

log = logging.getLogger(__name__)
G = r.G


@dataclass
class Selector:
    title: str
    options: list[tuple[str, str]]          # (value, label)
    body: list[Any] = field(default_factory=list)   # str or (style, str)
    index: int = 0
    future: asyncio.Future | None = None
    opened: float = field(default_factory=time.monotonic)
    guard_s: float = 0.0                    # ignore keys right after opening
    # A searchable list: typing filters it (search(query) gives the options).
    search: Callable[[str], list[tuple[str, str]]] | None = None
    query: str = ""
    visible: int = 0                        # rows of options shown (0 = all)
    on_tab: Callable[[], None] | None = None
    hint: str = ""

    def ready(self) -> bool:
        return time.monotonic() - self.opened >= self.guard_s

    def refilter(self) -> None:
        if self.search:
            self.options = self.search(self.query)
            self.index = 0

    def move(self, n: int) -> None:
        if self.options:
            self.index = max(0, min(len(self.options) - 1, self.index + n)) if abs(n) > 1 else (
                (self.index + n) % len(self.options))


class SilviaTUI:
    LIVE_MAX_FRACTION = 0.45

    def __init__(self, *, model_override: str | None = None, resume: str | None = None,
                 pick_session: bool = False) -> None:
        from silvia import config as cfg
        from silvia.cli.session import Conversation
        self.cfg = cfg
        self.conv = Conversation(model_override=model_override)
        self.state = LiveState()
        self.models: list[dict[str, Any]] = []
        self.log_path = cfg.RUNTIME_DIR / "tui.log"
        self._turn: asyncio.Task | None = None
        self._queue: list[str] = []
        self._selector: Selector | None = None
        self._ask: tuple[str, asyncio.Future] | None = None   # free-text ask_user
        self.transcript = Transcript(self._render_item)
        self._last_ctrl_c = 0.0
        self._md_cache: tuple[tuple, str] = ((), "")
        self._unsubscribe = None
        self.app: Application | None = None
        self.input_buffer: Buffer | None = None
        self._cli_model = model_override
        self._resume_ref = resume           # --continue / --resume <id>
        self._pick_session = pick_session   # --resume without an id

    # ── Setup ─────────────────────────────────────────────────────────────────

    def _setup_logging(self) -> None:
        """Log to a file: anything written to the terminal would tear the layout."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        root = logging.getLogger()
        for h in list(root.handlers):
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
                root.removeHandler(h)
        fh = logging.FileHandler(self.log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(fh)
        root.setLevel(getattr(logging, str(self.cfg.LOG_LEVEL).upper(), logging.INFO))
        logging.captureWarnings(True)   # a warning on stderr would tear the screen too

    async def refresh_models(self) -> None:
        from silvia.inference.model_registry import ModelRole
        mm = self.conv._mm
        avail = await mm.check_all()
        self.models = []
        for role in (ModelRole.ORCHESTRATOR, ModelRole.WORKER, ModelRole.ROUTER):
            spec = mm.registry().get(role)
            backend = {"polystrata": "PolyStrata", "llamacpp": "llama.cpp"}.get(
                spec.backend.value, spec.backend.value)
            port = spec.base_url.split("://", 1)[-1].split("/", 1)[0]
            self.models.append({
                "role": role.value, "name": spec.display_name or spec.id, "backend": backend,
                "endpoint": port, "online": bool(avail.get(role)),
                "context": mm.context_length(role) if avail.get(role) else 0,
            })

    def startup_renderable(self):
        from silvia import __version__
        return r.startup_block(__version__, os.getcwd(), self.cfg.EXECUTION_PROFILE, self.models,
                               self.conv.route_mode, self.conv.model_override)

    def _backend_of(self, role: str | None) -> str:
        for m in self.models:
            if m["role"] == role:
                return m["backend"]
        return ""

    # ── Output ────────────────────────────────────────────────────────────────

    def print(self, *renderables) -> None:
        """Add finished output to the transcript (the scrollable conversation)."""
        for x in renderables:
            self.transcript.append(x)
        if self.app:
            self.app.invalidate()

    @staticmethod
    def _render_item(item, width: int) -> str:
        # Groups and Markdown end with a newline; console.print would not show
        # it as an extra empty line, so neither does the transcript.
        text = r.to_ansi(item, width)
        return text[:-1] if text.endswith("\n") else text

    def transcript_text(self, width: int = 100) -> str:
        """The transcript as plain text (tests, captures)."""
        import io
        out = io.StringIO()
        c = r.make_console(file=out, width=width)
        for item in self.transcript.items:
            if item is BLANK:
                c.print()
            else:
                c.print(item)
        return out.getvalue()

    def _on_event(self, ev) -> None:
        self.state.handle(ev)
        for kind, payload in self.state.take_commits():
            item = self._render_commit(kind, payload)
            if item is not None:
                self.print(item)
        if self.app:
            self.app.invalidate()

    def _render_commit(self, kind: str, p):
        if kind == "route":
            return r.route_line(p)
        if kind == "text":
            return r.interim_text(p)
        if kind == "tool":
            sa = self.state.subagents.get(p.source)
            return r.tool_line(p, indent="  " if sa else "", label=sa.profile if sa else "")
        if kind == "subagent_spawn":
            return r.subagent_spawn_line(p)
        if kind == "subagent_result":
            return r.subagent_result_line(*p)
        return r.notice_line(kind, p)

    # ── Live area (bottom, redrawn) ───────────────────────────────────────────

    def _width(self) -> int:
        try:
            return self.app.output.get_size().columns
        except Exception:
            return 80

    def _live_max(self) -> int:
        try:
            rows = self.app.output.get_size().rows
        except Exception:
            rows = 24
        return max(3, int(rows * self.LIVE_MAX_FRACTION))

    def _spin(self) -> str:
        frames = G.spinner
        return frames[int(time.monotonic() * 10) % len(frames)]

    def _stream_ansi(self, width: int) -> str:
        key = (len(self.state.stream_text), width)
        if self._md_cache[0] != key:
            self._md_cache = (key, r.to_ansi(r.interim_text(self.state.stream_text), width))
        return self._md_cache[1]

    def _live_text(self):
        s, w = self.state, self._width()
        parts: list[str] = []
        if s.busy and s.stream_text.strip():
            parts.append(self._stream_ansi(w).rstrip("\n"))
        lines: list[Text] = []
        if s.busy:
            if s.status == "routing":
                lines.append(Text(f"{self._spin()} routing", style="accent"))
            elif s.status in ("thinking", "streaming") and not s.running_tools:
                t = Text(f"{self._spin()} ", style="accent")
                t.append("writing" if s.status == "streaming" else "thinking", style="accent")
                if s.reasoning and s.status == "thinking":
                    tail = " ".join(s.reasoning.split())[-(w - 20):]
                    t.append(f"  {tail}", style="dim italic")
                lines.append(t)
            for rec in s.running_tools:
                sa = s.subagents.get(rec.source)
                t = Text(f"{'  ' if sa else ''}{self._spin()} ", style="accent")
                if sa:
                    t.append(sa.profile + " ", style="agent")
                t.append(rec.name, style="bold")
                arg = summarize_args(rec.name, rec.arguments, max(20, w - 30))
                if arg:
                    t.append("  " + arg, style="tool")
                t.append(f"  {time.monotonic() - rec.started:.0f}s", style="dim")
                lines.append(t)
            for sa in s.active_subagents:
                t = Text(f"  {G.agent} {sa.profile} ", style="agent")
                t.append(f"({sa.agent_id}) {sa.current or 'starting'}", style="dim")
                t.append(f" {G.sep} {sa.tool_calls} tools", style="dim")
                lines.append(t)
        if self._queue:
            lines.append(Text(f"  {len(self._queue)} message(s) queued: they run after this one",
                              style="dim"))
        if self._ask:
            lines.append(Text(f"{G.agent} SILVIA asks: {self._ask[0]}", style="warn"))
            lines.append(Text("  type your answer and press Enter", style="dim"))
        if lines:
            parts.append(r.to_ansi(Group(*lines), w).rstrip("\n"))
        text = "\n".join(p for p in parts if p)
        rows = text.split("\n")
        cap = self._live_max()
        if len(rows) > cap:                      # keep the newest lines
            text = "\n".join(rows[-cap:])
        return ANSI(text)

    def _has_live(self) -> bool:
        return self.state.busy or bool(self._queue) or self._ask is not None

    def _below_text(self):
        n = self.transcript.offset
        return FormattedText([("class:scroll",
                               f" {G.down} {n} newer line{'s' if n != 1 else ''} below "
                               f"{G.sep} PgDn scrolls down {G.sep} Ctrl+End jumps to the end")])

    # ── Status bar ────────────────────────────────────────────────────────────

    def _status_text(self):
        s, w = self.state, self._width()
        role = s.role if s.busy and s.role else (self.conv.model_override or (s.role or "auto"))
        model = ""
        if s.busy and s.model:
            model = s.model
        else:
            for m in self.models:
                if m["role"] == role:
                    model = m["name"]
        state = {"idle": "ready", "routing": "routing", "thinking": "thinking",
                 "streaming": "writing", "tool": "running tools", "approval": "waiting for you"}
        status = "waiting for you" if self._selector else state.get(s.status, s.status)
        if s.busy:
            status += f" {time.monotonic() - s.turn_started:.0f}s"
        segs = [  # (text, style, priority: lower is dropped first)
            (f" {G.dot_on} {role}", "class:status.brand", 9),
            (f" {model.split(' (')[0]}" if model else "", "class:status", 3),
            (f" {G.sep} {self._backend_of(role)}" if self._backend_of(role) else "", "class:status", 4),
            (f" {G.sep} route {self.conv.route_mode}", "class:status", 5),
            (f" {G.sep} ctx {r.k_tokens(s.ctx_used)}/{r.k_tokens(s.ctx_limit)}"
             if s.ctx_limit and s.ctx_used else "", "class:status", 6),
            (f" {G.sep} subagents {len(s.active_subagents)} running"
             + (f", {len(s.queued_subagents)} queued" if s.queued_subagents else "")
             if s.active_subagents or s.queued_subagents else "", "class:status", 7),
            (f" {G.sep} {status}", "class:status.state", 8),
        ]
        keys = ("  ^C interrupt  ^O details  /help" if s.busy
                else "  PgUp scroll  ^O details  /help  ^D exit")
        segs.append((keys, "class:status.keys", 2))
        while sum(len(t) for t, _, _ in segs) > w and len(segs) > 1:
            drop = min((i for i, x in enumerate(segs) if x[0]), key=lambda i: segs[i][2], default=None)
            if drop is None:
                break
            segs.pop(drop)
        used = sum(len(t) for t, _, _ in segs)
        out = [(st, t) for t, st, _ in segs if t]
        out.append(("class:status", " " * max(0, w - used)))
        return FormattedText(out)

    # ── Selector (approvals and menus) ────────────────────────────────────────

    async def select(self, title: str, options: list[tuple[str, str]], *, default: str | None = None,
                     body: list[Any] | None = None, guard_s: float = 0.0,
                     search: Callable[[str], list[tuple[str, str]]] | None = None, query: str = "",
                     visible: int = 0, on_tab: Callable[[], None] | None = None, hint: str = ""):
        """Show a menu above the input; returns the chosen value, or None on Esc.

        With ``search``, typing filters the list (``search(query)`` returns the
        options) and ``visible`` rows are shown at a time. A label may have
        more than one line: the rest are shown dimmed under the first."""
        if self.app is None:
            return None
        while self._selector is not None:          # one at a time
            await asyncio.sleep(0.05)
        if search is not None:
            options = search(query)
        idx = next((i for i, (v, _) in enumerate(options) if v == default), 0)
        sel = Selector(title, options, body or [], idx, asyncio.get_running_loop().create_future(),
                       guard_s=guard_s, search=search, query=query, visible=visible,
                       on_tab=on_tab, hint=hint)
        self._selector = sel
        self.app.invalidate()
        try:
            return await sel.future
        finally:
            self._selector = None
            self.app.invalidate()

    def _selector_text(self):
        sel = self._selector
        if sel is None:
            return FormattedText([])
        frags: list[tuple[str, str]] = [("class:sel.title", sel.title + "\n")]
        for b in sel.body:
            style, line = b if isinstance(b, tuple) else ("class:sel.body", b)
            frags.append((style, "  " + line + "\n"))
        if sel.search is not None:
            frags.append(("class:sel.body", "  search: "))
            frags.append(("class:sel.cmd", sel.query))
            frags.append(("class:sel.hint", "_\n" if sel.query else "_  (type to filter)\n"))
        first, last = 0, len(sel.options)
        if sel.visible and last > sel.visible:
            first = max(0, min(sel.index - sel.visible // 2, last - sel.visible))
            last = first + sel.visible
        if first:
            frags.append(("class:sel.hint", f"    {G.up} {first} more\n"))
        for i in range(first, last):
            label = sel.options[i][1]
            on = i == sel.index
            head, *rest = label.split("\n")
            frags.append(("class:sel.on" if on else "class:sel.off",
                          f"{G.prompt if on else '  '}{head}\n"))
            for line in rest:
                frags.append(("class:sel.hint", f"    {line}\n"))
        if last < len(sel.options):
            frags.append(("class:sel.hint", f"    {G.down} {len(sel.options) - last} more\n"))
        if not sel.options:
            frags.append(("class:sel.body", "  (nothing matches)\n"))
        keys = f"  Up/Down choose {G.sep} Enter confirm {G.sep} Esc cancel"
        if sel.hint:
            keys += f" {G.sep} {sel.hint}"
        frags.append(("class:sel.hint", keys))
        return FormattedText(frags)

    def _resolve(self, value) -> None:
        sel = self._selector
        if sel and sel.future and not sel.future.done():
            sel.future.set_result(value)

    async def approve(self, tool_name: str, arguments: dict) -> bool:
        """Approval prompt for the permission engine (it still decides what to ask)."""
        if tool_name in self.conv._always_allowed:
            return True
        body: list[Any] = []
        if tool_name == "execute_command":
            body.append(("class:sel.cmd", arguments.get("command", "")))
            wd = os.path.abspath(arguments.get("working_directory") or ".")
            scope = f"in {wd}"
            if arguments.get("background"):
                scope += f" {G.sep} in the background"
            elif arguments.get("timeout"):
                scope += f" {G.sep} timeout {arguments['timeout']}s"
            body.append(scope)
        else:
            path = arguments.get("path") or arguments.get("file_path")
            if path:
                body.append(("class:sel.cmd", os.path.abspath(path)))
            shown = {k: v for k, v in arguments.items() if k not in ("path", "file_path")}
            for k, v in list(shown.items())[:4]:
                v = " ".join(str(v).split())
                body.append(f"{k}: {v[:100]}{G.ellipsis if len(v) > 100 else ''}")
        options = [("yes", "Yes, run it"),
                   ("always", f"Yes, and don't ask again for {tool_name} this session"),
                   ("no", "No, and tell SILVIA what to do instead")]
        prev, self.state.status = self.state.status, "approval"
        try:
            choice = await self.select(f"SILVIA wants to use {tool_name}", options,
                                       default="yes", body=body, guard_s=0.5)
        finally:
            self.state.status = prev
        if choice == "always":
            self.conv._always_allowed.add(tool_name)
        return choice in ("yes", "always")

    async def ask_user(self, question: str, choices: list[str] | None) -> str:
        """The model's ask_user tool, answered in the interface."""
        if choices:
            opts = [(c, c) for c in choices]
            pick = await self.select(f"SILVIA asks: {question}", opts)
            if pick is None:
                raise RuntimeError("The user dismissed the question without answering.")
            return pick
        fut = asyncio.get_running_loop().create_future()
        self._ask = (question, fut)
        self.app.invalidate()
        try:
            return await fut
        finally:
            self._ask = None

    # ── Sessions ──────────────────────────────────────────────────────────────

    def new_screen(self, *items) -> None:
        """Start the transcript again: startup block, then ``items``."""
        self.transcript.clear()
        self.state.tools.clear()
        self.state.subagents.clear()
        self.state.ctx_used = 0
        self.print(self.startup_renderable(), BLANK, *items)

    def resume_session(self, ref: str, *, keep_cli_model: bool = False) -> bool:
        """Open a saved session: its conversation is drawn again and the model
        continues from it. Nothing from it is run again."""
        from silvia.sessions import SessionError
        from .replay import replay
        try:
            restored = self.conv.resume(ref)
        except SessionError as e:
            self.print(r.error_line(str(e)))
            return False
        if keep_cli_model and self._cli_model:
            self.conv.set_model_override(self._cli_model)   # --model wins over the saved choice
        items, tools = replay(restored.entries)
        self.new_screen(*items, BLANK, r.resumed_block(restored, self.conv))
        self.state.tools.extend(tools)
        if restored.interrupted_request and self.input_buffer is not None and not self.input_buffer.text:
            self.input_buffer.text = restored.interrupted_request
            self.input_buffer.cursor_position = len(restored.interrupted_request)
        return True

    # ── Input handling ────────────────────────────────────────────────────────

    def _submit(self, buf: Buffer) -> None:
        text = buf.text.strip()
        if not text:
            return
        buf.append_to_history()
        buf.reset()
        if self._ask is not None:
            self.print(r.user_message(text))
            if not self._ask[1].done():
                self._ask[1].set_result(text)
            return
        if text.startswith("/"):
            name, _, arg = text[1:].partition(" ")
            c = cmds.lookup(name)
            if c is None:
                self.print(r.error_line(f"unknown command /{name}. Type /help for the list."))
                return
            if self.state.busy and not c.usable_while_busy:
                self.print(r.error_line(f"/{c.name} has to wait until the current request finishes."))
                return
            asyncio.ensure_future(self._run_command(c, arg))
            return
        if self._turn is not None:
            self._queue.append(text)
            return
        self._start_turn(text)

    async def _run_command(self, c, arg: str) -> None:
        try:
            await c.handler(self, arg)
        except Exception as e:
            log.exception("command /%s failed", c.name)
            self.print(r.error_line(f"/{c.name} failed: {e}"))

    def _start_turn(self, text: str) -> None:
        self._turn = asyncio.ensure_future(self._run_turn(text))

    async def _run_turn(self, text: str) -> None:
        from silvia.cli.session import NoModelAvailable
        self.print(r.user_message(text))
        self.state.begin_turn()
        ticker = asyncio.ensure_future(self._tick())
        try:
            reply, who = await self.conv.respond(text, stream=True)
        except asyncio.CancelledError:
            if self.state.stream_text.strip():   # keep what was already shown
                self.print(r.interim_text(self.state.stream_text.strip()))
            self.print(r.info_line("Interrupted: this request was stopped. The session continues."))
        except NoModelAvailable as e:
            self.print(r.error_line(str(e)))
        except Exception as e:
            log.exception("turn failed")
            self.print(r.error_line(f"Model error: {e}"))
        else:
            label = "answered locally" if who == "local" else f"{who} {G.sep} {self.state.model}"
            self.print(r.assistant_reply(reply, label))
        finally:
            ticker.cancel()
            self.state.end_turn()
            self._turn = None
            if self.app:
                self.app.invalidate()
            if self._queue:
                self._start_turn(self._queue.pop(0))

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(0.1)
            if self.app:
                self.app.invalidate()

    def interrupt(self) -> bool:
        if self._turn is not None and not self._turn.done():
            self._queue.clear()
            self._turn.cancel()
            return True
        return False

    def exit(self) -> None:
        self.interrupt()
        if self.app and self.app.is_running:
            self.app.exit()

    async def _details(self) -> None:
        recs = list(reversed(self.state.tools[-40:]))
        if not recs:
            self.print(r.info_line("No tool calls yet in this session."))
            return
        opts = [(str(i), f"{G.ok if t.ok else (G.fail if t.ok is False else G.spinner[0])} "
                         f"{t.name}  {summarize_args(t.name, t.arguments, 50)}")
                for i, t in enumerate(recs)]
        pick = await self.select("Tool call details (newest first)", opts)
        if pick is None:
            return
        rec = recs[int(pick)]
        self.print(Text(f"{rec.name} {G.sep} {'ok' if rec.ok else 'failed'} {G.sep} "
                        f"{rec.duration_ms} ms {G.sep} source {rec.source}", style="bold"),
                   Text(self.state.details(rec)))

    # ── Application ───────────────────────────────────────────────────────────

    def _key_bindings(self, buf: Buffer) -> KeyBindings:
        kb = KeyBindings()
        selecting = Condition(lambda: self._selector is not None)

        searching = Condition(lambda: self._selector is not None and self._selector.search is not None)

        @kb.add("up", filter=selecting, eager=True)
        def _(e):
            self._selector.move(-1)

        @kb.add("down", filter=selecting, eager=True)
        def _(e):
            self._selector.move(1)

        @kb.add("pageup", filter=selecting, eager=True)
        def _(e):
            self._selector.move(-max(2, self._selector.visible or 10))

        @kb.add("pagedown", filter=selecting, eager=True)
        def _(e):
            self._selector.move(max(2, self._selector.visible or 10))

        @kb.add("enter", filter=selecting, eager=True)
        def _(e):
            s = self._selector
            if s.ready() and s.options:
                self._resolve(s.options[s.index][0])

        @kb.add("backspace", filter=searching, eager=True)
        def _(e):
            s = self._selector
            if s.query:
                s.query = s.query[:-1]
                s.refilter()

        @kb.add("tab", filter=searching, eager=True)
        def _(e):
            s = self._selector
            if s.on_tab:
                s.on_tab()
                s.refilter()

        @kb.add("escape", filter=selecting, eager=True)
        @kb.add("c-c", filter=selecting, eager=True)
        def _(e):
            self._resolve(None)

        @kb.add("<any>", filter=selecting, eager=True)
        def _(e):
            # Typing doesn't leak into the input while a menu is open; in a
            # searchable list it goes into the search.
            s = self._selector
            if s.search is not None and len(e.data) == 1 and e.data.isprintable():
                s.query += e.data
                s.refilter()

        @kb.add("enter", filter=~selecting & has_completions)
        def _(e):
            b = e.current_buffer
            comp = b.complete_state.current_completion or (
                b.complete_state.completions[0] if b.complete_state.completions else None)
            if comp:
                b.apply_completion(comp)
            self._submit(b)

        @kb.add("enter", filter=~selecting & ~has_completions)
        def _(e):
            b = e.current_buffer
            if b.document.text_before_cursor.endswith("\\"):
                b.delete_before_cursor(1)
                b.insert_text("\n")
                return
            self._submit(b)

        @kb.add("escape", "enter", filter=~selecting)
        @kb.add("c-j", filter=~selecting)
        def _(e):
            e.current_buffer.insert_text("\n")

        @kb.add("tab", filter=~selecting)
        def _(e):
            b = e.current_buffer
            if b.complete_state:
                b.complete_next()
            else:
                b.start_completion(select_first=True)

        @kb.add("c-c", filter=~selecting)
        def _(e):
            if self.interrupt():
                return
            b = e.current_buffer
            if b.text:
                b.reset()
                return
            now = time.monotonic()
            if now - self._last_ctrl_c < 2.0:
                self.exit()
            else:
                self._last_ctrl_c = now
                self.print(r.info_line("Press Ctrl+C again within 2 seconds to exit (or Ctrl+D on an empty line)."))

        @kb.add("c-d", filter=~selecting)
        def _(e):
            if not e.current_buffer.text:
                self.exit()
            else:
                e.current_buffer.delete()

        @kb.add("c-o", filter=~selecting)
        def _(e):
            asyncio.ensure_future(self._details())

        @kb.add("pageup", filter=~selecting)
        def _(e):
            self.transcript.page(1)

        @kb.add("pagedown", filter=~selecting)
        def _(e):
            self.transcript.page(-1)

        @kb.add("c-home", filter=~selecting)
        def _(e):
            self.transcript.to_top()

        @kb.add("c-end", filter=~selecting)
        def _(e):
            self.transcript.to_bottom()

        @kb.add("c-l")
        def _(e):
            e.app.renderer.clear()

        return kb

    def build_app(self, *, input=None, output=None) -> Application:
        try:
            self.cfg.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            history = FileHistory(str(self.cfg.RUNTIME_DIR / "chat_history"))
        except OSError:
            history = InMemoryHistory()
        search = SearchToolbar(ignore_case=True)
        buf = Buffer(multiline=True, history=history, completer=cmds.SlashCompleter(),
                     complete_while_typing=True, name="input")
        self.input_buffer = buf
        prompt_width = len(G.prompt)

        def prefix(lineno, wrap_count):
            if lineno == 0 and wrap_count == 0:
                return [("class:prompt", G.prompt)]
            return [("", " " * prompt_width)]

        input_win = Window(BufferControl(buf, search_buffer_control=search.control),
                           height=Dimension(min=1, max=12), wrap_lines=True,
                           get_line_prefix=prefix, dont_extend_height=True)
        rule = Window(height=1, char=G.rule, style="class:rule")
        # The transcript takes all the height the other parts don't need.
        transcript = Window(self.transcript, height=Dimension(min=1, weight=1000),
                            wrap_lines=False)
        below = Window(FormattedTextControl(self._below_text), height=1, style="class:scroll")
        live = Window(FormattedTextControl(self._live_text), wrap_lines=False,
                      height=lambda: Dimension(max=self._live_max()), dont_extend_height=True)
        selector = Window(FormattedTextControl(self._selector_text), wrap_lines=True,
                          dont_extend_height=True)
        status = Window(FormattedTextControl(self._status_text), height=1, style="class:status")
        # The command menu sits above the input. It is only as tall as its
        # entries (up to 10), never stretched into the free space.
        menu = ConditionalContainer(
            Window(CompletionsMenuControl(), height=Dimension(min=1, max=10),
                   dont_extend_height=True, dont_extend_width=True,
                   scroll_offsets=ScrollOffsets(top=1, bottom=1),
                   right_margins=[ScrollbarMargin(display_arrows=True)],
                   style="class:completion-menu"),
            filter=has_completions & ~is_done)
        body = HSplit([
            transcript,
            ConditionalContainer(below, filter=Condition(lambda: self.transcript.offset > 0)),
            ConditionalContainer(live, filter=Condition(self._has_live)),
            ConditionalContainer(selector, filter=Condition(lambda: self._selector is not None)),
            menu,
            rule,
            input_win,
            search,
            rule,
            status,
        ])
        root = body
        style = Style.from_dict({
            "rule": "#3a3a3a",
            "scroll": "#8a8a8a",
            "prompt": f"{r.GOLD} bold",
            "status": "bg:#1f1f1f #9e9e9e",
            "status.brand": f"bg:#1f1f1f {r.GOLD} bold",
            "status.state": "bg:#1f1f1f #d0d0d0",
            "status.keys": "bg:#1f1f1f #6c6c6c",
            "sel.title": "bold",
            "sel.body": "#9e9e9e",
            "sel.cmd": f"{r.GOLD} bold",
            "sel.on": f"{r.GOLD} bold",
            "sel.off": "",
            "sel.hint": "#6c6c6c",
            "completion-menu.completion": "bg:#262626 #d0d0d0",
            "completion-menu.completion.current": f"bg:#3a3a3a {r.GOLD} bold",
            "completion-menu.meta.completion": "bg:#262626 #8a8a8a",
            "completion-menu.meta.completion.current": "bg:#3a3a3a #bcbcbc",
        })
        kb = merge_key_bindings([load_key_bindings(), self._key_bindings(buf)])
        app = Application(layout=Layout(root, focused_element=input_win), key_bindings=kb,
                          style=style, full_screen=True,
                          mouse_support=Condition(lambda: self.cfg.TUI_MOUSE),
                          input=input, output=output)
        app.ttimeoutlen = 0.05   # Esc responds quickly (it also prefixes Alt keys)
        app.timeoutlen = 0.4     # and so does Esc as the start of Alt+Enter
        self.app = app
        return app

    async def run(self, *, input=None, output=None) -> None:
        from silvia.permissions import get_permission_engine
        from silvia.tools.coordination import set_user_asker
        self._setup_logging()
        await self.refresh_models()
        self.print(self.startup_renderable(), BLANK)
        app = self.build_app(input=input, output=output)
        self._unsubscribe = get_event_bus().subscribe(self._on_event)
        perm = get_permission_engine()
        perm.set_approver(self.approve)
        set_user_asker(self.ask_user)
        self.conv.start_recording()
        if self._resume_ref:
            self.resume_session(self._resume_ref, keep_cli_model=True)
        if self._pick_session:
            asyncio.ensure_future(self._run_command(cmds.lookup("resume"), ""))
        try:
            await app.run_async()
        except (EOFError, KeyboardInterrupt, OSError) as e:
            log.info("terminal closed: %r", e)   # e.g. an SSH connection dropped
        finally:
            if self._turn is not None and not self._turn.done():
                self._turn.cancel()
                try:
                    await self._turn
                except BaseException:
                    pass
            self._unsubscribe()
            self.conv.stop_recording()
            perm.set_approver(None)
            set_user_asker(None)
            await self.conv._mm.close_all()
        # prompt_toolkit has left the alternate screen and restored the cursor,
        # input modes and colours: the shell's screen is back as it was.


def interface_unavailable_reason() -> str | None:
    """Why the TUI can't run here (None if it can): then chat uses the plain REPL."""
    import sys
    if os.environ.get("SILVIA_PLAIN"):
        return "SILVIA_PLAIN is set"
    if os.environ.get("TERM") == "dumb":
        return "TERM=dumb"
    try:
        from silvia.cli.main import stdin_is_interactive
        if not stdin_is_interactive() or not sys.stdout.isatty():
            return "input or output is not a terminal"
    except Exception:
        return "could not check the terminal"
    return None
