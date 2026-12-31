"""Phase 4E local productivity and workflow read-model contracts."""
from __future__ import annotations

import asyncio
from pathlib import Path

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.execution_engine import _hermes_tools
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService
from backend.app.tools import personal_tool


def _result(tool, ok=True, summary="ok", data=None, error=None):
    return {"ok": ok, "tool": tool, "summary": summary, "data": data or {}, "error": error}


def test_productivity_definitions_are_registry_derived_only():
    names = {
        "set_reminder", "list_reminders", "add_task", "list_tasks",
        "get_calendar_today", "get_upcoming_events", "list_workflows",
        "show_pending_workflows", "show_workflow_history", "get_workflow",
    }
    registry = get_capability_registry()
    assert names <= set(registry.names())
    hermes = {tool["name"] for tool in _hermes_tools()}
    assert {"list_reminders", "list_tasks", "get_calendar_today", "get_upcoming_events"} <= hermes
    root = Path(__file__).resolve().parents[2]
    conversation = (root / "backend/app/services/conversation_service.py").read_text(encoding="utf-8")
    planner = (root / "backend/app/tools/planner.py").read_text(encoding="utf-8")
    execution = (root / "backend/app/orchestration/execution_engine.py").read_text(encoding="utf-8")
    for name in names:
        assert f'if name == "{name}"' not in conversation
        assert f"- {name}: args" not in planner
    for name in ("list_reminders", "list_tasks", "get_calendar_today", "get_upcoming_events"):
        assert f'{{"name": "{name}"' not in execution


def test_create_and_list_reminders_use_local_effect_boundary(monkeypatch):
    async def scenario():
        created = []
        monkeypatch.setattr(
            personal_tool,
            "set_reminder",
            lambda raw: created.append(raw) or _result(
                "set_reminder", summary="Reminder set", data={"message": "check pi", "when_label": "tomorrow"},
            ),
        )
        monkeypatch.setattr(
            personal_tool,
            "list_reminders",
            lambda: _result("list_reminders", summary="1 active reminder", data={"reminders": [], "count": 1}),
        )
        service = ConversationService()
        service._render_reminder_set = lambda result: result["summary"]
        service._render_reminder_list = lambda result: result["summary"]
        created_response = await service._run_tool("set_reminder", {"raw": "tomorrow to check pi"})
        listed_response = await service._run_tool("list_reminders", {})
        assert created_response.title == "Reminder Set"
        assert listed_response.answer == "1 active reminder"
        assert created == ["tomorrow to check pi"]

    asyncio.run(scenario())


def test_task_and_calendar_reads_have_bounded_schemas(monkeypatch):
    async def scenario():
        monkeypatch.setattr(personal_tool, "list_tasks", lambda selected: _result("list_tasks", summary=selected, data={"tasks": []}))
        monkeypatch.setattr(personal_tool, "get_upcoming_events", lambda days: _result("get_upcoming_events", summary=str(days), data={"events": []}))
        service = ConversationService()
        service._render_task_list = lambda result: result["summary"]
        service._render_calendar_events = lambda result, _label: result["summary"]
        assert (await service._run_tool("list_tasks", {"filter": "done"})).answer == "done"
        assert (await service._run_tool("get_upcoming_events", {"days": 14})).answer == "14"
        assert (await service._run_tool("list_tasks", {"filter": "maybe"})).title == "Invalid Tool Arguments"
        assert (await service._run_tool("get_upcoming_events", {"days": 0})).title == "Invalid Tool Arguments"

    asyncio.run(scenario())


class FakeWorkflowEngine:
    def get_all(self, limit):
        return [{"code": "WF-001", "status": "pending_review", "title": f"all {limit}"}]

    def get_pending(self):
        return [{"code": "WF-001", "status": "pending_review", "title": "pending"}]

    def get_history(self, limit):
        return [{"code": "WF-002", "status": "approved", "title": f"history {limit}"}]

    def get(self, code):
        return {"code": code, "status": "pending_review", "title": "approval"} if code == "WF-001" else None


def test_workflow_queries_and_approval_status_lookup(monkeypatch):
    async def scenario():
        monkeypatch.setattr("backend.app.orchestration.capabilities.productivity._workflow_engine", lambda: FakeWorkflowEngine())
        service = ConversationService()
        service._render_workflow_list = lambda rows, title="": f"{title}:{rows[0]['status']}"
        service._render_workflow_detail = lambda row: f"{row['code']}:{row['status']}"
        assert (await service._run_tool("list_workflows", {})).title == "Workflows"
        assert "pending_review" in (await service._run_tool("show_pending_workflows", {})).answer
        detail = await service._run_tool("get_workflow", {"code": "WF-001"})
        assert detail.answer == "WF-001:pending_review"
        missing = await service._run_tool("get_workflow", {"code": "WF-999"})
        assert missing.title == "Workflow"
        assert "not found" in missing.answer
        assert service._last_tool_ok is False

    asyncio.run(scenario())


def test_productivity_failure_missing_ok_and_executor_exception_are_not_success(monkeypatch):
    async def scenario():
        service = ConversationService()
        service._render_reminder_set = lambda result: result.get("error") or result["summary"]
        monkeypatch.setattr(personal_tool, "set_reminder", lambda _raw: {"summary": "ambiguous"})
        missing_ok = await service._run_tool("set_reminder", {"raw": "tomorrow maybe"})
        assert missing_ok.title == "Reminder Error"
        assert service._last_tool_ok is False
        monkeypatch.setattr(personal_tool, "set_reminder", lambda _raw: (_ for _ in ()).throw(RuntimeError("db locked")))
        failed = await service._run_tool("set_reminder", {"raw": "tomorrow to retry"})
        assert failed.title == "Capability Failed"
        assert "db locked" in failed.answer

    asyncio.run(scenario())


def test_productivity_trace_has_canonical_identity(monkeypatch):
    async def scenario():
        monkeypatch.setattr(personal_tool, "list_reminders", lambda: _result("list_reminders", summary="none", data={"reminders": []}))
        service = ConversationService()
        service._render_reminder_list = lambda result: result["summary"]
        trace_store.clear()
        trace_id, token = trace_store.start(AssistantRequest(query="show reminders"), "test")
        await service._run_tool("list_reminders", {})
        trace_store.complete(provenance="test")
        trace_store.reset(token)
        selected = trace_store.get(trace_id)["selected_tools"][0]
        assert selected["canonical_name"] == "list_reminders"
        assert selected["registry_source"] == "capability_registry"
        assert selected["fallback_to_legacy"] is False

    asyncio.run(scenario())
