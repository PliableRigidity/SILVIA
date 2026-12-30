"""Tests for inference layer — no live models required (tests the abstraction)."""
import pytest
from silvia.inference.base import ChatMessage, ChatRole, ToolCall, CompletionResult
from silvia.inference.model_registry import ModelRegistry, ModelRole, InferenceBackend
from silvia.inference.model_manager import ModelManager


# ── ChatMessage ────────────────────────────────────────────────────────────────

def test_chat_message_to_openai_basic():
    msg = ChatMessage.user("Hello")
    d = msg.to_openai()
    assert d["role"] == "user"
    assert d["content"] == "Hello"


def test_chat_message_system():
    msg = ChatMessage.system("Be helpful")
    assert msg.role == ChatRole.SYSTEM
    assert msg.to_openai()["role"] == "system"


def test_chat_message_assistant_with_tool_calls():
    tc = ToolCall(id="tc1", name="read_file", arguments={"path": "foo.py"})
    msg = ChatMessage.assistant("I'll read it", tool_calls=[tc])
    d = msg.to_openai()
    assert len(d["tool_calls"]) == 1
    assert d["tool_calls"][0]["function"]["name"] == "read_file"


def test_tool_call_to_openai():
    tc = ToolCall(id="abc123", name="write_file", arguments={"path": "x.txt", "content": "hi"})
    d = tc.to_openai()
    assert d["type"] == "function"
    assert d["function"]["name"] == "write_file"
    import json
    args = json.loads(d["function"]["arguments"])
    assert args["path"] == "x.txt"


def test_completion_result_has_tool_calls():
    tc = ToolCall(id="t1", name="glob", arguments={"pattern": "*.py"})
    result = CompletionResult(content="", tool_calls=[tc])
    assert result.has_tool_calls


def test_completion_result_no_tool_calls():
    result = CompletionResult(content="Plain text response")
    assert not result.has_tool_calls


# ── ModelRegistry ──────────────────────────────────────────────────────────────

def test_registry_has_all_roles():
    reg = ModelRegistry()
    for role in ModelRole:
        spec = reg.get(role)
        assert spec is not None
        assert spec.role == role


def test_registry_all_returns_list():
    reg = ModelRegistry()
    specs = reg.all()
    assert len(specs) == len(list(ModelRole))


def test_registry_backends_configured():
    reg = ModelRegistry()
    orchestrator = reg.get(ModelRole.ORCHESTRATOR)
    assert orchestrator.backend == InferenceBackend.POLYSTRATA

    worker = reg.get(ModelRole.WORKER)
    assert worker.backend == InferenceBackend.LLAMACPP

    router = reg.get(ModelRole.ROUTER)
    assert router.backend == InferenceBackend.LLAMACPP


def test_orchestrator_has_large_context():
    reg = ModelRegistry()
    spec = reg.get(ModelRole.ORCHESTRATOR)
    assert spec.context_length >= 32768


def test_router_uses_cpu():
    reg = ModelRegistry()
    spec = reg.get(ModelRole.ROUTER)
    assert spec.gpu_layers == 0  # CPU-only router


# ── ModelManager ───────────────────────────────────────────────────────────────

def test_manager_creates_clients():
    mm = ModelManager()
    # Creating clients should not raise even if servers aren't running
    for role in ModelRole:
        client = mm.client(role)
        assert client is not None


def test_manager_unavailable_by_default():
    mm = ModelManager()
    for role in ModelRole:
        # Not checked yet
        assert not mm.is_available(role)


@pytest.mark.asyncio
async def test_manager_check_availability_offline():
    mm = ModelManager()
    # Servers not running, all should be False
    result = await mm.check_all()
    for role in ModelRole:
        # Should return False, not raise
        assert isinstance(result.get(role, False), bool)


def test_manager_best_client_fallback():
    mm = ModelManager()
    # Even with nothing available, should return a client
    client, role = mm.best_available_client()
    assert client is not None
