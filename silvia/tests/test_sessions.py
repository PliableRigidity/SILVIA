"""Persistent sessions: the store, incremental recording, restore, the CLI
and TUI commands. The model is replaced by a scripted harness that emits the
same events the real one does and answers from the messages it is given, so
a test can check what context a resumed conversation really sends."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import sys

import pytest

from silvia.events import emit
from silvia.inference.base import ChatMessage, ToolCall
from silvia.inference.model_registry import ModelRole


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def rt(tmp_path, monkeypatch):
    """A private runtime folder, so no test touches the real sessions.db."""
    import silvia.config as cfg
    import silvia.sessions.store as store_mod
    monkeypatch.setattr(cfg, "RUNTIME_DIR", tmp_path)
    monkeypatch.setattr(cfg, "SESSIONS_ENABLED", True)
    monkeypatch.setattr(store_mod, "_store", None)
    monkeypatch.chdir(tmp_path)
    yield tmp_path
    if store_mod._store is not None:
        store_mod._store.close()
    store_mod._store = None


def store(rt):
    from silvia.sessions import get_session_store
    return get_session_store()


class ScriptedHarness:
    """Stands in for Harness.run. Each turn may call tools (recorded as events
    and in the exchange, exactly like the real loop) and answers a few
    questions only from the messages it was sent."""

    def __init__(self):
        self.calls: list[list[ChatMessage]] = []
        self.tool_runs: list[str] = []

    async def run(self, task, messages, *, model_role, stream=False, exchange=None, **kw):
        self.calls.append(list(messages))
        text = task.objective
        emit("model_call", role=model_role.value, model="scripted-8b", context_limit=16384)
        if text.startswith("run "):
            cmd = text[4:]
            self.tool_runs.append(cmd)
            tc = ToolCall(id="call_0", name="execute_command", arguments={"command": cmd})
            emit("token", text="Running it.")
            emit("model_result", role=model_role.value, tool_calls=1, prompt_tokens=50, completion_tokens=5)
            emit("tool_call", id=tc.id, name=tc.name, arguments=tc.arguments)
            out = f"[exit code 0]\noutput of {cmd}"
            emit("tool_result", id=tc.id, name=tc.name, ok=True, text=out, error="", duration_ms=12,
                 invalid=False)
            exchange += [ChatMessage.assistant("Running it.", [tc]),
                         ChatMessage.tool_result(tc.id, out, tc.name)]
            emit("model_call", role=model_role.value, model="scripted-8b", context_limit=16384)
            return f"Ran {cmd}: it printed 'output of {cmd}'."
        if "codename" in text and "?" in text:
            said = [m.content for m in messages if m.role.value == "user"]
            for s in said:
                m = re.search(r"codename is (\w[\w-]*)", s)
                if m:
                    return f"Your codename is {m.group(1)}."
            return "You haven't told me a codename."
        if "what did you run" in text:
            ran = [tc.arguments["command"] for m in messages for tc in m.tool_calls]
            return "I ran: " + (", ".join(ran) if ran else "nothing")
        if text.startswith("slow"):
            emit("token", text="Half an ans")
            await asyncio.sleep(30)
        return f"Noted: {text}"


def make_conv(rt, harness=None):
    from silvia.cli.session import Conversation
    conv = Conversation(route_mode="rules")
    conv._harness = harness or ScriptedHarness()
    conv._pick_role = lambda category: ModelRole.WORKER
    return conv


# ── The store ─────────────────────────────────────────────────────────────────

def test_store_schema_is_versioned_and_durable(rt):
    st = store(rt)
    db = sqlite3.connect(st.path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    db.close()


def test_store_refuses_a_newer_schema(rt):
    from silvia.sessions.store import SessionError, SessionStore
    p = rt / "newer.db"
    db = sqlite3.connect(p)
    db.execute("PRAGMA user_version=99")
    db.close()
    with pytest.raises(SessionError, match="newer SILVIA"):
        SessionStore(p)


def test_store_sets_a_damaged_file_aside(rt):
    from silvia.sessions.store import SessionStore
    p = rt / "bad.db"
    p.write_bytes(b"this is not a database" * 100)
    st = SessionStore(p)
    assert st.list() == []
    assert any(x.name.startswith("bad.db.damaged-") for x in rt.iterdir())
    st.close()


def test_metadata_listing_does_not_read_conversations(rt):
    st = store(rt)
    a = st.create(cwd=str(rt))
    st.append(a.id, "user", "first question about the parser")
    st.append(a.id, "assistant", "an answer")
    st.append(a.id, "turn_end", "", {"status": "ok"})
    b = st.create(cwd="D:/elsewhere")
    st.append(b.id, "user", "second")
    rows = st.list()
    assert [s.id for s in rows] == [b.id, a.id]          # newest first
    assert rows[1].messages == 2 and rows[1].title == "first question about the parser"
    assert st.get(a.id[:6]).id == a.id                    # unique prefix
    assert [s.id for s in st.list(cwd=str(rt))] == [a.id]
    assert [s.id for s, _ in st.search("PARSER")] == [a.id]
    assert "parser" in st.search("parser")[0][1]


def test_rename_and_delete(rt):
    st = store(rt)
    s = st.create(cwd=str(rt))
    st.append(s.id, "user", "hello")
    assert st.rename(s.id, "  Pump   controller ").title == "Pump controller"
    st.append(s.id, "user", "later message")
    assert st.get(s.id).title == "Pump controller"        # a set title is kept
    st.delete(s.id)
    assert st.list() == [] and st.entries(s.id) == []


def test_a_session_open_in_another_live_process_is_not_taken(rt):
    import psutil
    from silvia.sessions import SessionInUse
    st = store(rt)
    s = st.create(cwd=str(rt))
    parent = psutil.Process(os.getpid()).parent()        # alive, and not us
    st._db.execute("UPDATE sessions SET owner_pid = ?, owner_started = ? WHERE id = ?",
                   (parent.pid, parent.create_time(), s.id))
    assert st.get(s.id).owned_by_other()
    with pytest.raises(SessionInUse):
        st.claim(s.id)
    with pytest.raises(SessionInUse):
        st.delete(s.id)


def test_two_processes_can_write_the_same_file(rt):
    import subprocess
    st = store(rt)
    s = st.create(cwd=str(rt))
    code = (
        "import sys; from silvia.sessions.store import SessionStore\n"
        "st = SessionStore(sys.argv[1]); sid = sys.argv[2]\n"
        "for i in range(40): st.append(sid, 'notice', f'child {i}')\n")
    child = subprocess.Popen([sys.executable, "-c", code, str(st.path), s.id])
    for i in range(40):
        st.append(s.id, "notice", f"parent {i}")
    assert child.wait(60) == 0
    seqs = [e.seq for e in st.entries(s.id)]
    assert len(seqs) == 80 and seqs == sorted(set(seqs))


# ── Redaction ─────────────────────────────────────────────────────────────────

def test_secrets_are_redacted_before_storage():
    from silvia.sessions.redact import clean, clean_value, redact
    text = ("export OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwx1234\n"
            "password: hunter2hunter2\nAuthorization: Bearer eyJhbGciOi.payload.sig\n"
            "token ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----\nkeep this line")
    out = redact(text)
    for secret in ("sk-proj-abc", "hunter2", "eyJhbGciOi", "ghp_abc", "MIIEow"):
        assert secret not in out
    assert "keep this line" in out
    assert clean_value({"env": {"api_key": "abcd1234efgh"}})["env"]["api_key"] == "[redacted]"
    assert clean("x" * 50, 10).startswith("x" * 10) and "40 more characters" in clean("x" * 50, 10)


# ── Recording ─────────────────────────────────────────────────────────────────

def test_a_conversation_is_saved_as_it_happens(rt):
    seen_mid_turn = []
    harness = ScriptedHarness()
    original = harness.run

    async def spy(task, messages, **kw):
        # While the model works, the request is already on disk.
        seen_mid_turn.append([e.kind for e in store(rt).entries(conv.session_id)])
        return await original(task, messages, **kw)
    harness.run = spy
    conv = make_conv(rt, harness)
    assert conv.start_recording() is not None
    assert conv.session_id is None                       # nothing saved before the first request
    run(conv.respond("run git status"))
    assert seen_mid_turn[0][0] == "user"
    kinds = [e.kind for e in store(rt).entries(conv.session_id)]
    assert kinds[:2] == ["user", "route"]
    assert "tool" in kinds and kinds[-2:] == ["assistant", "turn_end"]
    tools = [e for e in store(rt).entries(conv.session_id) if e.kind == "tool"]
    assert [t.data["phase"] for t in tools] == ["call", "result"]
    assert tools[0].data["arguments"] == {"command": "git status"}
    assert "output of git status" in tools[1].text
    info = store(rt).get(conv.session_id)
    assert info.last_model == "scripted-8b" and info.messages == 2 and info.open_turn is None
    conv.stop_recording()


def test_model_and_routing_choices_are_saved(rt):
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("remember the codename is KESTREL"))
    conv.set_model_override("orchestrator")
    conv.route_mode = "auto"
    info = store(rt).get(conv.session_id)
    assert info.model_override == "orchestrator" and info.route_mode == "auto"
    conv.stop_recording()


def test_sessions_off_saves_nothing(rt, monkeypatch):
    import silvia.config as cfg
    monkeypatch.setattr(cfg, "SESSIONS_ENABLED", False)
    conv = make_conv(rt)
    assert conv.start_recording() is None
    run(conv.respond("hello there friend, note this"))
    assert not (rt / "sessions.db").exists()


# ── Restart and resume (the end-to-end path) ──────────────────────────────────

def test_restart_resume_answers_from_the_restored_context(rt):
    import silvia.sessions.store as store_mod
    # First run: a conversation with a tool call, then exit.
    h1 = ScriptedHarness()
    conv = make_conv(rt, h1)
    conv.start_recording()
    run(conv.respond("my codename is HERON-7, remember it"))
    run(conv.respond("run dir build"))
    sid = conv.session_id
    live_history = [(m.role.value, m.content, m.tool_call_id) for m in conv.history]
    conv.stop_recording()
    store_mod._store.close()
    store_mod._store = None                              # "restart": a new connection

    # Second run: find it, resume it, ask.
    st = store(rt)
    assert st.most_recent(str(rt)).id == sid
    h2 = ScriptedHarness()
    conv2 = make_conv(rt, h2)
    conv2.start_recording()
    restored = conv2.resume(sid[:8])
    assert [(m.role.value, m.content, m.tool_call_id) for m in conv2.history] == live_history
    reply, _ = run(conv2.respond("what is my codename?"))
    assert reply == "Your codename is HERON-7."
    reply, _ = run(conv2.respond("what did you run earlier?"))
    assert reply == "I ran: dir build"
    assert h2.tool_runs == []                            # nothing from before ran again
    assert restored.turns == 2
    # The session continues in place: one session, resumed once.
    entries = st.entries(sid)
    assert sum(e.kind == "resumed" for e in entries) == 1
    assert st.get(sid).messages == 8
    conv2.stop_recording()


def test_resuming_never_runs_stored_tool_calls(rt, monkeypatch):
    from silvia.tools.registry import ToolRegistry
    ran = []

    async def no_exec(self, name, args):
        ran.append(name)
        raise AssertionError("a tool ran during resume")
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("run del important.txt"))
    sid = conv.session_id
    conv.stop_recording()
    monkeypatch.setattr(ToolRegistry, "execute", no_exec)
    conv2 = make_conv(rt)
    conv2.start_recording()
    conv2.resume(sid)
    assert ran == []
    # The old call is context the model can read, not a pending action.
    calls = [tc for m in conv2.history for tc in m.tool_calls]
    results = [m for m in conv2.history if m.tool_call_id]
    assert [tc.arguments["command"] for tc in calls] == ["del important.txt"]
    assert len(results) == 1
    conv2.stop_recording()


def test_approvals_are_not_restored(rt):
    conv = make_conv(rt)
    conv.start_recording()
    conv._always_allowed.add("execute_command")
    run(conv.respond("note one thing for me"))
    sid = conv.session_id
    conv.stop_recording()
    conv2 = make_conv(rt)
    conv2.start_recording()
    conv2._always_allowed.add("write_file")
    conv2.resume(sid)
    assert conv2._always_allowed == set()
    conv2.stop_recording()


def test_separate_conversations_keep_separate_histories(rt):
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("my codename is ALPHA"))
    a = conv.session_id
    conv.new_session()
    run(conv.respond("my codename is BRAVO"))
    b = conv.session_id
    assert a != b
    reply, _ = run(conv.respond("what is my codename?"))
    assert reply == "Your codename is BRAVO."
    conv.resume(a)
    reply, _ = run(conv.respond("what is my codename?"))
    assert reply == "Your codename is ALPHA."
    conv.stop_recording()
    assert "BRAVO" not in json.dumps([e.text for e in store(rt).entries(a)])


# ── Interruptions ─────────────────────────────────────────────────────────────

def test_a_crashed_turn_is_marked_interrupted_and_not_rerun(rt):
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("my codename is OSPREY"))
    conv.recorder.user("run the long migration")       # the request was saved...
    sid = conv.session_id
    # ...and then the process died: no reply, no release.
    st = store(rt)
    st._db.execute("UPDATE sessions SET owner_pid = 999999, owner_started = 1 WHERE id = ?", (sid,))
    assert st.get(sid).interrupted
    h2 = ScriptedHarness()
    conv2 = make_conv(rt, h2)
    conv2.start_recording()
    restored = conv2.resume(sid)
    assert restored.interrupted_request == "run the long migration"
    end = [e for e in st.entries(sid) if e.kind == "turn_end"][-1]
    assert end.data == {"status": "interrupted", "reason": "exited",
                        "detail": "SILVIA exited or the terminal closed before this request finished"}
    assert conv2.history[-1].content.startswith("(Interrupted: SILVIA exited")
    assert h2.tool_runs == []
    assert not st.get(sid).interrupted
    conv2.stop_recording()


def test_a_cancelled_turn_keeps_its_partial_text(rt):
    conv = make_conv(rt)
    conv.start_recording()

    async def go():
        t = asyncio.ensure_future(conv.respond("slow question"))
        await asyncio.sleep(0.1)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
    run(go())
    end = [e for e in store(rt).entries(conv.session_id) if e.kind == "turn_end"][-1]
    assert end.data["status"] == "interrupted" and end.data["partial"] == "Half an ans"
    conv.stop_recording()


def test_failed_turns_are_recorded_but_not_remembered(rt):
    conv = make_conv(rt)
    conv._pick_role = lambda c: None                     # no model online
    conv.start_recording()
    from silvia.cli.session import NoModelAvailable
    with pytest.raises(NoModelAvailable):
        run(conv.respond("anything at all please"))
    end = [e for e in store(rt).entries(conv.session_id) if e.kind == "turn_end"][-1]
    assert end.data["status"] == "error" and "No model" in end.data["error"]
    from silvia.sessions.history import build_history
    assert build_history(store(rt).entries(conv.session_id)) == []
    conv.stop_recording()


# ── Context: compaction and budget ────────────────────────────────────────────

def test_compact_and_clear_apply_to_the_context_not_the_record(rt):
    conv = make_conv(rt)
    conv.start_recording()
    for i in range(6):
        run(conv.respond(f"fact number {i} is noted"))
    conv.compact(keep_turns=2)
    run(conv.respond("after compact"))
    sid = conv.session_id
    live = [m.content for m in conv.history]
    conv.stop_recording()
    conv2 = make_conv(rt)
    conv2.start_recording()
    restored = conv2.resume(sid)
    assert [m.content for m in conv2.history] == live
    assert sum(e.kind == "user" for e in restored.entries) == 7   # the record keeps all of it
    conv2.clear()
    run(conv2.respond("fresh start"))
    conv2.stop_recording()
    conv3 = make_conv(rt)
    conv3.start_recording()
    conv3.resume(sid)
    assert [m.content for m in conv3.history] == ["fresh start", "Noted: fresh start"]
    conv3.stop_recording()


def test_a_long_session_is_fitted_to_the_token_budget(rt, monkeypatch):
    import silvia.config as cfg
    from silvia.orchestration.harness import estimate_tokens
    conv = make_conv(rt)
    conv.start_recording()
    for i in range(20):
        run(conv.respond(f"paragraph {i}: " + "lorem ipsum dolor " * 80))
    sid = conv.session_id
    conv.stop_recording()
    monkeypatch.setattr(cfg, "SESSION_RESTORE_TOKENS", 2000)
    conv2 = make_conv(rt)
    conv2.start_recording()
    restored = conv2.resume(sid)
    assert estimate_tokens(conv2.history) <= 2000
    assert conv2.history[0].role.value == "user"           # cut at a turn boundary
    assert conv2.history[-1].content.startswith("Noted: paragraph 19")
    assert restored.turns == 20
    conv2.stop_recording()


# ── Export ────────────────────────────────────────────────────────────────────

def test_export_markdown_and_json(rt):
    from silvia.sessions import export
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("run git log"))
    sid = conv.session_id
    conv.stop_recording()
    st = store(rt)
    md = export.to_markdown(st.get(sid), st.entries(sid))
    assert "## You" in md and "`execute_command` git log" in md and "Ran git log" in md
    doc = json.loads(export.to_json(st.get(sid), st.entries(sid)))
    assert doc["format"] == "silvia-session" and doc["session"]["id"] == sid
    assert [e["kind"] for e in doc["entries"]][0] == "user"


# ── CLI ───────────────────────────────────────────────────────────────────────

def _cli(argv, monkeypatch, capsys):
    from silvia.cli import main as m
    monkeypatch.setattr(sys, "argv", ["silvia", *argv])
    with pytest.raises(SystemExit) as ex:
        m.main()
    return ex.value.code, capsys.readouterr()


def _saved(rt, text="my codename is LARK, thanks"):
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond(text))
    sid = conv.session_id
    conv.stop_recording()
    return sid


def test_cli_sessions_list_show_search_rename_export(rt, monkeypatch, capsys):
    sid = _saved(rt)
    code, out = _cli(["sessions", "list"], monkeypatch, capsys)
    assert code == 0 and sid[:8] in out.out and "LARK" in out.out
    code, out = _cli(["sessions", "list", "--json"], monkeypatch, capsys)
    assert json.loads(out.out)[0]["id"] == sid
    code, out = _cli(["sessions", "show", sid[:6]], monkeypatch, capsys)
    assert code == 0 and "## You" in out.out
    code, out = _cli(["sessions", "search", "lark"], monkeypatch, capsys)
    assert code == 0 and sid[:8] in out.out
    code, out = _cli(["sessions", "rename", sid[:6], "Bird", "names"], monkeypatch, capsys)
    assert code == 0 and store(rt).get(sid).title == "Bird names"
    code, out = _cli(["sessions", "export", sid[:6], "--format", "json", "-o", "x/out.json"],
                     monkeypatch, capsys)
    assert code == 0 and json.loads((rt / "x" / "out.json").read_text("utf-8"))["session"]["id"] == sid
    code, out = _cli(["sessions", "show", "zzzz"], monkeypatch, capsys)
    assert code == 1 and "no session" in out.err


def test_cli_delete_asks_first(rt, monkeypatch, capsys):
    from silvia.cli import main as m
    sid = _saved(rt)
    monkeypatch.setattr(m, "stdin_is_interactive", lambda: False)
    code, out = _cli(["sessions", "delete", sid], monkeypatch, capsys)
    assert code == 2 and "--yes" in out.err and store(rt).get(sid)
    monkeypatch.setattr(m, "stdin_is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    code, out = _cli(["sessions", "delete", sid], monkeypatch, capsys)
    assert code == 1 and store(rt).get(sid)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    code, out = _cli(["sessions", "delete", sid], monkeypatch, capsys)
    assert code == 0 and store(rt).list() == []


def test_cli_continue_picks_the_latest_session_here(rt, monkeypatch):
    from silvia.cli.main import _session_to_open, build_parser
    older = _saved(rt, "first conversation here")
    newer = _saved(rt, "second conversation here")
    assert _session_to_open(build_parser().parse_args(["--continue"])) == (newer, False)
    assert _session_to_open(build_parser().parse_args(["--resume", older[:6]])) == (older[:6], False)
    assert _session_to_open(build_parser().parse_args(["--resume"])) == (None, True)
    assert _session_to_open(build_parser().parse_args([])) == (None, False)


def test_cli_resume_flags_are_for_chat_only(rt, monkeypatch, capsys):
    code, out = _cli(["--continue", "status"], monkeypatch, capsys)
    assert code == 2 and "for chat" in out.err


# ── TUI ───────────────────────────────────────────────────────────────────────

@pytest.fixture
def tui(rt):
    from prompt_toolkit.input import create_pipe_input
    from silvia.tui.app import SilviaTUI
    t = SilviaTUI()
    t.log_path = rt / "tui.log"
    t.conv._harness = ScriptedHarness()
    t.conv._pick_role = lambda c: ModelRole.WORKER
    t.conv._route_mode = "rules"

    async def no_models():
        t.models = []
    t.refresh_models = no_models
    t._setup_logging = lambda: None
    with create_pipe_input() as inp:
        t._test_input = inp
        yield t


async def _until(cond, timeout=5.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.02)


def _screen(tui, cols=100):
    s = tui.app.renderer._last_screen
    return "\n".join("".join(s.data_buffer[y][x].char for x in range(cols)) for y in range(s.height))


def _vt(rows=30, cols=100):
    from prompt_toolkit.data_structures import Size
    from silvia.tests.test_tui import _vt100
    return _vt100([Size(rows=rows, columns=cols)])[1]


def test_tui_resume_redraws_the_conversation(rt, tui):
    conv = make_conv(rt)
    conv.start_recording()
    run(conv.respond("my codename is WREN"))
    run(conv.respond("run git status"))
    sid = conv.session_id
    conv.stop_recording()
    tui._resume_ref = sid

    async def go():
        task = asyncio.ensure_future(tui.run(input=tui._test_input, output=_vt()))
        await _until(lambda: tui.app and tui.app.is_running)
        text = tui.transcript_text(100)
        assert "my codename is WREN" in text and "Noted: my codename is WREN" in text
        assert "execute_command" in text and "git status" in text and "exit code 0" in text
        assert "Resumed" in text and "nothing is run again" in text
        assert len(tui.state.tools) == 1 and tui.state.tools[0].ok       # Ctrl+O details work
        tui._test_input.send_text("what is my codename?\r")
        await _until(lambda: "Your codename is WREN." in tui.transcript_text(100))
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(task, 5)
    run(go())
    assert tui.conv._harness.tool_runs == []


def test_tui_picker_searches_and_resumes(rt, tui):
    _saved(rt, "talk about the pump controller")
    target = _saved(rt, "my codename is PLOVER")

    async def go():
        task = asyncio.ensure_future(tui.run(input=tui._test_input, output=_vt()))
        await _until(lambda: tui.app and tui.app.is_running)
        tui._test_input.send_text("/resume\r")
        await _until(lambda: tui._selector is not None)
        assert len(tui._selector.options) == 2
        tui._test_input.send_text("plov")
        await _until(lambda: tui._selector is not None and tui._selector.query == "plov")
        assert [v for v, _ in tui._selector.options] == [target]
        await asyncio.sleep(0.1)
        screen = _screen(tui)
        assert "search: plov" in screen and "messages" in screen
        tui._test_input.send_text("\r")
        await _until(lambda: tui.conv.session_id == target)
        assert "my codename is PLOVER" in tui.transcript_text(100)
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(task, 5)
    run(go())


def test_tui_interrupted_request_is_offered_not_rerun(rt, tui):
    conv = make_conv(rt)
    conv.start_recording()
    conv.recorder.user("run the long migration")
    sid = conv.session_id
    conv.recorder.detach()
    store(rt)._db.execute("UPDATE sessions SET owner_pid = 999999, owner_started = 1")
    tui._resume_ref = sid

    async def go():
        task = asyncio.ensure_future(tui.run(input=tui._test_input, output=_vt()))
        await _until(lambda: tui.app and tui.app.is_running)
        assert "SILVIA exited before this request finished" in tui.transcript_text(100)
        assert tui.input_buffer.text == "run the long migration"     # ready, not sent
        await asyncio.sleep(0.2)
        assert tui.conv._harness.tool_runs == []
        tui._test_input.send_text("\x03")                             # Ctrl+C clears it
        await _until(lambda: tui.input_buffer.text == "")
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(task, 5)
    run(go())
    assert tui.conv._harness.tool_runs == []


def test_tui_new_rename_export_sessions(rt, tui):
    async def go():
        task = asyncio.ensure_future(tui.run(input=tui._test_input, output=_vt()))
        await _until(lambda: tui.app and tui.app.is_running)
        tui._test_input.send_text("/rename too early\r")
        await _until(lambda: "Nothing is saved yet" in tui.transcript_text(100))
        tui._test_input.send_text("my codename is SWIFT\r")
        await _until(lambda: tui.conv.session_id and not tui.state.busy
                     and "Noted:" in tui.transcript_text(100))
        first = tui.conv.session_id
        tui._test_input.send_text("/rename Swift notes\r")
        await _until(lambda: "Session renamed: Swift notes" in tui.transcript_text(100))
        tui._test_input.send_text("/export\r")
        await _until(lambda: "Exported" in tui.transcript_text(100))
        assert (rt / f"silvia-session-{first[:8]}.md").read_text("utf-8").startswith("# Swift notes")
        tui._test_input.send_text("/new\r")
        await _until(lambda: "New conversation" in tui.transcript_text(100))
        assert tui.conv.session_id is None and tui.conv.history == []
        assert "SWIFT" not in tui.transcript_text(100)
        tui._test_input.send_text("/sessions\r")
        await _until(lambda: "Recent sessions" in tui.transcript_text(100))
        assert "Swift notes" in tui.transcript_text(100)
        tui._test_input.send_text("\x04")
        await asyncio.wait_for(task, 5)
    run(go())
    assert [s.title for s in store(rt).list()] == ["Swift notes"]   # /new saved nothing new yet
