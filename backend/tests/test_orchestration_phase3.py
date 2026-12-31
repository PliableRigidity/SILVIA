"""Phase 3 tests for centralized canonical entity resolution."""
from __future__ import annotations

from types import SimpleNamespace

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.entity_resolver import EntityResolver
from backend.app.orchestration.task_interpreter import interpret_request
from backend.app.orchestration.task_models import EntityType


def _resolver(*, projects=None, nodes=None):
    return EntityResolver(
        app_loader=lambda: [],
        project_loader=lambda: projects or {},
        node_loader=lambda: nodes or [],
        service_loader=lambda: [],
    )


def test_fusion_aliases_resolve_to_one_canonical_application():
    resolver = _resolver()
    fusion = resolver.resolve("Fusion", EntityType.APPLICATION)
    fusion_360 = resolver.resolve("Fusion 360", EntityType.APPLICATION)
    assert fusion.canonical_id == fusion_360.canonical_id == "app:autodesk_fusion_360"
    assert fusion.name == fusion_360.name == "Fusion 360"
    assert fusion.ambiguity is False


def test_generic_server_and_pi_are_ambiguous_when_multiple_nodes_match():
    nodes = [
        SimpleNamespace(id="pi-1", name="Pi One", type="raspberry-pi", aliases=[]),
        SimpleNamespace(id="pi-2", name="Pi Two", type="raspberry-pi", aliases=[]),
        SimpleNamespace(id="srv-1", name="Server One", type="server", aliases=[]),
        SimpleNamespace(id="srv-2", name="Server Two", type="vps", aliases=[]),
    ]
    resolver = _resolver(nodes=nodes)
    pi = resolver.resolve("Pi", EntityType.NODE)
    server = resolver.resolve("server", EntityType.NODE)
    assert pi.ambiguity is True
    assert {candidate.canonical_id for candidate in pi.candidates} == {"node:pi-1", "node:pi-2"}
    assert server.ambiguity is True
    assert len(server.candidates) == 2


def test_mini_pc_resolves_only_when_registry_has_one_matching_candidate():
    resolver = _resolver(
        nodes=[SimpleNamespace(id="mini", name="Workshop Mini", type="workstation", aliases=[])]
    )
    entity = resolver.resolve("mini PC", EntityType.NODE)
    assert entity.canonical_id == "node:mini"
    assert entity.name == "Workshop Mini"
    assert entity.ambiguity is False


def test_ddm_mcts_common_alias_is_a_canonical_project():
    entity = _resolver().resolve("ddm-mcts", EntityType.PROJECT)
    assert entity.canonical_id == "project:ddm-mcts"
    assert entity.type == EntityType.PROJECT


def test_ambiguous_project_alias_returns_candidates_instead_of_guessing():
    resolver = _resolver(
        projects={
            "apollo-one": {"display_name": "Apollo One", "aliases": ["apollo"]},
            "apollo-two": {"display_name": "Apollo Two", "aliases": ["apollo"]},
        }
    )
    entity = resolver.resolve("apollo", EntityType.PROJECT)
    assert entity.ambiguity is True
    assert entity.canonical_id is None
    assert {candidate.canonical_id for candidate in entity.candidates} == {
        "project:apollo-one",
        "project:apollo-two",
    }


def test_follow_up_that_project_uses_session_entity():
    entity = _resolver().resolve(
        "that project",
        EntityType.PROJECT,
        session_context={
            "last_entity": {
                "canonical_id": "project:ddm-mcts",
                "type": "project",
                "name": "ddm-mcts",
                "confidence": 0.98,
            }
        },
    )
    assert entity.canonical_id == "project:ddm-mcts"
    assert entity.reference == "last_entity"
    assert entity.ambiguity is False


def test_typed_task_and_steps_carry_canonical_application():
    task = interpret_request(AssistantRequest(query="Open Fusion"))
    entity = task.plan.entities[0]
    step = task.plan.steps[0]
    assert entity.canonical_id == "app:autodesk_fusion_360"
    assert step.entity_ids == ["app:autodesk_fusion_360"]
    assert step.arguments["target"] == "Fusion 360"

