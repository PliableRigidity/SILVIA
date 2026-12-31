"""Phase 4 tests for the single-source capability registry."""
from __future__ import annotations

import asyncio
from types import MethodType

import pytest
from pydantic import BaseModel, Field, ValidationError

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.capability_registry import (
    Capability,
    CapabilityRegistry,
    get_capability_registry,
)
from backend.app.orchestration.execution_engine import _hermes_tools
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService
from backend.tests.test_orchestration_phase0 import _response


class EchoArgs(BaseModel):
    text: str = Field(min_length=1)


async def _echo(runtime, arguments):
    runtime.seen = arguments.text
    return _response("Echo")


def test_one_registration_drives_planner_hermes_executor_verifier_and_trace():
    async def scenario():
        registry = get_capability_registry()
        if registry.resolve("phase4_echo") is None:
            registry.register(
                Capability(
                    name="phase4_echo",
                    description="Echo a deterministic test value.",
                    input_model=EchoArgs,
                    executor=_echo,
                    verifier_policy="echo_matches_input",
                    renderer="assistant_response",
                    aliases=("legacy_echo",),
                    eligible_intents=("conversation",),
                    hermes_eligible=True,
                )
            )

        planner = {tool["name"]: tool for tool in registry.planner_tools("conversation")}
        hermes = {tool["name"]: tool for tool in _hermes_tools()}
        assert planner["phase4_echo"] == hermes["phase4_echo"]
        assert planner["phase4_echo"]["parameters"]["required"] == ["text"]
        assert registry.resolve("legacy_echo").name == "phase4_echo"
        assert registry.verification_policy("legacy_echo") == "echo_matches_input"

        service = ConversationService()
        trace_store.clear()
        trace_id, token = trace_store.start(AssistantRequest(query="echo"), "test")
        response = await service._run_tool("legacy_echo", {"text": "hello"})
        trace_store.complete(provenance="test", response=response)
        trace_store.reset(token)
        assert response.title == "Echo"
        assert service.seen == "hello"
        trace = trace_store.get(trace_id)
        assert trace["selected_tools"][0]["canonical_name"] == "phase4_echo"
        assert trace["selected_tools"][0]["verification_policy"] == "echo_matches_input"
        assert trace["execution_outcomes"][0]["status"] == "response"

    asyncio.run(scenario())


def test_registry_rejects_duplicate_definition():
    registry = CapabilityRegistry()
    capability = Capability(
        name="echo",
        description="echo",
        input_model=EchoArgs,
        executor=_echo,
        verifier_policy="none",
        renderer="text",
    )
    registry.register(capability)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(capability)


def test_registered_arguments_are_schema_validated():
    registry = get_capability_registry()
    with pytest.raises(ValidationError):
        registry.validate("launch_application", {"target": ""})
    with pytest.raises(ValidationError):
        registry.validate(
            "launch_application", {"target": "Fusion 360", "modifier": "invalid"}
        )


def test_legacy_alias_executes_registered_launch_adapter(monkeypatch):
    async def scenario():
        service = ConversationService()
        observed = {}

        def implementation(target, modifier=""):
            observed.update(target=target, modifier=modifier)
            return {"ok": True, "summary": "launched"}

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", implementation)
        response = await service._run_tool(
            "open_target", {"target": "Fusion 360", "modifier": ""}
        )
        assert response.title == "Opened"
        assert observed == {
            "target": "Fusion 360",
            "modifier": "",
        }

    asyncio.run(scenario())

