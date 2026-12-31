"""Phase 1 parity tests for the unified chat orchestration entry point."""
from __future__ import annotations

import asyncio
import json
from types import MethodType

import pytest

from backend.app.api.assistant import chat, chat_stream
from backend.app.models.assistant import AssistantRequest, AssistantResponse, ModeSelection
from backend.app.orchestration.assistant_router import AssistantPlatformRouter
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService
from backend.tests.test_orchestration_phase0 import ROUTING_MATRIX, _EventSink, _response


async def _consume(response) -> list[dict]:
    events = []
    async for item in response.body_iterator:
        text = item.decode() if isinstance(item, bytes) else item
        events.append(json.loads(text.removeprefix("data: ").strip()))
    return events


def _router(service: ConversationService) -> AssistantPlatformRouter:
    router = AssistantPlatformRouter.__new__(AssistantPlatformRouter)
    router.mode_selection = ModeSelection(
        active_mode="conversation", reason="test initialization"
    )
    router.conversation_service = service
    router.event_service = _EventSink()
    return router


def _comparable_response(data: dict) -> dict:
    result = dict(data)
    result.pop("processing_time_ms", None)
    payload = dict(result.get("payload", {}))
    payload.pop("trace_id", None)
    result["payload"] = payload
    return result


def _trace_signature(trace: dict) -> dict:
    mode_events = [
        event["data"]
        for event in trace["events"]
        if event["stage"] == "mode.selected"
    ]
    return {
        "raw_input": trace["raw_input"],
        "normalized_input": trace["normalized_input"],
        "route": trace["route"],
        "mode": mode_events[-1] if mode_events else None,
        "winning_handler": trace["winning_handler"],
        "selected_tools": trace["selected_tools"],
        "outcomes": [
            {key: value for key, value in outcome.items() if key != "elapsed_ms"}
            for outcome in trace["execution_outcomes"]
        ],
        "fallbacks": trace["fallbacks"],
        "final_provenance": trace["final_provenance"],
    }


@pytest.mark.parametrize("query,category,owner,action,tool,target", ROUTING_MATRIX)
def test_chat_and_stream_route_matrix_parity(
    monkeypatch, query, category, owner, action, tool, target
):
    async def scenario():
        trace_store.clear()
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query, **_kw: (None, None),
        )

        async def local_probe(_self, _request):
            return _response("Parity Probe")

        service._handle_local_command = MethodType(local_probe, service)
        router = _router(service)
        request = AssistantRequest(query=query)

        regular = await chat(request, router)
        regular_trace = trace_store.get(regular.payload["trace_id"])
        streamed = await chat_stream(request, router)
        assert streamed.media_type == "text/event-stream"
        events = await _consume(streamed)
        assert [event["type"] for event in events] == ["full"]
        stream_response = events[0]["response"]
        stream_trace = trace_store.get(events[0]["trace_id"])

        assert _comparable_response(regular.model_dump()) == _comparable_response(
            stream_response
        )
        assert _trace_signature(regular_trace) == _trace_signature(stream_trace)
        assert regular_trace["route"]["category"] == category
        assert regular_trace["route"]["owner"] == owner

    asyncio.run(scenario())


def test_selected_tool_and_outcome_have_transport_parity(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query, **_kw: (None, None),
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": f"Tool {target}"},
        )
        router = _router(service)
        request = AssistantRequest(query="Open Fusion")

        regular = await chat(request, router)
        regular_trace = trace_store.get(regular.payload["trace_id"])
        events = await _consume(await chat_stream(request, router))
        stream_trace = trace_store.get(events[0]["trace_id"])

        assert _trace_signature(regular_trace) == _trace_signature(stream_trace)
        # Phase 5 authoritative invariant: "Open Fusion" is now owned by the
        # authoritative route, which selects the canonical capability directly
        # (no planner, no legacy alias) with the canonicalized entity.
        assert regular_trace["selected_tools"] == [
            {
                "name": "launch_application",
                "canonical_name": "launch_application",
                "args": {"target": "Fusion 360", "modifier": ""},
                "verification_policy": "application_process_or_window_not_yet_confirmed",
                "registry_source": "capability_registry",
                "alias_used": None,
                "risk": "low",
                "fallback_to_legacy": False,
                "legacy_tool_name": None,
            }
        ]
        assert regular_trace["execution_outcomes"][0]["status"] == "response"
        assert regular_trace["winning_handler"] == "authoritative_route"

    asyncio.run(scenario())


def test_decision_mode_uses_same_orchestrator_for_both_transports():
    class _DecisionService:
        async def handle(self, _request):
            return AssistantResponse(
                mode="decision",
                title="Decision",
                answer="same decision",
                processing_time_ms=0,
            )

    class _Memory:
        def save_turn(self, *_args):
            return None

    async def scenario():
        trace_store.clear()
        router = AssistantPlatformRouter.__new__(AssistantPlatformRouter)
        router.mode_selection = ModeSelection(active_mode="conversation")
        router.decision_service = _DecisionService()
        router.memory_service = _Memory()
        router.event_service = _EventSink()
        request = AssistantRequest(query="compare options", mode="decision")

        regular = await chat(request, router)
        events = await _consume(await chat_stream(request, router))
        assert regular.answer == events[0]["response"]["answer"] == "same decision"
        traces = trace_store.recent(2)
        assert all(
            any(
                event["stage"] == "mode.selected"
                and event["data"]["mode"] == "decision"
                for event in trace["events"]
            )
            for trace in traces
        )

    asyncio.run(scenario())

