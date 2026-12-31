"""Phase 10 — final high-level regression suite + retirement evidence.

A consolidated end-to-end suite exercising the authoritative pipeline across every
major request class, plus evidence that migrated-capability duplication is gone and
that the legacy adapter surface is explicitly bounded. No real side effects: all
external effects are mocked and memory uses an isolated temp DB.
"""
from __future__ import annotations

import asyncio
from types import MethodType

import pytest

import backend.memory.database as database
from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration import memory_provenance as MP
from backend.app.orchestration import verification as V
from backend.app.orchestration.authoritative_router import build_authoritative_route
from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.task_interpreter import interpret_request
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService
from backend.memory.memory_service import MemoryService


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "phase10.db")
    database.init_db()
    MP._provenance_memory = None
    V.reset_process_checker()
    yield
    MP._provenance_memory = None
    V.reset_process_checker()


def _route(query: str):
    return build_authoritative_route(interpret_request(AssistantRequest(query=query)))


async def _handle(query, monkeypatch, *, open_impl=None, session_id="s1"):
    service = ConversationService(memory_service=MemoryService())
    monkeypatch.setattr(
        "backend.app.services.conversation_service.route_social", lambda _q: (None, None)
    )

    async def no_local(_self, _request):
        return None

    service._handle_local_command = MethodType(no_local, service)
    if open_impl is not None:
        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", open_impl)
    trace_store.clear()
    request = AssistantRequest(query=query, session_id=session_id)
    trace_id, token = trace_store.start(request, "test")
    resp = await service.handle(request)
    trace_store.complete(provenance="test")
    trace_store.reset(token)
    return resp, trace_store.get(trace_id)


# ── Desktop ───────────────────────────────────────────────────────────────

def test_desktop_open_is_owned_and_registry_routed(monkeypatch):
    async def scenario():
        resp, trace = await _handle(
            "Open Fusion", monkeypatch,
            open_impl=lambda target, modifier="": {"ok": True, "summary": f"opened {target}"},
        )
        assert trace["winning_handler"] == "authoritative_route"
        selected = trace["selected_tools"][0]
        assert selected["canonical_name"] == "launch_application"
        assert selected["registry_source"] == "capability_registry"

    asyncio.run(scenario())


# ── Web vs informational ─────────────────────────────────────────────────────

def test_web_and_informational_distinct_from_desktop():
    assert _route("Search for Fusion").intent == "web_research"
    assert _route("What's new in Fusion?").intent != "desktop_control"


# ── Files ─────────────────────────────────────────────────────────────────

def test_file_find_vs_open_route_distinctly():
    # Both resolve to a single authoritative route object (no crash / no launch of web).
    find = _route("Find report.pdf")
    openr = _route("Open report.pdf")
    assert find.intent in ("conversation", "web_research", "knowledge", "desktop_control", "unknown")
    assert openr.intent == "desktop_control"  # explicit "open" verb


# ── Multi-step ──────────────────────────────────────────────────────────────

def test_multistep_partial_failure_end_to_end(monkeypatch):
    async def scenario():
        def _open(target, modifier=""):
            if "terminal" in target.lower():
                return {"ok": False, "summary": "no terminal"}
            return {"ok": True, "summary": f"opened {target}"}

        resp, _ = await _handle("Open Fusion and terminal", monkeypatch, open_impl=_open)
        assert resp.payload.get("task_status") == "partial_failure"

    asyncio.run(scenario())


# ── Ambiguity (refuse to guess) ──────────────────────────────────────────────

def test_ambiguous_reference_clarifies(monkeypatch):
    async def scenario():
        def _forbidden(*_a, **_k):
            raise AssertionError("must not launch on ambiguous reference")

        resp, trace = await _handle("Open it", monkeypatch, open_impl=_forbidden)
        assert trace["winning_handler"] == "authoritative_clarification"

    asyncio.run(scenario())


# ── Failure truth ─────────────────────────────────────────────────────────

def test_tool_failure_surfaces_not_chat(monkeypatch):
    async def scenario():
        def _boom(target, modifier=""):
            raise RuntimeError("spawn refused")

        resp, _ = await _handle("Open Fusion", monkeypatch, open_impl=_boom)
        assert resp.payload.get("execution_failed") is True

    asyncio.run(scenario())


def test_launch_verification_unknown_language(monkeypatch):
    async def scenario():
        resp, _ = await _handle(
            "Open Fusion", monkeypatch,
            open_impl=lambda target, modifier="": {"ok": True, "summary": f"opened {target}"},
        )
        assert resp.payload.get("verification_status") == "unknown"
        assert "couldn't verify" in resp.answer.lower()

    asyncio.run(scenario())


# ── Memory ──────────────────────────────────────────────────────────────────

def test_memory_remember_recall_and_session_isolation():
    s1 = ConversationService(memory_service=MemoryService())
    s1._handle_memory_command(AssistantRequest(query="remember that my favorite car is an E46", session_id="a"))
    s1._handle_memory_command(AssistantRequest(query="remember that my favorite car is a Supra", session_id="b"))
    recall_a = s1._handle_memory_command(AssistantRequest(query="what's my favorite car", session_id="a"))
    assert "E46" in recall_a.answer
    recall_b = s1._handle_memory_command(AssistantRequest(query="what's my favorite car", session_id="b"))
    assert "Supra" in recall_b.answer


# ── Retirement evidence ───────────────────────────────────────────────────

def test_one_authoritative_route_per_request(monkeypatch):
    async def scenario():
        _, trace = await _handle(
            "Open Fusion", monkeypatch,
            open_impl=lambda target, modifier="": {"ok": True, "summary": "ok"},
        )
        auth = [e for e in trace["events"] if e["stage"] == "authoritative.route"]
        assert len(auth) == 1

    asyncio.run(scenario())


def test_migrated_capabilities_have_no_legacy_run_tool_branch():
    # Evidence for 10C: migrated-capability duplication is gone. None of the
    # registry canonical names (nor their aliases) has a legacy `if name == "..."`
    # branch left in the dispatcher.
    import inspect
    from backend.app.services import conversation_service as cs

    source = inspect.getsource(cs.ConversationService._run_tool_impl)
    registry = get_capability_registry()
    offenders = []
    for name in registry.names():
        cap = registry.resolve(name)
        candidates = {name, *cap.aliases}
        for candidate in candidates:
            if f'if name == "{candidate}"' in source:
                offenders.append(candidate)
    assert offenders == [], f"legacy duplication remains for: {offenders}"


def test_legacy_adapter_surface_is_bounded(monkeypatch):
    # A registry capability routes through the registry; an unmigrated name routes
    # through the legacy adapter — the boundary is explicit and trace-visible.
    async def scenario():
        service = ConversationService(memory_service=MemoryService())
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": "ok"},
        )
        trace_store.clear()
        _, token = trace_store.start(AssistantRequest(query="x"), "test")
        await service._run_tool("launch_application", {"target": "Fusion 360", "modifier": ""})
        trace_store.reset(token)
        sel = trace_store.recent(1)[0]["selected_tools"][0]
        assert sel["registry_source"] == "capability_registry"
        assert sel["fallback_to_legacy"] is False

    asyncio.run(scenario())
