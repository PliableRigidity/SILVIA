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


# ── Router-model path (LFM2.5-350M) ─────────────────────────────────────────

class _FakeRouterModel:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    async def chat(self, messages, **kw):
        from silvia.inference.base import CompletionResult
        self.calls += 1
        return CompletionResult(content=self.reply, tool_calls=[], finish_reason="stop")


@pytest.fixture
def router_model(monkeypatch):
    """Make the router tier 'online' with a scripted one-word reply."""
    import silvia.inference.model_manager as mmod
    from silvia.inference.model_registry import ModelRole
    fake = _FakeRouterModel("WORKER")

    class MM:
        def is_available(self, role):
            return role == ModelRole.ROUTER

        def client(self, role):
            return fake

    monkeypatch.setattr(mmod, "get_model_manager", lambda: MM())
    return fake


def _llm(router, text):
    import asyncio
    return asyncio.run(router.route_with_llm(text))


def test_router_model_answer_is_used(router, router_model):
    router_model.reply = "ORCHESTRATOR."
    d = _llm(router, "list files")
    assert d.category == RouteCategory.ORCHESTRATOR and d.reasoning == "llm_router"


def test_router_model_obeys_the_execution_profile(router, router_model, monkeypatch):
    import silvia.config as cfg
    monkeypatch.setattr(cfg, "EXECUTION_PROFILE", "worker_only")
    router_model.reply = "ORCHESTRATOR"
    assert _llm(router, "design a whole new system").category == RouteCategory.WORKER
    assert router_model.calls == 0  # the profile decides; the model isn't asked


def test_router_model_direct_needs_the_rules_to_agree(router, router_model):
    router_model.reply = "DIRECT"
    # A real task must not get a canned local reply
    assert _llm(router, "read main.py and summarise it").category == RouteCategory.WORKER
    # A greeting may still be answered locally
    assert _llm(router, "hello").category == RouteCategory.DIRECT


def test_router_model_uncertain_or_unknown_falls_back_to_rules(router, router_model):
    long_task = "x " * 300  # > 500 chars: the rules say orchestrator
    for reply in ("UNCERTAIN", "banana", ""):
        router_model.reply = reply
        expected = RouteCategory.ORCHESTRATOR if reply != "" else RouteCategory.WORKER
        assert _llm(router, long_task).category == expected, reply


def test_only_real_profiles_exist():
    import silvia.config as cfg
    assert cfg.EXECUTION_PROFILES == ("full_routing", "worker_only", "orchestrator_only")


def test_cli_rejects_an_unknown_profile(monkeypatch, capsys):
    import sys
    import silvia.config as cfg
    from silvia.cli import main as climain
    monkeypatch.setattr(cfg, "EXECUTION_PROFILE", "worker_first")
    monkeypatch.setattr(sys, "argv", ["silvia", "status"])
    with pytest.raises(SystemExit) as e:
        climain.main()
    assert e.value.code == 2
    assert "not an execution profile" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        climain.build_parser().parse_args(["--profile", "worker_first", "status"])


def test_meta_harness_proposes_only_real_profiles(monkeypatch):
    import silvia.config as cfg
    from silvia.meta_harness.experiment import MetaHarness, Experiment, _valid_change
    monkeypatch.setattr(cfg, "META_HARNESS_DIR", cfg.META_HARNESS_DIR / "__unused_test__")
    mh = MetaHarness.__new__(MetaHarness)
    mh._experiments = []
    seen = []
    for _ in range(3):
        c = mh._heuristic_proposal({})
        assert _valid_change(c.change)
        seen.append(c.change["EXECUTION_PROFILE"])
        e = Experiment(name="x")
        e.candidate = c
        mh._experiments.append(e)
    assert cfg.EXECUTION_PROFILE not in seen
    assert set(seen) == set(cfg.EXECUTION_PROFILES) - {cfg.EXECUTION_PROFILE}
    assert not _valid_change({"EXECUTION_PROFILE": "worker_first"})
    assert not _valid_change({"MAX_ITERATIONS": 3})
