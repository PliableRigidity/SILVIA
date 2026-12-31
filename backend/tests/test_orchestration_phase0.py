"""Phase 0 regression characterization for SILVIA orchestration.

The tests intentionally preserve current routing decisions, including known
misclassifications.  They perform no desktop, network, or filesystem actions.
"""
from __future__ import annotations

import asyncio
import json
from types import MethodType, SimpleNamespace

import pytest

from backend.app.api.assistant import chat, chat_stream
from backend.app.models.assistant import AssistantRequest, AssistantResponse
from backend.app.orchestration.execution_engine import ExecutionEngine
from backend.app.orchestration.tracing import record_trace, trace_store
from backend.app.services.command_router import classify, strip_wake_prefix
from backend.app.services.conversation_service import ConversationService
from backend.app.tools.planner import _regex_fallback


ROUTING_MATRIX = [
    ("Open Fusion", "application_control", "Launcher", "call_tool", "open_target", "Fusion"),
    ("Launch Fusion", "application_control", "Launcher", "call_tool", "open_target", "Fusion"),
    ("Start Fusion", "application_control", "Launcher", "call_tool", "open_target", "Fusion"),
    ("Search for Fusion", "web_search", "WebSearch", "final", None, None),
    ("Google Fusion", "conversation", "SocialEngine", "final", None, None),
    ("Look up Fusion", "web_search", "WebSearch", "final", None, None),
    ("What's new in Fusion?", "conversation", "SocialEngine", "final", None, None),
    ("Open terminal", "application_control", "Launcher", "call_tool", "open_target", "terminal"),
    ("Search for Windows Terminal", "web_search", "WebSearch", "final", None, None),
    ("Open my downloads folder", "application_control", "Launcher", "call_tool", "open_target", "my downloads"),
    ("Find report.pdf", "conversation", "SocialEngine", "final", None, None),
    ("Run python", "application_control", "Launcher", "call_tool", "open_target", "python"),
    ("Open Fusion and terminal", "application_control", "Launcher", "call_tools", None, None),
    ("Open Fusion, then open terminal", "application_control", "Launcher", "call_tools", None, None),
]


@pytest.mark.parametrize(
    "query,category,owner,action,tool,target",
    ROUTING_MATRIX,
)
def test_current_routing_matrix(query, category, owner, action, tool, target):
    route = classify(strip_wake_prefix(query))
    decision = _regex_fallback(query)
    assert (route.category, route.owner) == (category, owner)
    assert decision["action"] == action
    if tool is not None:
        assert decision["name"] == tool
        assert decision["args"]["target"] == target


class _EventSink:
    async def emit(self, *_args, **_kwargs):
        return None


class _ProbePlatform:
    def __init__(self, service):
        self.conversation_service = service
        self.event_service = _EventSink()

    async def orchestrate(self, request):
        record_trace("mode.selected", mode="conversation", reason="test probe")
        return await self.conversation_service.handle(request)


def _response(title: str = "Probe") -> AssistantResponse:
    return AssistantResponse(
        mode="conversation",
        title=title,
        answer="deterministic",
        reasoning="phase 0 probe",
        processing_time_ms=0,
    )


async def _consume_stream(response) -> list[dict]:
    events = []
    async for item in response.body_iterator:
        text = item.decode() if isinstance(item, bytes) else item
        assert text.startswith("data: ")
        events.append(json.loads(text[6:].strip()))
    return events


@pytest.mark.parametrize("query,category,owner,action,tool,target", ROUTING_MATRIX)
def test_chat_stream_end_to_end_records_route_without_side_effects(
    monkeypatch, query, category, owner, action, tool, target
):
    async def scenario():
        trace_store.clear()
        service = ConversationService()

        # Keep the real stream orchestration and classifier, but stop before any
        # capability execution.  Social routing is neutralized so every matrix
        # row reaches this deterministic local-command seam.
        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query, **_kw: (None, None),
        )

        async def local_probe(_self, _request):
            return _response("Local Probe")

        service._handle_local_command = MethodType(local_probe, service)
        platform = _ProbePlatform(service)

        streaming = await chat_stream(AssistantRequest(query=query), platform)
        events = await _consume_stream(streaming)
        assert events[-1]["type"] == "full"
        trace_id = events[-1]["trace_id"]
        trace = trace_store.get(trace_id)
        assert trace is not None
        assert trace["transport"] == "chat_stream"
        assert trace["normalized_input"] == query
        assert trace["route"]["category"] == category
        assert trace["route"]["owner"] == owner
        assert trace["winning_handler"] == "local_command_dispatcher"
        assert trace["final_provenance"] == "orchestration.response"

    asyncio.run(scenario())


def test_tool_exception_and_none_are_distinguishable(monkeypatch):
    async def scenario():
        service = ConversationService()
        request = AssistantRequest(query="probe")

        trace_store.clear()
        trace_id, token = trace_store.start(request, "test")

        async def returns_none(_self, _name, _args):
            return None

        service._run_tool_impl = MethodType(returns_none, service)
        # A tool that does not handle the request still returns None (deferral).
        assert await service._run_tool("probe_none", {"value": 1}) is None

        async def raises(_self, _name, _args):
            raise RuntimeError("probe failure")

        service._run_tool_impl = MethodType(raises, service)
        # Phase 6: a tool that raises becomes a truthful structured failure
        # response — never None, never an unhandled exception at the boundary.
        failure = await service._run_tool("probe_exception", {})
        assert failure is not None
        assert failure.payload.get("execution_failed") is True
        assert "probe failure" in failure.payload.get("error", "")

        trace_store.complete(provenance="test")
        trace_store.reset(token)
        outcomes = trace_store.get(trace_id)["execution_outcomes"]
        # The two cases remain distinguishable in the trace.
        assert [outcome["status"] for outcome in outcomes] == ["none", "exception"]

    asyncio.run(scenario())


def test_hermes_none_result_is_traced():
    class _NoneToolService:
        event_service = None

        async def _run_tool(self, _name, _args):
            return None

    async def scenario():
        trace_store.clear()
        trace_id, token = trace_store.start(AssistantRequest(query="probe"), "test")
        result = await ExecutionEngine(_NoneToolService())._execute_tool("missing", {"x": 1})
        assert result is None
        trace_store.complete(provenance="test")
        trace_store.reset(token)
        events = trace_store.get(trace_id)["events"]
        hermes = [event for event in events if event["stage"] == "hermes.tool_result"]
        assert hermes[-1]["status"] == "none"

    asyncio.run(scenario())


def test_planner_none_falls_through_to_streaming_llm(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query, **_kw: (None, None),
        )

        async def no_local(_self, _request):
            return None

        async def no_tool(_self, _name, _args):
            return None

        async def legacy_plan(_query, allow_web=False):
            return {"action": "call_tool", "name": "phase0_legacy_probe", "args": {}}

        async def llm_probe(_self, *_args, **_kwargs):
            return "fallback"

        service._handle_local_command = MethodType(no_local, service)
        service._run_tool_impl = MethodType(no_tool, service)
        service._generate_response = MethodType(llm_probe, service)
        monkeypatch.setattr("backend.app.services.conversation_service.plan", legacy_plan)
        platform = _ProbePlatform(service)

        streaming = await chat_stream(AssistantRequest(query="legacy probe"), platform)
        events = await _consume_stream(streaming)
        trace = trace_store.get(events[-1]["trace_id"])
        assert events[-1]["type"] == "full"
        assert trace["execution_outcomes"][-1]["status"] == "none"
        assert trace["fallbacks"][-1]["reason"] == "tool_plan_returned_none"
        assert trace["winning_handler"] == "operational_llm"

    asyncio.run(scenario())


def test_chat_and_stream_have_distinct_transport_provenance():
    class _Platform:
        event_service = _EventSink()

        async def orchestrate(self, _request):
            return _response("Non-stream Probe")

    async def scenario():
        trace_store.clear()
        request = AssistantRequest(query="transport probe")
        platform = _Platform()
        nonstream = await chat(request, platform)
        events = await _consume_stream(await chat_stream(request, platform))
        traces = trace_store.recent(2)
        assert nonstream.payload["trace_id"]
        assert events[-1]["response"]["payload"]["trace_id"]
        assert {trace["transport"] for trace in traces} == {"chat", "chat_stream"}
        assert {trace["final_provenance"] for trace in traces} == {
            "orchestration.response",
        }

    asyncio.run(scenario())
