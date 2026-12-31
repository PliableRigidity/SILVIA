"""Phase 4B contracts for read-only files and local information."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.execution_engine import _hermes_tools
from backend.app.services.conversation_service import ConversationService
from backend.app.tools.planner import _regex_fallback


READ_NAMES = {"search_files", "recent_files", "get_system_specs", "get_network_info", "get_process_info"}


def test_read_capabilities_are_registry_generated_and_duplicates_removed():
    registry = get_capability_registry()
    assert READ_NAMES <= {tool["name"] for tool in registry.planner_tools()}
    assert READ_NAMES <= {tool["name"] for tool in _hermes_tools()}
    root = Path(__file__).resolve().parents[2]
    conversation = (root / "backend/app/services/conversation_service.py").read_text(encoding="utf-8")
    planner = (root / "backend/app/tools/planner.py").read_text(encoding="utf-8")
    for name in ("find_files", "recent_files", "get_system_specs", "get_network_info", "get_process_info"):
        assert f'if name == "{name}"' not in conversation
        assert f"- {name}: args" not in planner


def test_find_report_and_missing_file_results_are_preserved(monkeypatch):
    async def scenario():
        results = iter([
            {"ok": True, "count": 1, "summary": "Found report.pdf", "matches": ["C:/docs/report.pdf"]},
            {"ok": True, "count": 0, "summary": "No matching files", "matches": []},
        ])
        monkeypatch.setattr("backend.app.tools.desktop_tool.find_files", lambda **_kwargs: next(results))
        service = ConversationService()
        found = await service._run_tool("find_files", {"query": "report.pdf", "extension": "", "location": ""})
        missing = await service._run_tool("search_files", {"query": "missing.pdf"})
        assert found.answer == "Found report.pdf"
        assert missing.answer == "No matching files"

    asyncio.run(scenario())


def test_open_report_and_find_report_are_distinct_current_actions():
    assert _regex_fallback("Open report.pdf")["name"] == "open_url"
    assert get_capability_registry().resolve("find_files").name == "search_files"


def test_read_only_permission_error_does_not_become_success(monkeypatch):
    async def scenario():
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.find_files",
            lambda **_kwargs: (_ for _ in ()).throw(PermissionError("denied")),
        )
        response = await ConversationService()._run_tool("find_files", {"query": "report.pdf"})
        assert response.title == "Capability Failed"
        assert "PermissionError: denied" in response.answer

    asyncio.run(scenario())


def test_system_information_uses_mocked_read_boundary(monkeypatch):
    async def scenario():
        monkeypatch.setattr(
            "backend.app.tools.system_tool.get_system_specs",
            lambda: {"ok": True, "tool": "get_system_specs", "summary": "mock specs", "data": {}, "error": None},
        )
        service = ConversationService()
        service._render_system_specs = lambda _result: ("mock specs", "mock specs")
        response = await service._run_tool("get_system_specs", {})
        assert response.title == "System Specs"

    asyncio.run(scenario())


def test_process_arguments_are_bounded_before_executor(monkeypatch):
    async def scenario():
        called = False
        monkeypatch.setattr(
            "backend.app.tools.system_tool.get_process_info",
            lambda _top_n=15: (_ for _ in ()).throw(AssertionError("must not execute")),
        )
        response = await ConversationService()._run_tool("get_process_info", {"top_n": 1000})
        assert response.title == "Invalid Tool Arguments"

    asyncio.run(scenario())

