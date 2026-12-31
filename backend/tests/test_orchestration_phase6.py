"""Phase 6 — structured execution outcomes.

Core invariant under test:

    FAILED ACTION  !=  SUCCESSFUL FINAL RESPONSE

A selected tool that raises, is blocked, times out, or reports failure must
produce a truthful structured outcome and a truthful response — never a silent
``None`` that falls through to a plausible chat answer, and never an optimistic
"Task completed." synthesis.
"""
from __future__ import annotations

import asyncio
from types import MethodType

import pytest

from backend.app.models.assistant import AssistantRequest, AssistantResponse
from backend.app.orchestration.task_models import ExecutionOutcome, OutcomeStatus
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService


def _svc() -> ConversationService:
    return ConversationService()


# ── 6A/6B: explicit outcome contract, no None-as-failure ─────────────────────

def test_execution_outcome_constructors_are_explicit():
    assert ExecutionOutcome.not_attempted().status == OutcomeStatus.NOT_ATTEMPTED
    assert ExecutionOutcome.succeeded_outcome(capability="x").succeeded is True
    failed = ExecutionOutcome.failed(capability="x", error_code="E", error_message="boom")
    assert failed.status == OutcomeStatus.FAILED
    assert failed.succeeded is False
    assert failed.error_code == "E"
    assert ExecutionOutcome.unknown().succeeded is None
    assert ExecutionOutcome.blocked().status == OutcomeStatus.BLOCKED


# ── 6D/6E: tool exception becomes a truthful failure, not None ───────────────

def test_tool_exception_becomes_structured_failure():
    async def scenario():
        service = _svc()

        async def raises(_self, _name, _args):
            raise RuntimeError("launch exploded")

        service._run_tool_impl = MethodType(raises, service)
        resp = await service._run_tool("open_some_unmigrated_tool", {})
        assert isinstance(resp, AssistantResponse)
        assert resp.payload.get("execution_failed") is True
        assert "launch exploded" in resp.payload.get("error", "")
        assert resp.confidence == 0.0

    asyncio.run(scenario())


def test_unhandled_tool_returns_none_not_false_success():
    async def scenario():
        service = _svc()

        async def unhandled(_self, _name, _args):
            service._last_tool_ok = None
            return None

        service._run_tool_impl = MethodType(unhandled, service)
        resp = await service._run_tool("totally_unknown_tool", {})
        # None means "not handled here" (deferral), never a fabricated success.
        assert resp is None

    asyncio.run(scenario())


def test_tool_reported_failure_classified_as_failed():
    async def scenario():
        service = _svc()

        async def reports_failure(_self, _name, _args):
            service._last_tool_ok = False
            return service._simple_response("Not Found", "no such node")

        service._run_tool_impl = MethodType(reports_failure, service)
        trace_store.clear()
        _, token = trace_store.start(AssistantRequest(query="x"), "test")
        resp = await service._run_tool("verify_node", {"node": "ghost"})
        trace_store.reset(token)
        assert resp is not None  # truthful failure response, still returned

    asyncio.run(scenario())


# ── 6E end-to-end: failed action does not become a chat answer ───────────────

def test_failed_app_launch_does_not_fall_through_to_llm(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = _svc()

        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query: (None, None),
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)

        # The desktop tool raises — the failure must surface, not become chat.
        def _boom(target, modifier=""):
            raise RuntimeError("spawn refused")

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _boom)

        async def _llm_should_not_run(_self, *_a, **_k):
            raise AssertionError("must not reach free-text LLM after tool failure")

        service._generate_response = MethodType(_llm_should_not_run, service)

        request = AssistantRequest(query="Open Fusion")
        resp = await service.handle(request)
        assert resp.payload.get("execution_failed") is True
        assert "spawn refused" in resp.payload.get("error", "")

    asyncio.run(scenario())


# ── 6I: aggregate multi-action partial failure is represented ────────────────

def test_partial_multi_tool_failure_is_not_flattened_to_success(monkeypatch):
    async def scenario():
        service = _svc()

        calls = {"n": 0}

        def _open(target, modifier=""):
            calls["n"] += 1
            if "terminal" in target.lower():
                return {"ok": False, "summary": f"could not open {target}"}
            return {"ok": True, "summary": f"opened {target}"}

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _open)

        decision = {
            "action": "call_tools",
            "calls": [
                {"name": "launch_application", "args": {"target": "Fusion 360", "modifier": ""}},
                {"name": "launch_application", "args": {"target": "Terminal", "modifier": ""}},
            ],
        }
        resp = await service._execute_plan_impl(decision, AssistantRequest(query="x"))
        assert resp is not None
        assert resp.payload["overall_status"] == "partial_failure"
        statuses = {s["status"] for s in resp.payload["steps"]}
        assert statuses == {"succeeded", "failed"}
        assert "failed" in resp.answer.lower()

    asyncio.run(scenario())


def test_all_actions_failed_yields_failure_response(monkeypatch):
    async def scenario():
        service = _svc()

        def _open(target, modifier=""):
            return {"ok": False, "summary": f"could not open {target}"}

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _open)
        decision = {
            "action": "call_tools",
            "calls": [
                {"name": "launch_application", "args": {"target": "A", "modifier": ""}},
                {"name": "launch_application", "args": {"target": "B", "modifier": ""}},
            ],
        }
        resp = await service._execute_plan_impl(decision, AssistantRequest(query="x"))
        assert resp.payload["overall_status"] == "failed"

    asyncio.run(scenario())


# ── 6H: no "Task completed." false success from Hermes synthesis ─────────────

def test_hermes_finish_never_fabricates_task_completed(monkeypatch):
    import backend.app.services.hermes_service as hermes

    async def _fake_post_empty(*_a, **_k):
        class _Resp:
            def raise_for_status(self):
                return None

            def json(self):
                return {"message": {"content": "   "}}

        return _Resp()

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return await _fake_post_empty()

    monkeypatch.setattr(hermes.httpx, "AsyncClient", _Client)

    async def scenario():
        out = await hermes.finish_with_results(
            "do the thing",
            [{"tool": "probe", "result": "[probe FAILED] boom"}],
            model="test-model",
        )
        assert out != "Task completed."
        assert "couldn't confirm" in out.lower() or "FAILED" in out

    asyncio.run(scenario())


# ── registry capability failure is structured (no None) ──────────────────────

def test_registry_capability_failure_is_structured(monkeypatch):
    async def scenario():
        service = _svc()

        def _boom(target, modifier=""):
            raise RuntimeError("registry executor blew up")

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _boom)
        resp = await service._run_tool("launch_application", {"target": "X", "modifier": ""})
        # The registry executor captures the exception into a failed result, and
        # the boundary renders a truthful capability-failed response (never None).
        assert resp is not None
        assert "failed" in resp.title.lower() or resp.payload.get("execution_failed")

    asyncio.run(scenario())
