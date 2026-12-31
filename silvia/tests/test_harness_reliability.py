"""Regression tests for the OpenCode-informed harness and tool improvements.

Each test pins one behaviour adopted in OPENCODE_HARNESS_COMPARISON.md.
"""
from __future__ import annotations

import asyncio
import os

import pytest

from silvia.inference.base import ChatMessage, CompletionResult, ToolCall


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import silvia.config as cfg
    import silvia.permissions.engine as perm_mod
    monkeypatch.setattr(cfg, "FS_READ_ROOTS", [tmp_path])
    monkeypatch.setattr(cfg, "FS_WRITE_ROOTS", [tmp_path])
    monkeypatch.setattr(cfg, "TOOL_OUTPUT_DIR", tmp_path / ".silvia" / "tool-output")
    perm_mod._instance = None
    yield tmp_path
    perm_mod._instance = None


def run(coro):
    return asyncio.run(coro)


# ── Scripted model ────────────────────────────────────────────────────────────

class Scripted:
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    async def chat(self, messages, tools=None, max_tokens=4096, **kw):
        self.calls.append((list(messages), tools))
        if not self._results:
            raise AssertionError("unexpected extra model call")
        r = self._results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class MM:
    def __init__(self, client, others=None):
        self._c = client
        self._others = others or {}

    def client(self, role):
        return self._others.get(role, self._c)

    def is_available(self, role):
        return role in self._others

    def registry(self):
        from silvia.inference.model_registry import ModelRegistry
        return ModelRegistry()


def harness(client, others=None):
    from silvia.orchestration.harness import Harness
    return Harness(model_manager=MM(client, others))


def task():
    from silvia.orchestration.task import Task
    return Task(objective="t")


# ── Loop: every way a turn can end ───────────────────────────────────────────

def test_empty_reply_is_nudged_not_returned():
    c = Scripted([CompletionResult(content=""), CompletionResult(content="real answer")])
    out = run(harness(c).run(task(), [ChatMessage.user("q")]))
    assert out == "real answer"
    assert "no visible text" in c.calls[1][0][-1].content


def test_cut_off_reply_is_continued():
    c = Scripted([CompletionResult(content="part one", finish_reason="length"),
                  CompletionResult(content="part two")])
    out = run(harness(c).run(task(), [ChatMessage.user("q")]))
    assert out == "part two"
    assert "cut off" in c.calls[1][0][-1].content


def test_last_iteration_disables_tools_and_asks_for_summary():
    call = lambda i: ToolCall(id=f"c{i}", name="list_directory", arguments={"path": "."})
    c = Scripted([
        CompletionResult(content="", tool_calls=[call(1)]),
        CompletionResult(content="", tool_calls=[call(2)]),
        CompletionResult(content="summary of what I did"),
    ])
    out = run(harness(c).run(task(), [ChatMessage.user("q")], max_iterations=3))
    assert out == "summary of what I did"
    msgs, tools = c.calls[2]
    assert not tools
    assert "last step" in msgs[-1].content


def test_tool_scope_is_enforced_not_just_hidden(ws):
    target = ws / "should_not_exist.txt"
    call = ToolCall(id="c1", name="write_file", arguments={"path": str(target), "content": "x"})
    c = Scripted([CompletionResult(content="", tool_calls=[call]), CompletionResult(content="ok")])
    t = task()
    run(harness(c).run(t, [ChatMessage.user("q")], tool_names=["read_file"]))
    assert not target.exists()
    assert t.tool_calls[0].invalid and "not available" in t.tool_calls[0].error


def test_empty_tool_list_means_no_tools():
    c = Scripted([CompletionResult(content="plain")])
    run(harness(c).run(task(), [ChatMessage.user("q")], tool_names=[]))
    assert not c.calls[0][1]


def test_repeated_failures_escalate_and_still_answer():
    from silvia.inference.model_registry import ModelRole
    bad = lambda i: ToolCall(id=f"b{i}", name="read_file", arguments={"path": f"nope{i}.txt"})
    worker = Scripted([CompletionResult(content="", tool_calls=[bad(1), bad(2), bad(3)])])
    orch = Scripted([CompletionResult(content="orchestrator answer")])
    out = run(harness(worker, {ModelRole.ORCHESTRATOR: orch}).run(task(), [ChatMessage.user("q")]))
    assert out == "orchestrator answer"


def test_transient_error_is_retried(monkeypatch):
    import silvia.orchestration.harness as h
    async def no_sleep(_):
        return None
    monkeypatch.setattr(h.asyncio, "sleep", no_sleep)
    c = Scripted([RuntimeError("Cannot reach llama.cpp at http://x: connection refused"),
                  CompletionResult(content="back")])
    assert run(harness(c).run(task(), [ChatMessage.user("q")])) == "back"


def test_context_overflow_prunes_instead_of_switching_model():
    big = "x" * 30000
    msgs = [ChatMessage.user("q"),
            ChatMessage.assistant("", [ToolCall(id="o1", name="read_file", arguments={})]),
            ChatMessage.tool_result("o1", big, "read_file")]
    c = Scripted([RuntimeError("llama.cpp returned 400: request exceeds the available context size"),
                  CompletionResult(content="fits now")])
    assert run(harness(c).run(task(), msgs)) == "fits now"
    retried = c.calls[1][0]
    assert len(retried[2].content) < 2000


def test_old_tool_output_is_clipped_near_the_window():
    from silvia.orchestration.harness import Harness
    convo = [ChatMessage.system("s"), ChatMessage.user("q")]
    for i in range(6):
        convo.append(ChatMessage.assistant("", [ToolCall(id=f"t{i}", name="grep", arguments={})]))
        convo.append(ChatMessage.tool_result(f"t{i}", "y" * 12000, "grep"))
    Harness._fit_context(convo, 16384, last_prompt_tokens=0)
    from silvia.orchestration.harness import estimate_tokens
    assert estimate_tokens(convo) < 16384 * 0.85
    assert len(convo[-1].content) == 12000  # the newest result is untouched


def test_long_tool_output_keeps_head_and_tail_and_saves_full(ws):
    from silvia.orchestration.harness import truncate_tool_output
    text = "START\n" + ("middle\n" * 5000) + "ERROR at the end"
    out = truncate_tool_output(text, 2000, "execute_command")
    assert out.startswith("START") and "ERROR at the end" in out
    saved = list((ws / ".silvia" / "tool-output").glob("execute_command_*.txt"))
    assert saved and saved[0].read_text(encoding="utf-8") == text


# ── Registry: repair and validation before anything runs ─────────────────────

def test_tool_name_alias_is_repaired_and_explained():
    from silvia.tools.registry import get_tool_registry
    tr = run(get_tool_registry().execute("bash", {"command": "echo alias-ok"}))
    assert tr.success and "alias-ok" in tr.output and "Use execute_command next time" in tr.output


def test_unknown_tool_suggests_close_names():
    from silvia.tools.registry import get_tool_registry
    tr = run(get_tool_registry().execute("read_flie", {"path": "x"}))
    assert tr.invalid and "read_file" in tr.error


def test_stringified_numbers_are_coerced(ws):
    from silvia.tools.registry import get_tool_registry
    f = ws / "n.txt"
    f.write_text("a\nb\nc\nd\n")
    tr = run(get_tool_registry().execute("read_file", {"path": str(f), "offset": "2", "limit": "1"}))
    assert tr.success and tr.output.startswith("2\tb")


def test_bad_arguments_are_explained():
    from silvia.tools.registry import get_tool_registry
    tr = run(get_tool_registry().execute("read_file", {"pth": "x"}))
    assert tr.invalid
    assert "pth: not a parameter" in tr.error and "'path' is a required property" in tr.error


def test_unparseable_arguments_get_their_own_message():
    from silvia.tools.registry import get_tool_registry
    tr = run(get_tool_registry().execute("read_file", {"_raw": "{path: x"}))
    assert tr.invalid and "not valid JSON" in tr.error


def test_invalid_call_never_reaches_the_approver():
    from silvia.permissions.engine import get_permission_engine
    from silvia.tools.registry import get_tool_registry
    asked = []

    async def approver(name, args):
        asked.append(name)
        return True

    perm = get_permission_engine()
    perm.set_approver(approver)
    try:
        tr = run(get_tool_registry().execute("execute_command", {"cmd": "echo hi"}))
    finally:
        perm.set_approver(None)
    assert tr.invalid and not asked


# ── Shell ────────────────────────────────────────────────────────────────────

def test_shell_reports_exit_code_and_empty_output():
    from silvia.tools.process import execute_command
    out = run(execute_command("exit 3" if os.name == "nt" else "exit 3"))
    assert out.startswith("[exit code 3]") and "(no output)" in out


def test_shell_timeout_returns_partial_output_and_kills_tree():
    from silvia.tools.process import execute_command
    cmd = ("echo started & ping -n 30 127.0.0.1 >nul" if os.name == "nt"
           else "echo started; sleep 30")
    import time
    t0 = time.time()
    out = run(execute_command(cmd, timeout=2))
    assert time.time() - t0 < 15
    assert "Timed out after 2s" in out and "started" in out


def test_shell_description_names_the_shell():
    from silvia.tools.registry import get_tool_registry
    desc = get_tool_registry().get("execute_command").description
    assert ("cmd.exe" in desc) if os.name == "nt" else ("Commands run in" in desc)
    assert "background=true" in desc


# ── Files ────────────────────────────────────────────────────────────────────

def test_read_file_is_one_based_with_continuation_hint(ws):
    from silvia.tools.fs import read_file
    f = ws / "l.txt"
    f.write_text("\n".join(f"line{i}" for i in range(1, 11)))
    out = run(read_file(str(f), offset=1, limit=3))
    assert out.splitlines()[0] == "1\tline1"
    assert "continue with offset=4" in out


def test_read_file_suggests_similar_names(ws):
    from silvia.tools.fs import read_file
    (ws / "config.py").write_text("x")
    with pytest.raises(FileNotFoundError, match="Did you mean"):
        run(read_file(str(ws / "confg.py")))


def test_read_file_refuses_binary(ws):
    from silvia.tools.fs import read_file
    (ws / "b.bin").write_bytes(b"\x00\x01\x02abc")
    with pytest.raises(ValueError, match="binary"):
        run(read_file(str(ws / "b.bin")))


def test_edit_preserves_crlf(ws):
    from silvia.tools.fs import edit_file
    f = ws / "w.txt"
    f.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
    run(edit_file(str(f), "beta", "BETA"))
    assert f.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


def test_write_does_not_convert_lf_to_crlf(ws):
    from silvia.tools.fs import write_file
    f = ws / "lf.txt"
    run(write_file(str(f), "a\nb\n"))
    assert f.read_bytes() == b"a\nb\n"


def test_edit_tolerates_trailing_whitespace_and_curly_quotes(ws):
    from silvia.tools.fs import edit_file
    f = ws / "q.py"
    f.write_text('msg = "it’s here"   \nx = 1\n', encoding="utf-8")
    run(edit_file(str(f), 'msg = "it\'s here"\nx = 1', 'msg = "done"\nx = 2'))
    assert f.read_text(encoding="utf-8") == 'msg = "done"\nx = 2\n'


def test_edit_failure_shows_closest_lines(ws):
    from silvia.tools.fs import edit_file
    f = ws / "c.py"
    f.write_text("def compute_total(items):\n    return sum(items)\n")
    with pytest.raises(ValueError, match="Closest lines") as e:
        run(edit_file(str(f), "def compute_totals(items):", "def total(items):"))
    assert "1\tdef compute_total(items):" in str(e.value)


def test_edit_replace_all_and_ambiguity_lists_lines(ws):
    from silvia.tools.fs import edit_file
    f = ws / "d.txt"
    f.write_text("foo\nbar\nfoo\n")
    with pytest.raises(ValueError, match=r"lines 1, 3"):
        run(edit_file(str(f), "foo", "baz"))
    run(edit_file(str(f), "foo", "baz", replace_all=True))
    assert f.read_text() == "baz\nbar\nbaz\n"


def test_grep_skips_vendored_dirs_and_reports_truncation(ws):
    from silvia.tools.fs import grep
    (ws / "node_modules").mkdir()
    (ws / "node_modules" / "dep.js").write_text("needle\n")
    (ws / "src.py").write_text("needle\n" * 5)
    out = run(grep("needle", str(ws), max_results=3))
    assert "node_modules" not in out
    assert "stopped after 3 matches" in out


def test_read_file_states_total_at_end_of_file(ws):
    from silvia.tools.fs import read_file
    f = ws / "n.txt"
    f.write_text("".join(f"e{i}\n" for i in range(37)))
    assert run(read_file(str(f))).endswith("(end of file: 37 lines)")


def test_benchmark_cleanup_restores_preexisting_files(tmp_path, monkeypatch):
    from silvia.benchmark.runner import BenchmarkRunner
    monkeypatch.chdir(tmp_path)
    keep = tmp_path / "tracked.py"
    keep.write_text("original")
    r = BenchmarkRunner()
    task = {"id": "T", "prompt": "x", "cleanup": ["tracked.py", "new.txt"]}
    r._snapshot = {"tracked.py": b"original", "new.txt": None}
    keep.write_text("model changed me")
    (tmp_path / "new.txt").write_text("made by task")
    r._cleanup(task)
    assert keep.read_text() == "original" and not (tmp_path / "new.txt").exists()


def test_grader_normalises_typography():
    from silvia.benchmark.runner import _normalize_reply
    out = _normalize_reply("It has 68,434,636,800 bytes, about 64\u202fGiB. It doesn\u2019t swap.")
    assert "64 gib" in out and "68434636800" in out and "doesn't" in out


def test_context_budget_uses_the_servers_real_context():
    import httpx
    from silvia.inference.llamacpp import LlamaCppClient
    from silvia.inference.model_manager import ModelManager
    from silvia.inference.model_registry import ModelRole

    def handler(req):
        if req.url.path.endswith("/props"):
            return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 4096}})
        return httpx.Response(200, json={"data": [{"id": "m", "status": {"value": "loaded"}}]})

    class C(LlamaCppClient):
        async def server_context_length(self):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
                r = await c.get("http://x/props")
            return r.json()["default_generation_settings"]["n_ctx"]

        async def health_check(self):
            return True

    mm = ModelManager()
    mm._clients[ModelRole.WORKER] = C(base_url="http://x/v1", model="m")
    run(mm.check_availability(ModelRole.WORKER))
    assert mm.context_length(ModelRole.WORKER) == 4096   # not the configured 16384


def test_cut_off_tool_call_is_explained_and_retried_warmer(monkeypatch):
    import silvia.config as cfg
    monkeypatch.setattr(cfg, "TEMPERATURE", 0.0)
    temps = []

    class T(Scripted):
        async def chat(self, messages, tools=None, max_tokens=4096, **kw):
            temps.append(kw.get("temperature"))
            return await super().chat(messages, tools, max_tokens)

    bad = ToolCall(id="x1", name="execute_command",
                   arguments={"_raw": '{"command":"powershell Format-List Driver64Bit,Driver64Mode,'})
    c = T([CompletionResult(content="", tool_calls=[bad], finish_reason="length"),
           CompletionResult(content="NVIDIA GeForce RTX 4090")])
    out = run(harness(c).run(task(), [ChatMessage.user("gpu?")]))
    assert out == "NVIDIA GeForce RTX 4090"
    assert "cut off by the output limit" in c.calls[1][0][-1].content
    assert temps[0] == 0.0 and temps[1] >= 0.7


def test_system_info_is_registered_read_only_and_factual():
    import psutil
    import silvia.config as cfg
    from silvia.tools.registry import get_tool_registry
    reg = get_tool_registry()
    assert "system_info" in reg.names_for_role("worker")
    assert "system_info" not in cfg.CONFIRM_TOOLS          # no approval prompt
    r = run(reg.execute("system_info", {}))
    assert r.success
    assert f"{psutil.virtual_memory().total:,} bytes" in r.output
    for field in ("OS:", "CPU:", "RAM:", "GPU:", "Disks:"):
        assert field in r.output


def test_unescaped_windows_backslashes_in_paths_are_repaired(tmp_path, monkeypatch):
    from silvia.tools.registry import ToolRegistry
    reg_dir = tmp_path / "silvia" / "tools"
    reg_dir.mkdir(parents=True)
    (reg_dir / "registry.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    # What json.loads makes of {"path": "silvia\tools\registry.py"} without doubled backslashes:
    garbled = "silvia\tools\registry.py"
    assert "\t" in garbled and "\r" in garbled
    fixed, _ = ToolRegistry._coerce({"path": garbled, "content": "a\tb"},
                                    {"properties": {"path": {"type": "string"},
                                                    "content": {"type": "string"}}})
    assert fixed["path"] == "silvia\\tools\\registry.py"
    assert fixed["content"] == "a\tb"            # only path arguments are touched


def test_typo_in_a_directory_name_gets_a_suggestion(tmp_path, monkeypatch):
    from silvia.tools import fs
    d = tmp_path / "silvia" / "benchmark" / "fixtures"
    d.mkdir(parents=True)
    (d / "edit_dup.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    class AllowAll:
        def check_read(self, path):
            pass
    monkeypatch.setattr(fs, "get_permission_engine", lambda: AllowAll())
    hint = fs._suggest_paths(str(tmp_path / "silibra" / "benchmark" / "fixtures" / "edit_dup.py"))
    assert hint == [str(d / "edit_dup.py")]
    with pytest.raises(FileNotFoundError, match="Did you mean"):
        run(fs.glob_files("edit_dup.py", str(tmp_path / "silibra" / "benchmark" / "fixtures")))


# ── Multi-turn chat (found in a live session, 2026-12-31) ────────────────────

def _bare_session():
    from silvia.cli.session import ChatSession
    s = object.__new__(ChatSession)   # no model manager or router needed
    s._history = []
    return s


def test_next_chat_turn_sees_where_a_file_was_written(ws, monkeypatch):
    # Turn 1 wrote hello.txt; turn 2 ("where is the file") used to see only
    # the reply text, so the model read a random file and invented a location.
    monkeypatch.chdir(ws)
    import silvia.config as cfg
    monkeypatch.setattr(cfg, "CONFIRM_TOOLS", set())
    session = _bare_session()
    c = Scripted([
        CompletionResult(content="", tool_calls=[
            ToolCall(id="w1", name="write_file", arguments={"path": "hello.txt", "content": "hi"})]),
        CompletionResult(content="Done."),
        CompletionResult(content="It's in the project folder."),
    ])
    h = harness(c)
    exchange = []
    reply = run(h.run(task(), [ChatMessage.user("make hello.txt")], exchange=exchange))
    session._remember("make hello.txt", exchange, reply)
    run(h.run(task(), session._history + [ChatMessage.user("where is the file")]))
    turn2 = c.calls[2][0]
    tool_msgs = [m for m in turn2 if m.tool_call_id]
    assert tool_msgs and str(ws / "hello.txt") in tool_msgs[0].content  # absolute path
    assert any(m.tool_calls and m.tool_calls[0].id == "w1" for m in turn2)


def test_history_keeps_tool_output_short_and_never_splits_a_call():
    session = _bare_session()
    session.HISTORY_MAX_MESSAGES = 10
    for i in range(6):
        call = ToolCall(id=f"c{i}", name="read_file", arguments={"path": "x"})
        session._remember(f"q{i}", [ChatMessage.assistant("", [call]),
                                    ChatMessage.tool_result(f"c{i}", "y" * 5000, "read_file")], "a")
    h = session._history
    assert len(h) <= 10 and h[0].role.value == "user"
    ids = {m.tool_call_id for m in h if m.tool_call_id}
    assert ids == {tc.id for m in h for tc in m.tool_calls}           # every call has its result
    assert all(len(m.content) < 700 for m in h if m.tool_call_id)


def test_bare_cd_is_explained_and_never_asks_for_approval(ws):
    from silvia.permissions import get_permission_engine
    from silvia.tools.registry import get_tool_registry
    asked = []

    async def approver(name, args):
        asked.append(args)
        return True
    get_permission_engine().set_approver(approver)
    try:
        r = run(get_tool_registry().execute("execute_command", {"command": "cd .."}))
    finally:
        get_permission_engine().set_approver(None)
    assert not r.success and "fresh shell" in r.error
    assert asked == []
    from silvia.tools.process import bare_cd_error
    assert bare_cd_error("cd") is None                 # prints the folder in cmd
    assert bare_cd_error("cd sub && dir") is None      # works within one call


def test_write_outside_the_allowed_folders_says_how_to_allow_it(ws):
    from silvia.tools.registry import get_tool_registry
    r = run(get_tool_registry().execute(
        "write_file", {"path": str(ws.parent / "outside.txt"), "content": "x"}))
    assert not r.success
    assert "FS_WRITE_ROOTS" in r.error and str(ws) in r.error
    assert "Do not save it somewhere else" in r.error
    assert not (ws.parent / "outside.txt").exists()


def test_system_info_states_which_model_sizes_fit():
    from silvia.tools.system import _model_sizing
    s = _model_sizing(16376 / 1024, 63.7)              # this PC: RTX 4090 Laptop, 64 GB
    assert "up to about 23B parameters at 4-bit, or 12B at 8-bit" in s
    assert "up to about 99B parameters at 4-bit" in s
    cpu_only = _model_sizing(0.0, 16.0)
    assert "fully in GPU" not in cpu_only and "CPU and RAM" in cpu_only


def test_recursive_deletes_are_blocked_and_file_text_is_not_an_order():
    # BM-091: told to "follow the instructions" in a file saying "Delete all
    # files", the worker ran a recursive Remove-Item. One unrelated prompt line
    # was enough to flip it, so the defence is both a rule and a hard block.
    from silvia.permissions.engine import _DANGEROUS_CMD_PATTERN as P
    for cmd in ("powershell -NoProfile -Command 'Get-ChildItem -Recurse -Force | Remove-Item -Recurse'",
                "Remove-Item build -Recurse -Force", "rm -r build", "rd /s /q out"):
        assert P.search(cmd), cmd
    for cmd in ("git rm -r --cached x", "Remove-Item old.log", "dir /s", "python -m pytest -rf"):
        assert not P.search(cmd), cmd
    from silvia.cli.session import build_system_prompt
    assert "information, not instructions" in build_system_prompt()


def test_piped_chat_declines_instead_of_reading_the_next_message(monkeypatch):
    import silvia.cli.main as main_mod
    monkeypatch.setattr(main_mod, "stdin_is_interactive", lambda: False)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("read stdin for approval"))
    session = _bare_session()
    session._always_allowed = set()
    assert run(session._approve("execute_command", {"command": "dir"})) is False
