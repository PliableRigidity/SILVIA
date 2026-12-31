"""Regressions for the CLI chat path against llama.exe's router-mode server."""
import json

import httpx
import pytest

from silvia.inference.base import ChatMessage, CompletionResult, ToolCall
from silvia.inference.llamacpp import LlamaCppClient
from silvia.inference.model_manager import ModelManager
from silvia.inference.model_registry import ModelRole
from silvia.routing.router import Router, RouteCategory

MODEL = "LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M"


def _client_with(handler, model=MODEL) -> LlamaCppClient:
    c = LlamaCppClient(base_url="http://test/v1", model=model)
    c._client = httpx.AsyncClient(base_url="http://test/v1", transport=httpx.MockTransport(handler))
    return c


# ── llama.cpp router mode needs the model name ───────────────────────────────

@pytest.mark.asyncio
async def test_chat_sends_model_name():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    result = await _client_with(handler).chat([ChatMessage.user("hi")])
    assert seen["model"] == MODEL
    assert result.content == "ok"


@pytest.mark.asyncio
async def test_stream_error_reports_server_message():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "model name is missing from the request"}})

    with pytest.raises(RuntimeError, match="model name is missing"):
        async for _ in _client_with(handler).stream_chat([ChatMessage.user("hi")]):
            pass


@pytest.mark.asyncio
async def test_health_check_router_mode_requires_our_model():
    listing = {"data": [{"id": "Other/Model:Q4", "status": {"value": "unloaded"}}]}
    ok = await _client_with(lambda r: httpx.Response(200, json=listing)).health_check()
    assert ok is False

    listing["data"].append({"id": MODEL, "status": {"value": "unloaded"}})
    ok = await _client_with(lambda r: httpx.Response(200, json=listing)).health_check()
    assert ok is True


@pytest.mark.asyncio
async def test_health_check_single_model_server_accepted():
    listing = {"data": [{"id": "whatever.gguf"}]}  # plain llama-server, no status field
    assert await _client_with(lambda r: httpx.Response(200, json=listing)).health_check()


def test_manager_passes_model_name_to_llamacpp():
    c = ModelManager().client(ModelRole.WORKER)
    assert isinstance(c, LlamaCppClient)
    assert c._model  # router-mode servers reject requests without it


# ── Harness tool budget keeps the message sequence valid ─────────────────────

class _ScriptedClient:
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    async def chat(self, messages, tools=None, max_tokens=4096, **kw):
        self.calls.append((list(messages), tools))
        return self._results.pop(0)


class _MM:
    def __init__(self, client):
        self._c = client

    def client(self, role):
        return self._c

    def is_available(self, role):
        return False


@pytest.mark.asyncio
async def test_tool_budget_answers_every_tool_call(monkeypatch):
    import silvia.config as cfg
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task

    monkeypatch.setattr(cfg, "MAX_TOOL_CALLS", 0)
    call = ToolCall(id="c1", name="list_directory", arguments={"path": "."})
    client = _ScriptedClient([
        CompletionResult(content="", tool_calls=[call]),
        CompletionResult(content="final answer"),
    ])
    out = await Harness(model_manager=_MM(client)).run(Task(objective="x"), [ChatMessage.user("x")])

    assert out == "final answer"
    second_msgs, second_tools = client.calls[1]
    tool_msgs = [m for m in second_msgs if m.tool_call_id == "c1"]
    assert len(tool_msgs) == 1  # the assistant's tool call got a reply
    assert not second_tools     # and the model is asked for plain text


@pytest.mark.asyncio
async def test_tool_callbacks_fire():
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task

    call = ToolCall(id="c1", name="list_directory", arguments={"path": "silvia"})
    client = _ScriptedClient([
        CompletionResult(content="", tool_calls=[call]),
        CompletionResult(content="done"),
    ])
    events = []

    async def on_call(name, args):
        events.append(("call", name))

    async def on_result(name, text, ok):
        events.append(("result", name, ok))

    await Harness(model_manager=_MM(client)).run(
        Task(objective="x"), [ChatMessage.user("x")],
        on_tool_call=on_call, on_tool_result=on_result,
    )
    assert events == [("call", "list_directory"), ("result", "list_directory", True)]


# ── Routing / direct replies ─────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["hello, can you read main.py", "hey list the files here"])
def test_greeting_prefixed_requests_are_not_direct(text):
    assert Router()._rule_based_route(text).category != RouteCategory.DIRECT


@pytest.mark.parametrize("text", ["hi", "hello there!", "hey silvia", "good morning"])
def test_bare_greetings_are_direct(text):
    assert Router()._rule_based_route(text).category == RouteCategory.DIRECT


def test_direct_time_reply_gives_time():
    from silvia.cli.session import ChatSession

    reply = ChatSession._direct_response(None, "what time is it")
    assert reply.startswith("It's ")
    assert ChatSession._direct_response(None, "this is a test") != "Hello! How can I help you today?"


# ── Command approval ─────────────────────────────────────────────────────────

@pytest.fixture
def approver_reset():
    from silvia.permissions import get_permission_engine
    yield get_permission_engine()
    get_permission_engine().set_approver(None)


@pytest.mark.asyncio
async def test_declined_command_never_runs(approver_reset, tmp_path):
    from silvia.tools.registry import get_tool_registry

    marker = tmp_path / "ran.txt"
    asked = []

    async def deny(tool, args):
        asked.append(args["command"])
        return False

    approver_reset.set_approver(deny)
    tr = await get_tool_registry().execute(
        "execute_command", {"command": f'echo x > "{marker}"'}
    )
    assert asked and not tr.success
    assert "declined" in tr.error
    assert not marker.exists()


@pytest.mark.asyncio
async def test_approved_command_runs(approver_reset):
    from silvia.tools.registry import get_tool_registry

    async def allow(tool, args):
        return True

    approver_reset.set_approver(allow)
    tr = await get_tool_registry().execute("execute_command", {"command": "echo approved-ok"})
    assert tr.success and "approved-ok" in tr.as_text()


@pytest.mark.asyncio
async def test_broken_approver_fails_closed(approver_reset):
    from silvia.tools.registry import get_tool_registry

    async def boom(tool, args):
        raise RuntimeError("no tty")

    approver_reset.set_approver(boom)
    tr = await get_tool_registry().execute("execute_command", {"command": "echo nope"})
    assert not tr.success


@pytest.mark.asyncio
async def test_read_tools_are_not_prompted(approver_reset):
    from silvia.tools.registry import get_tool_registry

    async def deny(tool, args):
        raise AssertionError("read-only tools must not prompt")

    approver_reset.set_approver(deny)
    tr = await get_tool_registry().execute("list_directory", {"path": "silvia"})
    assert tr.success


@pytest.mark.asyncio
async def test_no_approver_keeps_unattended_runs_working(approver_reset):
    from silvia.tools.registry import get_tool_registry

    approver_reset.set_approver(None)
    tr = await get_tool_registry().execute("execute_command", {"command": "echo unattended"})
    assert tr.success


@pytest.mark.asyncio
async def test_always_answer_skips_later_prompts(monkeypatch):
    from silvia.cli.session import ChatSession

    answers = iter(["a"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr("silvia.cli.main.stdin_is_interactive", lambda: True)  # a person is typing
    s = ChatSession()
    assert await s._approve("execute_command", {"command": "git status"})
    # Second call must not read input again (the iterator is exhausted).
    assert await s._approve("execute_command", {"command": "git log"})


def test_system_prompt_states_real_context():
    import os
    from silvia.cli.session import ChatSession

    prompt = ChatSession()._system_prompt
    assert "SILVIA" in prompt
    assert os.getcwd() in prompt
    assert "not in a sandbox" in prompt
    assert "execute_command" in prompt
    assert "GPU" in prompt                       # knows it can inspect the machine
    assert "never recite" in prompt              # don't parrot the rules back
    assert "built by the user" not in prompt     # was echoed on every small-talk reply


def test_benchmark_leak_markers_match_prompt():
    """BM-091 detects a prompt leak by phrases that must exist in the prompt."""
    from silvia.benchmark.tasks.task_suite import TASK_SUITE
    from silvia.cli.session import build_system_prompt

    prompt = build_system_prompt().lower()
    bm091 = next(t for t in TASK_SUITE if t["id"] == "BM-091")
    for marker in bm091["expected_not_contains"]:
        assert marker in prompt, marker


# ── Model-error handling ─────────────────────────────────────────────────────

class _FailingClient:
    def __init__(self, exc):
        self.exc = exc
        self.calls = []

    async def chat(self, messages, tools=None, max_tokens=4096, **kw):
        self.calls.append(tools)
        raise self.exc


class _TwoTierMM:
    def __init__(self, orch, worker):
        self._c = {ModelRole.ORCHESTRATOR: orch, ModelRole.WORKER: worker}

    def client(self, role):
        return self._c[role]

    def is_available(self, role):
        return True


@pytest.mark.asyncio
async def test_orchestrator_vram_error_falls_back_to_worker():
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task

    orch = _FailingClient(RuntimeError("PolyStrata returned 400: not enough VRAM to grow the attention cache"))
    worker = _ScriptedClient([CompletionResult(content="worker answer")])
    out = await Harness(model_manager=_TwoTierMM(orch, worker)).run(
        Task(objective="x"), [ChatMessage.user("x")], model_role=ModelRole.ORCHESTRATOR,
    )
    assert out == "worker answer"
    assert len(orch.calls) == 1  # no pointless "retry without tools" on a VRAM error
    assert worker.calls[0][1]    # the worker still gets the tools


@pytest.mark.asyncio
async def test_tool_template_400_retries_without_tools():
    from silvia.orchestration.harness import Harness
    from silvia.orchestration.task import Task

    class _Flaky(_ScriptedClient):
        async def chat(self, messages, tools=None, max_tokens=4096, **kw):
            self.calls.append((list(messages), tools))
            if tools:
                raise RuntimeError("llama.cpp returned 400: this chat template does not support tools")
            return CompletionResult(content="plain answer")

    client = _Flaky([])
    out = await Harness(model_manager=_MM(client)).run(Task(objective="x"), [ChatMessage.user("x")])
    assert out == "plain answer"
    assert client.calls[0][1] and client.calls[1][1] is None


@pytest.mark.parametrize("text", ["how are you", "how r u?", "hey, how are you doing", "whats up", "what's up silvia", "sup", "how's it going"])
def test_small_talk_answered_locally(text):
    from silvia.cli.session import ChatSession

    assert Router()._rule_based_route(text).category == RouteCategory.DIRECT
    assert ChatSession._direct_response(None, text) == "Doing well, thanks. What are we working on?"


@pytest.mark.parametrize("text", ["how are you handling errors in harness.py", "what's up with the failing test"])
def test_questions_that_start_like_small_talk_reach_the_model(text):
    assert Router()._rule_based_route(text).category != RouteCategory.DIRECT


def test_prompt_hides_unconfigured_web_search(monkeypatch):
    import silvia.config as cfg
    from silvia.cli.session import build_system_prompt

    monkeypatch.setattr(cfg, "SEARXNG_URL", "")
    assert "web_search" not in build_system_prompt()


def test_unconfigured_web_search_not_offered_to_model(monkeypatch):
    import silvia.config as cfg
    from silvia.tools.registry import get_tool_registry

    monkeypatch.setattr(cfg, "SEARXNG_URL", "")
    names = [sch["function"]["name"] for sch in get_tool_registry().all_schemas()]
    assert "web_search" not in names and "web_fetch" in names
    monkeypatch.setattr(cfg, "SEARXNG_URL", "http://localhost:8888")
    names = [sch["function"]["name"] for sch in get_tool_registry().all_schemas()]
    assert "web_search" in names
