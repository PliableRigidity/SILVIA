"""Tests for the deterministic routing layer — no live model needed."""
import pytest
from silvia.routing.router import Router, RouteCategory


@pytest.fixture
def router():
    return Router()


def test_greeting_routes_direct(router):
    assert router.route("Hello!").category == RouteCategory.DIRECT
    assert router.route("hi there").category == RouteCategory.DIRECT
    assert router.route("Hey").category == RouteCategory.DIRECT


def test_file_task_routes_worker(router):
    assert router.route("Read the file backend/config.py").category == RouteCategory.WORKER
    assert router.route("list files in this directory").category == RouteCategory.WORKER
    assert router.route("find all Python files").category == RouteCategory.WORKER
    assert router.route("grep for 'ToolDefinition' in the codebase").category == RouteCategory.WORKER


def test_coding_task_routes_worker(router):
    assert router.route("write a Python function that adds two numbers").category == RouteCategory.WORKER
    assert router.route("fix this bug in the code").category == RouteCategory.WORKER
    assert router.route("run pytest and report results").category == RouteCategory.WORKER


def test_complex_task_routes_orchestrator(router):
    r = router.route("Design a complete microservices architecture from scratch")
    assert r.category == RouteCategory.ORCHESTRATOR

    r2 = router.route("Analyze the entire codebase and refactor the service layer")
    assert r2.category == RouteCategory.ORCHESTRATOR


def test_long_request_routes_orchestrator(router):
    long_prompt = "x " * 300
    assert router.route(long_prompt).category == RouteCategory.ORCHESTRATOR


def test_confidence_scores_sane(router):
    r = router.route("hi")
    assert 0.0 <= r.confidence <= 1.0
    r2 = router.route("list files")
    assert 0.0 <= r2.confidence <= 1.0


def test_route_has_reasoning(router):
    r = router.route("read the config file")
    assert r.reasoning != ""


def test_worker_profile_override(router):
    import silvia.config as cfg
    old = cfg.EXECUTION_PROFILE
    cfg.EXECUTION_PROFILE = "worker_only"
    try:
        # Everything should route to worker
        assert router.route("design a complex system").category == RouteCategory.WORKER
        assert router.route("hello").category == RouteCategory.WORKER
    finally:
        cfg.EXECUTION_PROFILE = old


def test_orchestrator_profile_override(router):
    import silvia.config as cfg
    old = cfg.EXECUTION_PROFILE
    cfg.EXECUTION_PROFILE = "orchestrator_only"
    try:
        assert router.route("list files").category == RouteCategory.ORCHESTRATOR
        assert router.route("hello").category == RouteCategory.ORCHESTRATOR
    finally:
        cfg.EXECUTION_PROFILE = old
