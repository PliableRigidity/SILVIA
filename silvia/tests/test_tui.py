"""Tests for the interactive interface and the runtime pieces it relies on:
the event bus, streamed completions, harness events, LiveState, the slash
commands, approvals and the plain-chat fallback."""
from __future__ import annotations

import asyncio
import io
import json

import httpx
import pytest

from silvia.events import Event, EventBus, current_source, get_event_bus
from silvia.inference.base import ChatMessage, CompletionResult, ToolCall, stream_completion
from silvia.tests.test_harness_reliability import ws  # noqa: F401 - fixture


def run(coro):
    return asyncio.run(coro)


def ev(kind, source="main", **data):
    return Event(kind=kind, data=data, source=source)


# ── Event bus ─────────────────────────────────────────────────────────────────

def test_bus_delivers_and_unsubscribes():
    bus, got = EventBus(), []
    unsub = bus.subscribe(got.append)
    bus.emit("notice", text="a")
    unsub()
    bus.emit("notice", text="b")
    assert [e.data["text"] for e in got] == ["a"]
    assert not bus.active


def test_bus_survives_a_failing_subscriber():
    bus, got = EventBus(), []

    def boom(e):
        raise ValueError("subscriber bug")
    bus.subscribe(boom)
    bus.subscribe(got.append)
    bus.emit("notice", text="still delivered")
    assert len(got) == 1


def test_events_carry_the_current_source():
    bus, got = EventBus(), []
    bus.subscribe(got.append)
    tok = current_source.set("agent42")
    try:
        bus.emit("tool_call", name="x")
    finally:
        current_source.reset(tok)
    bus.emit("tool_call", name="y")
    assert [e.source for e in got] == ["agent42", "main"]


# ── Streaming completions ─────────────────────────────────────────────────────

def _sse(*chunks) -> bytes:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def _client(body: bytes, status: int = 200) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="http://model",
                             transport=httpx.MockTransport(lambda req: httpx.Response(status, content=body)))


def test_stream_assembles_text_reasoning_and_fragmented_tool_calls():
    body = _sse(
        {"model": "m", "choices": [{"delta": {"reasoning_content": "hmm"}}]},
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo"}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_", "arguments": '{"pa'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "file", "arguments": 'th": "a.txt"}'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "c2", "function": {"name": "glob", "arguments": "{}"}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 9}},
    )
    tokens = []

    async def go():
        async with _client(body) as c:
            return await stream_completion(c, {"messages": []}, lambda t, r: tokens.append((t, r)),
                                           engine="llama.cpp", base="http://model")
    res = run(go())
    assert res.content == "Hello"
    assert tokens == [("hmm", True), ("Hel", False), ("lo", False)]
    assert [(t.id, t.name, t.arguments) for t in res.tool_calls] == [
        ("c1", "read_file", {"path": "a.txt"}), ("c2", "glob", {})]
    assert res.finish_reason == "tool_calls"
    assert (res.prompt_tokens, res.completion_tokens, res.model) == (120, 9, "m")


def test_stream_falls_back_to_llamacpp_timings():
    body = _sse({"choices": [{"delta": {"content": "x"}, "finish_reason": "stop"}],
                 "timings": {"prompt_n": 10, "cache_n": 90, "predicted_n": 4}})

    async def go():
        async with _client(body) as c:
            return await stream_completion(c, {}, lambda t, r: None, engine="e", base="b")
    res = run(go())
    assert (res.prompt_tokens, res.completion_tokens) == (100, 4)


def test_stream_errors_match_the_non_streaming_messages():
    async def go():
        async with _client(b'{"error":"bad"}', status=400) as c:
            return await stream_completion(c, {}, lambda t, r: None, engine="PolyStrata", base="b")
    with pytest.raises(RuntimeError, match="PolyStrata returned 400"):
        run(go())


# ── Harness events ────────────────────────────────────────────────────────────

class Streaming:
    """A scripted model that streams its content through on_token when asked."""

    def __init__(self, results):
        self._results = list(results)
        self.streamed = []

    async def chat(self, messages, tools=None, max_tokens=4096, on_token=None, **kw):
        r = self._results.pop(0)
        self.streamed.append(on_token is not None)
        if on_token and r.content:
            for piece in (r.content[:3], r.content[3:]):
                on_token(piece, False)
        return r


def _harness(client):
    from silvia.orchestration.harness import Harness
    from silvia.tests.test_harness_reliability import MM
    return Harness(model_manager=MM(client))


def _collect(fn):
    got = []
    unsub = get_event_bus().subscribe(got.append)
    try:
        out = fn()
    finally:
        unsub()
    return out, got


def test_harness_emits_the_turn_as_events_and_streaming_changes_nothing(ws):  # noqa: F811 - fixture
    from silvia.orchestration.task import Task
    tmp_path = ws

    def script():
        call = ToolCall(id="c1", name="list_directory", arguments={"path": str(tmp_path)})
        return [CompletionResult(content="", tool_calls=[call], prompt_tokens=50, completion_tokens=5),
                CompletionResult(content="final answer", prompt_tokens=80, completion_tokens=3)]

    plain_c, stream_c = Streaming(script()), Streaming(script())
    plain = run(_harness(plain_c).run(Task(objective="t"), [ChatMessage.user("q")]))
    streamed, events = _collect(lambda: run(_harness(stream_c).run(
        Task(objective="t"), [ChatMessage.user("q")], stream=True)))
    assert plain == streamed == "final answer"
    assert plain_c.streamed == [False, False] and stream_c.streamed == [True, True]
    kinds = [e.kind for e in events]
    assert kinds[0] == "turn_start" and kinds[-1] == "turn_end"
    assert kinds.index("tool_call") < kinds.index("tool_result")
    assert "".join(e.data["text"] for e in events if e.kind == "token") == "final answer"
    result = next(e for e in events if e.kind == "tool_result")
    assert result.data["ok"] and result.data["name"] == "list_directory"
    assert events[-1].data["status"] == "completed"


def test_cancelled_turn_reports_cancelled():
    from silvia.orchestration.task import Task

    class Hangs:
        async def chat(self, *a, **kw):
            await asyncio.sleep(30)

    async def go():
        t = asyncio.ensure_future(_harness(Hangs()).run(Task(objective="t"), [ChatMessage.user("q")]))
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
    _, events = _collect(lambda: run(go()))
    assert events[-1].kind == "turn_end" and events[-1].data["status"] == "cancelled"


# ── LiveState ─────────────────────────────────────────────────────────────────

def _state():
    from silvia.tui.state import LiveState
    s = LiveState()
    s.begin_turn()
    return s


def test_final_reply_is_not_committed_twice():
    s = _state()
    s.handle(ev("model_call", role="worker", model="m", context_limit=16384))
    s.handle(ev("token", text="the answer"))
    s.handle(ev("model_result", prompt_tokens=100, completion_tokens=10, tool_calls=0))
    assert s.take_commits() == []          # the app prints the reply from the return value
    s.end_turn()
    assert s.stream_text == ""


def test_text_before_tool_calls_is_committed_once():
    s = _state()
    s.handle(ev("model_call", role="worker"))
    s.handle(ev("token", text="Let me look."))
    s.handle(ev("model_result", tool_calls=1))
    s.handle(ev("tool_call", id="c1", name="glob", arguments={"pattern": "*.py"}))
    s.handle(ev("tool_result", id="c1", name="glob", ok=True, text="a.py\nb.py", duration_ms=5))
    commits = s.take_commits()
    assert commits[0] == ("text", "Let me look.")
    assert commits[1][0] == "tool" and commits[1][1].ok
    assert s.stream_text == ""


def test_retried_call_discards_the_failed_partial():
    s = _state()
    s.handle(ev("model_call", role="worker"))
    s.handle(ev("token", text="half a rep"))
    s.handle(ev("model_call", role="worker"))      # the first attempt failed and is retried
    s.handle(ev("token", text="whole reply"))
    assert s.stream_text == "whole reply"
    assert s.take_commits() == []


def test_cut_off_reply_is_kept_when_continued():
    s = _state()
    s.handle(ev("model_call", role="worker"))
    s.handle(ev("token", text="part one"))
    s.handle(ev("model_result", tool_calls=0))
    s.handle(ev("model_call", role="worker"))
    assert s.take_commits() == [("text", "part one")]


def test_context_usage_comes_only_from_reported_tokens():
    s = _state()
    s.handle(ev("model_call", role="worker", context_limit=16384))
    assert (s.ctx_used, s.ctx_limit) == (0, 16384)
    s.handle(ev("model_result", prompt_tokens=3000, completion_tokens=200))
    assert s.ctx_used == 3200


def test_subagents_are_tracked_and_tagged():
    s = _state()
    s.handle(ev("subagent_spawn", agent_id="a1", profile="explorer", objective="find it"))
    assert [q.agent_id for q in s.queued_subagents] == ["a1"]
    s.handle(ev("subagent_status", agent_id="a1", status="running"))
    s.handle(ev("tool_call", source="a1", id="c1", name="grep", arguments={"pattern": "x"}))
    assert s.status == "routing"                    # a subagent's tool doesn't change the main state
    assert s.subagents["a1"].tool_calls == 1 and s.active_subagents
    s.handle(ev("tool_result", source="a1", id="c1", name="grep", ok=True, text="hit"))
    s.handle(ev("subagent_status", agent_id="a1", status="completed"))
    s.handle(ev("subagent_result", agent_id="a1", status="completed", result="found"))
    kinds = [k for k, _ in s.take_commits()]
    assert kinds == ["subagent_spawn", "tool", "subagent_result"]
    assert not s.active_subagents


def test_interrupted_tools_are_marked_failed():
    s = _state()
    s.handle(ev("tool_call", id="c1", name="execute_command", arguments={"command": "sleep 60"}))
    s.end_turn()
    assert s.tools[0].ok is False and s.tools[0].error == "interrupted"


def test_declined_permission_is_shown_approved_is_not():
    s = _state()
    s.handle(ev("permission", tool="execute_command", decision="approved"))
    s.handle(ev("permission", tool="execute_command", decision="denied"))
    assert [p["decision"] for k, p in s.take_commits()] == ["denied"]


def test_summaries():
    from silvia.tui.state import ToolRecord, summarize_args, summarize_result
    assert summarize_args("grep", {"pattern": "class X", "path": "src"}) == "class X in src"
    assert summarize_args("delegate", {"agent": "explorer", "task": "find"}) == "explorer: find"
    assert summarize_args("x", {"_raw": "{bad"}) == "(malformed arguments)"
    assert summarize_args("x", {"command": "a" * 100}, width=20).endswith("...")
    rec = ToolRecord(id="1", name="execute_command", arguments={}, ok=True,
                     text="[exit code 0]\nPython 3.13")
    assert summarize_result(rec) == "exit code 0, 1 line"
    rec = ToolRecord(id="1", name="read_file", arguments={}, ok=False, error="not found\nmore")
    assert summarize_result(rec) == "not found"


# ── Slash commands ────────────────────────────────────────────────────────────

REQUIRED = {"help", "model", "route", "agents", "tools", "skills", "status", "config",
            "permissions", "clear", "compact", "exit",
            "new", "resume", "sessions", "rename", "export"}


def test_every_command_has_a_real_handler():
    import inspect
    from silvia.tui.commands import COMMANDS
    assert set(COMMANDS) == REQUIRED
    for c in COMMANDS.values():
        assert inspect.iscoroutinefunction(c.handler), c.name
        assert c.help and "todo" not in c.help.lower()


def test_slash_completer_filters_and_ranks():
    from prompt_toolkit.document import Document
    from silvia.tui.commands import SlashCompleter, lookup
    comp = SlashCompleter()
    names = lambda t: [c.text for c in comp.get_completions(Document(t), None)]
    assert names("/co") == ["/compact", "/config"]
    assert "/permissions" in names("/miss")            # substring match
    assert set(names("/")) == {"/" + n for n in REQUIRED}
    assert names("hello") == [] and names("/model worker") == []
    assert lookup("q").name == "exit" and lookup("nope") is None


def test_route_modes_are_real_router_strategies():
    from silvia.cli.session import Conversation
    assert set(Conversation.ROUTE_MODES) == {"auto", "rules"}


def test_compact_keeps_recent_turns_and_clips_old_tool_output():
    from silvia.cli.session import Conversation
    conv = Conversation()
    h = []
    for i in range(6):
        h += [ChatMessage.user(f"q{i}"), ChatMessage.tool_result(f"t{i}", "x" * 1000, "read_file"),
              ChatMessage.assistant(f"a{i}")]
    conv._history = h
    before, after = conv.compact(keep_turns=2, clip=100)
    assert after < before
    assert [m.content for m in conv.history if m.role.value == "user"] == ["q4", "q5"]
    assert all(len(m.content) < 200 for m in conv.history if m.tool_call_id)


def test_model_override_accepts_only_real_tiers():
    from silvia.cli.session import Conversation
    conv = Conversation()
    conv.set_model_override("Orchestrator")
    assert conv.model_override == "orchestrator"
    with pytest.raises(ValueError):
        conv.set_model_override("gpt-5")


# ── Plain fallback ────────────────────────────────────────────────────────────

def test_plain_chat_when_not_a_terminal(monkeypatch):
    import silvia.cli.main as main
    from silvia.tui.app import interface_unavailable_reason
    monkeypatch.delenv("SILVIA_PLAIN", raising=False)
    monkeypatch.setattr(main, "stdin_is_interactive", lambda: False)
    assert "not a terminal" in interface_unavailable_reason()
    monkeypatch.setenv("SILVIA_PLAIN", "1")
    assert interface_unavailable_reason() == "SILVIA_PLAIN is set"


def test_chat_has_plain_flag():
    from silvia.cli.main import build_parser
    args = build_parser().parse_args(["chat", "--plain"])
    assert args.plain


# ── The app itself, driven through a pipe ─────────────────────────────────────

@pytest.fixture
def tui(tmp_path, monkeypatch):
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from silvia.tui.app import SilviaTUI
    import silvia.config as cfg
    monkeypatch.setattr(cfg, "RUNTIME_DIR", tmp_path)
    t = SilviaTUI()
    t.log_path = tmp_path / "tui.log"

    async def no_models():
        t.models = []
    t.refresh_models = no_models
    t._setup_logging = lambda: None
    with create_pipe_input() as inp:
        t._test_input = inp
        t._test_output = DummyOutput()
        yield t


async def _until(cond, timeout=5.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.02)


def test_ctrl_c_interrupts_the_turn_not_the_session(tui):
    started, finished = [], []

    async def slow(text, stream=False):
        started.append(text)
        await asyncio.sleep(30)
        finished.append(text)
        return "never", "worker"
    tui.conv.respond = slow

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=tui._test_output))
        await _until(lambda: tui.app and tui.app.is_running)
        tui._test_input.send_text("long job\r")
        await _until(lambda: started)
        tui._test_input.send_text("\x03")                  # Ctrl+C
        await _until(lambda: tui._turn is None)
        assert tui.app.is_running and not finished
        tui._test_input.send_text("\x04")                  # Ctrl+D on an empty line
        await asyncio.wait_for(app_task, 5)
    run(go())
    assert started == ["long job"]


def test_messages_sent_while_busy_are_queued(tui):
    seen = []

    async def reply(text, stream=False):
        seen.append(text)
        await asyncio.sleep(0.3)
        return f"re: {text}", "worker"
    tui.conv.respond = reply

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=tui._test_output))
        await _until(lambda: tui.app and tui.app.is_running)
        tui._test_input.send_text("one\r")
        await _until(lambda: seen)
        tui._test_input.send_text("two\r")
        await _until(lambda: len(seen) == 2)
        await _until(lambda: tui._turn is None)
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(app_task, 5)
    run(go())
    assert seen == ["one", "two"]


def test_approval_needs_a_deliberate_choice(tui):
    results = []

    async def wants_approval(text, stream=False):
        results.append(await tui.approve("execute_command", {"command": "rm -rf build"}))
        return "done", "worker"
    tui.conv.respond = wants_approval

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=tui._test_output))
        await _until(lambda: tui.app and tui.app.is_running)
        inp = tui._test_input
        # 1. Enter pressed the instant the prompt appears (e.g. typed ahead) is ignored.
        inp.send_text("go\r")
        await _until(lambda: tui._selector is not None)
        body = [b[1] if isinstance(b, tuple) else b for b in tui._selector.body]
        assert body[0] == "rm -rf build" and body[1].startswith("in ")
        inp.send_text("\r")
        await asyncio.sleep(0.2)
        assert not results and tui._selector is not None
        # 2. Esc declines.
        inp.send_text("\x1b")
        await _until(lambda: results)
        assert results == [False]
        await _until(lambda: tui._turn is None)
        # 3. After the guard, Enter on the default approves once (no "always").
        inp.send_text("again\r")
        await _until(lambda: tui._selector is not None)
        await asyncio.sleep(0.6)
        inp.send_text("\r")
        await _until(lambda: len(results) == 2)
        assert results[1] is True and "execute_command" not in tui.conv._always_allowed
        await _until(lambda: tui._turn is None)
        inp.send_text("\x04")
        await asyncio.wait_for(app_task, 5)
    run(go())


def test_unknown_command_is_reported_not_sent_to_the_model(tui):
    sent = []

    async def respond(text, stream=False):
        sent.append(text)
        return "x", "worker"
    tui.conv.respond = respond

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=tui._test_output))
        await _until(lambda: tui.app and tui.app.is_running)
        tui._test_input.send_text("/frobnicate\r")
        await asyncio.sleep(0.3)
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(app_task, 5)
    run(go())
    assert sent == []
    assert "unknown command /frobnicate" in tui.transcript_text()


# ── Command handlers render without errors ────────────────────────────────────

class _FakeApp:
    def __init__(self, tmp_path):
        from silvia.cli.session import Conversation
        from silvia.tui import render
        from silvia.tui.state import LiveState
        self.out = io.StringIO()
        self.console = render.make_console(file=self.out, width=100)
        from silvia.inference.model_manager import ModelManager
        self.conv = Conversation()
        # A fresh manager: another test may have left a stub in the session module.
        self.conv._mm = ModelManager()
        self.state = LiveState()
        self.log_path = tmp_path / "tui.log"
        self.models = []
        self.exited = False

    def print(self, *items):
        for x in items:
            self.console.print(x)

    async def select(self, title, options, default=None, body=None, guard_s=0.0):
        self.console.print(title)
        return None                       # like pressing Esc

    async def refresh_models(self):
        pass

    def startup_renderable(self):
        from silvia.tui import render
        return render.startup_block("t", ".", "p", self.models, "auto", None)

    def exit(self):
        self.exited = True


@pytest.mark.parametrize("name", ["help", "tools", "skills", "agents", "config", "permissions",
                                  "status", "model", "route", "compact", "clear"])
def test_command_handlers_run(name, tmp_path, monkeypatch):
    from silvia.tui.commands import COMMANDS
    app = _FakeApp(tmp_path)

    async def offline():
        return {}
    monkeypatch.setattr(app.conv._mm, "check_all", offline, raising=False)
    run(COMMANDS[name].handler(app, ""))
    assert app.out.getvalue().strip()


def test_bracketed_text_is_printed_literally(tmp_path):
    from silvia.tui import render
    from rich.table import Table
    app = _FakeApp(tmp_path)
    t = Table.grid()
    t.add_column()
    t.add_row("find [/x] in [bold]files")
    app.print(t, render.info_line("path C:\\a\\[b]"))
    assert "[/x]" in app.out.getvalue() and "[b]" in app.out.getvalue()


# ── Full-screen layout: transcript viewport and terminal restoration ─────────

def _tx(n=0):
    from silvia.tui.transcript import Transcript
    t = Transcript(lambda item, width: str(item)[:width])
    for i in range(n):
        t.append(f"line {i}")
    return t


def _shown(t, width=40, height=5):
    c = t.create_content(width, height)
    return ["".join(s for _, s in c.get_line(i)) for i in range(c.line_count)]


def test_transcript_starts_at_the_top_and_follows_new_output():
    t = _tx(2)
    assert _shown(t) == ["line 0", "line 1"]           # short: top-aligned, no padding
    for i in range(2, 9):
        t.append(f"line {i}")
    assert _shown(t) == [f"line {i}" for i in range(4, 9)]   # newest lines in view


def test_scrolled_transcript_stays_put_while_output_arrives():
    t = _tx(20)
    _shown(t)
    t.page(1)                                           # up by height - 2 = 3 lines
    before = _shown(t)
    assert before[-1] == "line 16" and t.offset == 3
    t.append("new 1")
    t.append("new 2")
    assert _shown(t) == before                          # same lines, not pushed away
    assert t.offset == 5
    t.to_bottom()
    assert _shown(t)[-1] == "new 2"
    t.to_top()
    assert _shown(t)[0] == "line 0" and t.hidden_above == 0
    t.scroll(1000)                                      # clamped, never past the top
    assert _shown(t)[0] == "line 0"


def test_transcript_rerenders_at_the_new_width_on_resize():
    widths = []
    from silvia.tui.transcript import Transcript
    t = Transcript(lambda item, width: (widths.append(width), "x" * width)[1])
    t.append("a")
    _shown(t, width=30)
    _shown(t, width=30)                                 # cached: not rendered again
    assert widths == [30]
    assert _shown(t, width=50) == ["x" * 50]
    assert widths == [30, 50]


def test_mouse_wheel_scrolls_the_transcript():
    from prompt_toolkit.data_structures import Point
    from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
    t = _tx(30)
    _shown(t)
    up = MouseEvent(Point(0, 0), MouseEventType.SCROLL_UP, MouseButton.NONE, frozenset())
    down = MouseEvent(Point(0, 0), MouseEventType.SCROLL_DOWN, MouseButton.NONE, frozenset())
    assert t.mouse_handler(up) is None and t.offset == t.WHEEL_LINES
    t.mouse_handler(down)
    assert t.offset == 0


class _Tty(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


def _vt100(size):
    from prompt_toolkit.output.vt100 import Vt100_Output
    out = _Tty()
    return out, Vt100_Output(out, lambda: size[0], term="xterm-256color")


def test_full_screen_takes_the_viewport_and_restores_the_terminal(tui):
    from prompt_toolkit.data_structures import Size
    size = [Size(rows=24, columns=80)]
    raw, output = _vt100(size)

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=output))
        await _until(lambda: tui.app and tui.app.is_running)
        await asyncio.sleep(0.2)
        assert tui.app.full_screen
        first = tui.app.renderer._last_screen
        assert first.height == 24                       # fills the terminal
        rows = ["".join(first.data_buffer[y][x].char for x in range(80)) for y in range(24)]
        assert rows[0].startswith("SILVIA")             # startup block at the top
        assert "ready" in rows[23]                      # status bar on the last row
        assert rows[21].lstrip().startswith(G_prompt()) # input just above it
        size[0] = Size(rows=30, columns=100)            # resize
        tui.app._on_resize()
        await asyncio.sleep(0.2)
        assert tui.app.renderer._last_screen.height == 30
        assert tui.transcript._width == 100             # re-rendered at the new width
        tui._test_input.send_text("\x04")               # Ctrl+D on an empty line
        await asyncio.wait_for(app_task, 5)
    run(go())
    s = raw.getvalue()
    assert "\x1b[?1049h" in s                           # entered the alternate screen
    tail = s[s.rindex("\x1b[?1049h"):]
    assert "\x1b[?1049l" in tail                        # and left it on exit
    assert tail.rindex("\x1b[?25h") > tail.rindex("\x1b[?25l")   # cursor shown again


def G_prompt():
    from silvia.tui.render import G
    return G.prompt.strip()


def test_output_while_scrolled_up_shows_the_newer_lines_indicator(tui):
    from prompt_toolkit.data_structures import Size
    size = [Size(rows=20, columns=80)]
    raw, output = _vt100(size)

    async def go():
        app_task = asyncio.ensure_future(tui.run(input=tui._test_input, output=output))
        await _until(lambda: tui.app and tui.app.is_running)
        for i in range(60):
            tui.print(f"message {i}")
        await asyncio.sleep(0.15)
        tui._test_input.send_text("\x1b[5~")            # PageUp
        await asyncio.sleep(0.15)
        assert tui.transcript.offset > 0
        screen = tui.app.renderer._last_screen
        text = "\n".join("".join(screen.data_buffer[y][x].char for x in range(80))
                         for y in range(screen.height))
        assert "newer line" in text
        assert "message 59" not in text
        tui._test_input.send_text("\x1b[1;5F")          # Ctrl+End
        await asyncio.sleep(0.15)
        assert tui.transcript.offset == 0
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(app_task, 5)
    run(go())
