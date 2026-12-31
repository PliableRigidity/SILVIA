"""Phase 4A contract tests for registry-backed desktop capabilities."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.execution_engine import _hermes_tools
from backend.app.orchestration.tracing import trace_store
from backend.app.services.command_router import classify
from backend.app.services.conversation_service import ConversationService


DESKTOP_NAMES = {
    "launch_application",
    "launch_registered_application",
    "open_url",
    "open_location",
    "lookup_application",
    "list_applications",
    "list_locations",
    "close_application",
    "application_status",
    "list_running_applications",
    "application_runtime",
}


def test_desktop_specs_generate_planner_and_hermes_exposure():
    registry = get_capability_registry()
    planner = {tool["name"] for tool in registry.planner_tools()}
    hermes = {tool["name"] for tool in _hermes_tools()}
    assert DESKTOP_NAMES <= planner
    assert DESKTOP_NAMES - {"lookup_application", "list_applications", "list_locations"} <= hermes
    assert registry.resolve("open_target").name == "launch_application"
    assert registry.resolve("open_app").name == "launch_registered_application"


def test_migrated_desktop_executor_and_planner_definitions_are_removed():
    root = Path(__file__).resolve().parents[2]
    conversation = (root / "backend/app/services/conversation_service.py").read_text(encoding="utf-8")
    planner = (root / "backend/app/tools/planner.py").read_text(encoding="utf-8")
    for legacy in (
        "open_target", "open_app", "open_url", "open_location", "show_app",
        "list_apps", "list_locations", "close_app", "app_status",
        "list_running_apps", "show_app_runtime",
    ):
        assert f'if name == "{legacy}"' not in conversation
        assert f"- {legacy}: args" not in planner


@pytest.mark.parametrize(
    "legacy,args,function,result,title",
    [
        ("open_target", {"target": "Fusion 360", "modifier": ""}, "open_target", {"ok": True, "summary": "spawned"}, "Opened"),
        ("open_target", {"target": "Windows Terminal", "modifier": ""}, "open_target", {"ok": True, "summary": "spawned"}, "Opened"),
        ("open_target", {"target": "Downloads", "modifier": "folder"}, "open_target", {"ok": True, "summary": "opened"}, "Opened"),
        ("open_url", {"url": "https://example.test"}, "open_url", {"ok": True, "summary": "opened"}, "Browser"),
        ("show_app", {"name": "Fusion 360"}, "show_app", {"ok": True, "summary": "found"}, "Application"),
        ("app_status", {"name": "Fusion 360"}, "app_status", {"ok": True, "summary": "not running"}, "App Status"),
    ],
)
def test_desktop_execution_uses_mocked_effect_boundary(monkeypatch, legacy, args, function, result, title):
    async def scenario():
        called = []
        monkeypatch.setattr(
            f"backend.app.tools.desktop_tool.{function}",
            lambda **kwargs: called.append(kwargs) or result,
        )
        response = await ConversationService()._run_tool(legacy, args)
        assert response.title == title
        assert called == [args]

    asyncio.run(scenario())


def test_search_for_fusion_is_not_desktop_control():
    route = classify("Search for Fusion")
    assert route.category == "web_search"
    assert route.owner == "WebSearch"


def test_missing_target_is_schema_failure_without_executor_call(monkeypatch):
    async def scenario():
        called = False

        def forbidden(**_kwargs):
            nonlocal called
            called = True
            raise AssertionError("effect boundary should not run")

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", forbidden)
        response = await ConversationService()._run_tool("open_target", {"target": "", "modifier": ""})
        assert response.title == "Invalid Tool Arguments"
        assert called is False

    asyncio.run(scenario())


def test_executor_exception_is_truthful_and_traced_without_legacy_fallback(monkeypatch):
    async def scenario():
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("spawn failed")),
        )
        trace_store.clear()
        trace_id, token = trace_store.start(AssistantRequest(query="Open Fusion"), "test")
        response = await ConversationService()._run_tool(
            "open_target", {"target": "Fusion 360", "modifier": ""}
        )
        trace_store.complete(provenance="test", response=response)
        trace_store.reset(token)
        trace = trace_store.get(trace_id)
        assert response.title == "Capability Failed"
        assert "spawn failed" in response.answer
        selected = trace["selected_tools"][0]
        assert selected["canonical_name"] == "launch_application"
        assert selected["fallback_to_legacy"] is False
        completed = [e for e in trace["events"] if e["stage"] == "capability.executor_completed"][-1]
        assert completed["status"] == "error"
        assert completed["data"]["executor_returned"] is False

    asyncio.run(scenario())

