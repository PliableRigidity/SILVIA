"""Phase 4D dynamic service bridge contracts. All transports are mocked."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService
from backend.app.services import capability_executor, service_registry


class FakeExecutor:
    result = None
    calls = []

    async def list_node_services(self, node):
        self.calls.append(("list", node))
        return self.result

    async def execute(self, capability, args=None, node_name=None, _intent=""):
        self.calls.append(("execute", capability, args, node_name, _intent))
        return self.result


def _patch_executor(monkeypatch, result):
    FakeExecutor.result = result
    FakeExecutor.calls = []
    monkeypatch.setattr(capability_executor, "CapabilityExecutor", FakeExecutor)


def _patch_matches(monkeypatch, matches=()):
    monkeypatch.setattr(service_registry.ServiceRegistry, "find_capability", lambda *_args, **_kwargs: list(matches))


def test_remote_service_definitions_are_registry_only():
    registry = get_capability_registry()
    assert registry.resolve("list_services").name == "list_services"
    spec = registry.resolve("execute_capability")
    assert spec.name == "execute_registered_service_capability"
    assert "missing_ok_is_failure" in spec.success_contract
    root = Path(__file__).resolve().parents[2]
    conversation = (root / "backend/app/services/conversation_service.py").read_text(encoding="utf-8")
    planner = (root / "backend/app/tools/planner.py").read_text(encoding="utf-8")
    for legacy in ("list_services", "execute_capability"):
        assert f'if name == "{legacy}"' not in conversation
        assert f"- {legacy}: args" not in planner


def test_list_services_query_uses_mocked_registry_bridge(monkeypatch):
    async def scenario():
        _patch_executor(monkeypatch, {"ok": True, "summary": "one service", "data": {"services": []}, "error": None})
        service = ConversationService()
        service._render_services = lambda result: result["summary"]
        response = await service._run_tool("list_services", {"node": "pi5"})
        assert response.title == "Services — pi5"
        assert response.answer == "one service"
        assert FakeExecutor.calls == [("list", "pi5")]

    asyncio.run(scenario())


def test_dynamic_restart_success_is_transport_result_not_independent_verification(monkeypatch):
    async def scenario():
        _patch_matches(monkeypatch)
        _patch_executor(monkeypatch, {
            "ok": True, "summary": "restart returned zero", "node": "server",
            "data": {"transport": "ssh", "returncode": 0}, "error": None,
        })
        service = ConversationService()
        service._render_capability_result = lambda result: result["summary"]
        response = await service._run_tool("execute_capability", {
            "capability": "system.restart", "node": "server", "args": {"service": "nginx"},
        })
        assert response.title == "Capability"
        assert service._last_tool_ok is True
        assert FakeExecutor.calls[0][1:4] == ("system.restart", {"service": "nginx"}, "server")
        spec = get_capability_registry().resolve("execute_capability")
        assert "not_independently_verified" in spec.verifier_policy

    asyncio.run(scenario())


def test_missing_capability_and_transport_error_remain_failures(monkeypatch):
    async def scenario():
        _patch_matches(monkeypatch)
        _patch_executor(monkeypatch, {
            "ok": False, "summary": "No service found", "node": "server",
            "data": {"matches": []}, "error": "missing capability",
        })
        service = ConversationService()
        service._render_capability_result = lambda result: result["summary"]
        response = await service._run_tool("execute_capability", {
            "capability": "system.restart", "node": "server", "args": {},
        })
        assert response.title == "Capability Failed"
        assert service._last_tool_ok is False

        _patch_executor(monkeypatch, {
            "ok": False, "summary": "SSH execution failed", "node": "server",
            "data": {"transport": "ssh"}, "error": "connection refused",
        })
        response = await service._run_tool("execute_capability", {
            "capability": "system.restart", "node": "server", "args": {},
        })
        assert response.title == "Capability Failed"
        assert service._last_tool_ok is False

    asyncio.run(scenario())


def test_missing_ok_is_unconfirmed_failure(monkeypatch):
    async def scenario():
        _patch_matches(monkeypatch)
        _patch_executor(monkeypatch, {"summary": "remote returned JSON", "data": {"transport": "http"}})
        service = ConversationService()
        service._render_capability_result = lambda result: result["error"]
        response = await service._run_tool("execute_capability", {
            "capability": "camera.capture", "node": "pi5", "args": {},
        })
        assert response.title == "Capability Failed"
        assert "explicit boolean 'ok'" in response.answer
        assert service._last_tool_ok is False

    asyncio.run(scenario())


def test_high_risk_dynamic_capability_preserves_confirmation(monkeypatch):
    async def scenario():
        match = SimpleNamespace(capability_confirmation=True, capability_risk="high", node_name="server")
        _patch_matches(monkeypatch, [match])
        _patch_executor(monkeypatch, None)
        response = await ConversationService()._run_tool("execute_capability", {
            "capability": "system.restart", "node": "server", "args": {"service": "nginx"},
        })
        assert response.title == "Confirm Action"

    asyncio.run(scenario())


def test_schema_and_trace_use_canonical_bridge_identity(monkeypatch):
    async def scenario():
        service = ConversationService()
        invalid = await service._run_tool("execute_capability", {"capability": "", "node": "", "args": {}})
        assert invalid.title == "Invalid Tool Arguments"

        _patch_matches(monkeypatch)
        _patch_executor(monkeypatch, {
            "ok": True, "summary": "status active", "node": "server",
            "data": {"transport": "ssh"}, "error": None,
        })
        service._render_capability_result = lambda result: result["summary"]
        trace_store.clear()
        trace_id, token = trace_store.start(AssistantRequest(query="status nginx"), "test")
        await service._run_tool("execute_capability", {
            "capability": "system.status", "node": "server", "args": {"service": "nginx"},
        })
        trace_store.complete(provenance="test")
        trace_store.reset(token)
        selected = trace_store.get(trace_id)["selected_tools"][0]
        assert selected["canonical_name"] == "execute_registered_service_capability"
        assert selected["alias_used"] == "execute_capability"
        assert selected["fallback_to_legacy"] is False

    asyncio.run(scenario())
