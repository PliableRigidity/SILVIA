"""Phase 5 — authoritative routing invariants.

These tests convert the Phase 0 characterization matrix into enforced invariants:
one authoritative route per request, enforced capability eligibility, app/web
disambiguation, refusal-to-guess clarification, scoped legacy fallback, and the
guarantee that the social engine cannot steal explicit operational commands.

No desktop, network, or filesystem side effects are performed.
"""
from __future__ import annotations

import asyncio
from types import MethodType

import pytest

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.authoritative_router import (
    AuthoritativeRoute,
    build_authoritative_route,
    eligible_capabilities_for,
)
from backend.app.orchestration.task_interpreter import interpret_request
from backend.app.orchestration.task_models import (
    EntityCandidate,
    EntityType,
    IntentName,
    ResolvedEntity,
    ResolvedIntent,
    TaskPlan,
    TaskRequest,
    TaskStep,
)
from backend.app.orchestration.tracing import trace_store
from backend.app.services.conversation_service import ConversationService


def _route(query: str) -> AuthoritativeRoute:
    task = interpret_request(AssistantRequest(query=query))
    return build_authoritative_route(task)


# ── App vs web disambiguation (5I) ──────────────────────────────────────────

APP_LAUNCH = [
    "Open Fusion",
    "Launch Fusion",
    "Start Fusion",
    "Pull up Fusion",
    "Run python",
]

WEB_QUERIES = [
    "Search for Fusion",
    "Google Fusion",
    "Look up Fusion",
    "Find Fusion online",
]

# Informational — must NOT launch the application, regardless of final policy.
INFORMATIONAL = [
    "What's new in Fusion?",
    "Latest Fusion update",
]


@pytest.mark.parametrize("query", APP_LAUNCH)
def test_app_launch_is_desktop_control_and_owned(query):
    route = _route(query)
    assert route.intent == IntentName.DESKTOP_CONTROL.value
    assert route.selected_capability == "launch_application"
    assert route.selected_plan is not None
    assert route.owned is True
    assert route.force_web is False
    # Eligibility is enforced: a web tool is never eligible for desktop control.
    assert "search_web" not in route.eligible_capabilities
    assert "launch_application" in route.eligible_capabilities


@pytest.mark.parametrize("query", WEB_QUERIES)
def test_web_queries_never_launch_application(query):
    route = _route(query)
    assert route.intent == IntentName.WEB_RESEARCH.value
    assert route.selected_capability != "launch_application"
    assert route.selected_plan is None
    assert route.force_web is True
    assert route.legacy_family == "web_research"
    # launch_application must not be eligible for a web research intent.
    assert "launch_application" not in route.eligible_capabilities


@pytest.mark.parametrize("query", INFORMATIONAL)
def test_informational_queries_do_not_launch(query):
    route = _route(query)
    assert route.intent != IntentName.DESKTOP_CONTROL.value
    assert route.selected_capability != "launch_application"
    assert route.owned is False


# ── Multi-target (5I) ────────────────────────────────────────────────────────

@pytest.mark.parametrize("query", ["Open Fusion and terminal", "Open Fusion, then open terminal"])
def test_multi_target_desktop_plan(query):
    route = _route(query)
    assert route.intent == IntentName.DESKTOP_CONTROL.value
    assert route.selected_plan is not None
    assert route.selected_plan["action"] == "call_tools"
    assert len(route.selected_plan["calls"]) == 2
    assert all(call["name"] == "launch_application" for call in route.selected_plan["calls"])


# ── Eligibility enforcement (5C) ─────────────────────────────────────────────

def test_eligibility_sets_are_disjoint_where_expected():
    desktop = eligible_capabilities_for("desktop_control")
    web = eligible_capabilities_for("web_research")
    assert "launch_application" in desktop
    assert "search_web" not in desktop
    assert "launch_application" not in web
    # open_url is explicitly dual-eligible by design.
    assert "open_url" in desktop
    assert "open_url" in web


# ── Refusal to guess (5H) ────────────────────────────────────────────────────

def test_ambiguous_multi_candidate_requires_clarification():
    # A target that resolves to multiple concrete candidates must not be guessed.
    ambiguous = ResolvedEntity(
        type=EntityType.APPLICATION,
        name="robotics",
        input_text="the robotics thing",
        confidence=0.55,
        ambiguity=True,
        candidates=[
            EntityCandidate(canonical_id="project:ddm-mcts", type=EntityType.PROJECT, name="ddm-mcts"),
            EntityCandidate(canonical_id="project:autobot", type=EntityType.PROJECT, name="AutoBot"),
            EntityCandidate(canonical_id="project:microduck", type=EntityType.PROJECT, name="MicroDuck"),
        ],
    )
    task = TaskRequest(
        session_id="s",
        raw_text="Open the robotics thing",
        normalized_text="Open the robotics thing",
        plan=TaskPlan(
            goal="Open the robotics thing",
            intent=ResolvedIntent(name=IntentName.DESKTOP_CONTROL, confidence=0.9, source="test"),
            entities=[ambiguous],
            steps=[TaskStep(id="step_1", action="launch_application", arguments={"target": "the robotics thing"})],
            ambiguity=True,
        ),
    )
    route = build_authoritative_route(task)
    assert route.clarification_required is True
    assert route.owned is False
    assert route.selected_plan is None
    assert "ddm-mcts" in (route.clarification_prompt or "")


def test_unanchored_deictic_reference_requires_clarification():
    route = _route("Open it")
    assert route.clarification_required is True
    assert route.owned is False


def test_loosely_named_single_target_is_passed_through_not_clarified():
    # No rival candidates -> trust the desktop tool's own fuzzy matching.
    route = _route("Open Spotify")
    assert route.clarification_required is False
    assert route.owned is True
    assert route.selected_plan["name"] == "launch_application"


# ── Domain regression: show bom status (5 acceptance #5) ─────────────────────

def test_show_bom_status_routes_to_list_imports():
    from backend.app.tools.planner import _regex_fallback

    decision = _regex_fallback("show bom status")
    assert decision["action"] == "call_tool"
    assert decision["name"] == "list_imports"


def test_show_bom_status_is_legacy_fallback_not_desktop():
    route = _route("show bom status")
    assert route.owned is False
    assert route.legacy_fallback_required is True


# ── Social cannot steal explicit operational commands (5G / #6) ──────────────

def test_social_is_not_consulted_for_operational_intent(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = ConversationService()

        called = {"social": False}

        def _social(_query):
            called["social"] = True
            return ("stolen by social", None)

        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social", _social
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": f"Opened {target}"},
        )
        response = await service.handle(AssistantRequest(query="Open Fusion"))
        assert called["social"] is False
        assert "stolen by social" not in response.answer

    asyncio.run(scenario())


# ── One authoritative route + trace ownership (5A / 5J / #1 / #8) ─────────────

def test_authoritative_route_is_traced(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = ConversationService()

        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query: (None, None),
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": f"Opened {target}"},
        )
        request = AssistantRequest(query="Open Fusion")
        trace_id, token = trace_store.start(request, "test")
        await service.handle(request)
        trace_store.complete(provenance="test")
        trace_store.reset(token)
        trace = trace_store.get(trace_id)
        auth_events = [e for e in trace["events"] if e["stage"] == "authoritative.route"]
        assert len(auth_events) == 1
        data = auth_events[0]["data"]
        assert data["authoritative_intent"] == "desktop_control"
        assert data["selected_capability"] == "launch_application"
        assert "search_web" not in data["eligible_capabilities"]
        assert trace["winning_handler"] == "authoritative_route"

    asyncio.run(scenario())


def test_clarification_is_owned_and_traced(monkeypatch):
    async def scenario():
        trace_store.clear()
        service = ConversationService()

        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _query: (None, None),
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)

        def _forbidden(*_args, **_kwargs):
            raise AssertionError("must not launch on an ambiguous reference")

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _forbidden)
        request = AssistantRequest(query="Open it")
        trace_id, token = trace_store.start(request, "test")
        await service.handle(request)
        trace_store.complete(provenance="test")
        trace_store.reset(token)
        trace = trace_store.get(trace_id)
        assert trace["winning_handler"] == "authoritative_clarification"

    asyncio.run(scenario())
