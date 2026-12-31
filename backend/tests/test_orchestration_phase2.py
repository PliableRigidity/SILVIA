"""Phase 2 tests for typed task interpretation and execution context."""
from __future__ import annotations

import asyncio
from types import MethodType

from backend.app.models.assistant import AssistantRequest, ModeSelection
from backend.app.orchestration.assistant_router import AssistantPlatformRouter
from backend.app.orchestration.task_context import get_current_task
from backend.app.orchestration.task_interpreter import interpret_request
from backend.app.orchestration.task_models import EntityType, IntentName, StepStatus
from backend.app.services.conversation_service import ConversationService
from backend.tests.test_orchestration_phase0 import _EventSink, _response


def test_single_step_task_is_typed():
    task = interpret_request(AssistantRequest(query="Open Fusion"))
    assert task.plan.intent.name == IntentName.DESKTOP_CONTROL
    assert [(entity.type, entity.name) for entity in task.plan.entities] == [
        (EntityType.APPLICATION, "Fusion 360")
    ]
    assert len(task.plan.steps) == 1
    assert task.plan.steps[0].action == "launch_application"
    assert task.plan.steps[0].status == StepStatus.PENDING
    assert task.plan.steps[0].outcome is None


def test_multi_step_task_can_represent_ordered_dependencies():
    independent = interpret_request(
        AssistantRequest(query="Open Fusion and terminal")
    )
    sequential = interpret_request(
        AssistantRequest(query="Open Fusion, then open terminal")
    )

    assert [step.arguments["target"] for step in independent.plan.steps] == [
        "Fusion 360",
        "Windows Terminal",
    ]
    assert independent.plan.steps[1].dependencies == []
    assert [step.arguments["target"] for step in sequential.plan.steps] == [
        "Fusion 360",
        "Windows Terminal",
    ]
    assert sequential.plan.steps[1].dependencies == ["step_1"]


def test_ambiguous_entity_is_explicit():
    task = interpret_request(AssistantRequest(query="Open it"))
    entity = task.plan.entities[0]
    assert entity.type == EntityType.REFERENCE
    assert entity.reference == "last_entity"
    assert entity.ambiguity is True
    assert task.plan.ambiguity is True


def test_application_and_web_intents_are_distinct():
    app = interpret_request(AssistantRequest(query="Open Fusion"))
    web = interpret_request(AssistantRequest(query="Search for Fusion"))
    google = interpret_request(AssistantRequest(query="Google Fusion"))

    assert app.plan.intent.name == IntentName.DESKTOP_CONTROL
    assert web.plan.intent.name == IntentName.WEB_RESEARCH
    assert google.plan.intent.name == IntentName.WEB_RESEARCH
    assert app.plan.steps[0].action == "launch_application"
    assert web.plan.steps[0].action == "search_web"


def test_follow_up_reference_attaches_session_candidate():
    task = interpret_request(
        AssistantRequest(
            query="Open it",
            context={
                "pending": {
                    "last_entity": {
                        "canonical_id": "app:fusion_360",
                        "type": "application",
                        "name": "Fusion 360",
                        "confidence": 0.98,
                    }
                }
            },
        )
    )
    entity = task.plan.entities[0]
    assert entity.reference == "last_entity"
    assert entity.ambiguity is False
    assert entity.canonical_id == "app:fusion_360"
    assert task.pending_context["last_entity"]["name"] == "Fusion 360"


def test_authoritative_orchestrator_exposes_typed_task_to_handler():
    async def scenario():
        seen = {}

        class _Conversation:
            async def handle(self, _request):
                seen["task"] = get_current_task()
                return _response("Typed Context")

        router = AssistantPlatformRouter.__new__(AssistantPlatformRouter)
        router.mode_selection = ModeSelection(active_mode="conversation")
        router.conversation_service = _Conversation()
        response = await router.orchestrate(AssistantRequest(query="Open Fusion"))
        assert response.title == "Typed Context"
        assert seen["task"] is not None
        assert seen["task"].plan.intent.name == IntentName.DESKTOP_CONTROL
        assert get_current_task() is None

    asyncio.run(scenario())


def test_direct_plan_execution_gets_typed_task_compatibility_context(monkeypatch):
    async def scenario():
        service = ConversationService()
        observed = {}

        def tool_probe(target, modifier=""):
            observed["task"] = get_current_task()
            return {"ok": True, "summary": f"Executed {target}"}

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", tool_probe)
        result = await service._execute_plan(
            {"action": "call_tool", "name": "open_target", "args": {"target": "Fusion"}},
            AssistantRequest(query="Open Fusion"),
        )
        assert result is not None
        assert observed["task"] is not None
        assert observed["task"].plan.steps[0].action == "open_target"
        assert get_current_task() is None

    asyncio.run(scenario())

