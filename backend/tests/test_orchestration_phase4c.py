"""Phase 4C node/SSH contracts. All network and process effects are mocked."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import MethodType, SimpleNamespace

from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.task_models import EntityCandidate, EntityType, ResolvedEntity
from backend.app.services.conversation_service import ConversationService
from backend.app.tools import node_tool


def _node(name="Pi One", node_id="pi-1"):
    return ResolvedEntity(type=EntityType.NODE, name=name, canonical_id=f"node:{node_id}", confidence=0.99, source="test")


def _ambiguous(name="Pi"):
    return ResolvedEntity(
        type=EntityType.NODE, name=name, ambiguity=True, confidence=0.55, source="test",
        candidates=[
            EntityCandidate(type=EntityType.NODE, name="Pi One", canonical_id="node:pi-1", confidence=0.55),
            EntityCandidate(type=EntityType.NODE, name="Pi Two", canonical_id="node:pi-2", confidence=0.55),
        ],
    )


def test_infrastructure_definitions_are_registry_only():
    registry = get_capability_registry()
    expected = {"list_nodes", "get_node_info", "resolve_node", "probe_node", "get_node_telemetry", "open_ssh_terminal"}
    assert expected <= set(registry.names())
    root = Path(__file__).resolve().parents[2]
    conversation = (root / "backend/app/services/conversation_service.py").read_text(encoding="utf-8")
    planner = (root / "backend/app/tools/planner.py").read_text(encoding="utf-8")
    for legacy in ("list_nodes", "get_node_info", "get_node_ip", "ping_node", "get_node_telemetry", "ssh_node"):
        assert f'if name == "{legacy}"' not in conversation
        assert f"- {legacy}: args" not in planner


def test_probe_canonical_node_uses_mocked_network_boundary(monkeypatch):
    async def scenario():
        monkeypatch.setattr("backend.app.orchestration.capabilities.infrastructure._canonical_node", lambda _name: _node())
        monkeypatch.setattr(
            node_tool,
            "probe_node_by_name",
            lambda name: {"ok": True, "tool": "ping_node", "node": name, "summary": "reachable", "data": {}, "error": None},
        )
        service = ConversationService()
        service._render_node_probe = lambda result: result["summary"]
        response = await service._run_tool("ping_node", {"node": "Pi One"})
        assert response.title == "Node Probe"
        assert response.answer == "reachable"

    asyncio.run(scenario())


def test_ambiguous_pi_and_server_do_not_reach_executor(monkeypatch):
    async def scenario():
        monkeypatch.setattr("backend.app.orchestration.capabilities.infrastructure._canonical_node", lambda name: _ambiguous(name))
        monkeypatch.setattr(
            node_tool,
            "probe_node_by_name",
            lambda _name: (_ for _ in ()).throw(AssertionError("network boundary reached")),
        )
        service = ConversationService()
        pi = await service._run_tool("ping_node", {"node": "Pi"})
        server = await service._run_tool("get_node_info", {"node": "server"})
        assert pi.title == server.title == "Ambiguous Node"

    asyncio.run(scenario())


def test_ssh_terminal_contract_does_not_claim_authentication(monkeypatch):
    async def scenario():
        monkeypatch.setattr("backend.app.orchestration.capabilities.infrastructure._canonical_node", lambda _name: _node())
        node = SimpleNamespace(name="Pi One", hostname="pi.local", ssh_username="pi")
        monkeypatch.setattr(node_tool, "_find_node", lambda _name: node)
        monkeypatch.setattr(node_tool, "_ip_source", lambda _node: ("192.0.2.4", "registry"))
        service = ConversationService()

        async def fake_ssh(_self, node_name, username, source="direct"):
            return {"ok": True, "tool": "ssh_node", "node": node_name, "summary": "terminal spawned", "data": {"username": username}, "error": None}

        service._execute_ssh_node = MethodType(fake_ssh, service)
        service._format_ssh_result = lambda result: result["summary"]
        response = await service._run_tool("ssh_node", {"node": "Pi One", "username": "pi"})
        spec = get_capability_registry().resolve("ssh_node")
        assert response.answer == "terminal spawned"
        assert "authentication_not_confirmed" in spec.verifier_policy
        assert "not_ssh_authenticated" in spec.success_contract

    asyncio.run(scenario())


def test_failed_ssh_connection_remains_failed(monkeypatch):
    async def scenario():
        monkeypatch.setattr("backend.app.orchestration.capabilities.infrastructure._canonical_node", lambda _name: _node())
        node = SimpleNamespace(name="Pi One", hostname="pi.local", ssh_username="pi")
        monkeypatch.setattr(node_tool, "_find_node", lambda _name: node)
        monkeypatch.setattr(node_tool, "_ip_source", lambda _node: ("192.0.2.4", "registry"))
        service = ConversationService()

        async def failed(_self, *_args, **_kwargs):
            return {"ok": False, "tool": "ssh_node", "node": "Pi One", "summary": "connection refused", "data": {}, "error": "refused"}

        service._execute_ssh_node = MethodType(failed, service)
        service._format_ssh_result = lambda result: result["summary"]
        response = await service._run_tool("ssh_node", {"node": "Pi One", "username": "pi"})
        assert response.title == "SSH Failed"
        assert service._last_tool_ok is False

    asyncio.run(scenario())


def test_remote_command_is_explicitly_not_registered_as_ssh_terminal():
    registry = get_capability_registry()
    assert registry.resolve("execute_remote_command") is None
    assert registry.resolve("run_command") is None

