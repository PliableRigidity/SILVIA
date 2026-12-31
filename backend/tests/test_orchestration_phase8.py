"""Phase 8 — dependency-aware multi-step execution.

The executor is tested with constructed, registry-valid TaskPlans and a mocked
runtime, so no real app launches, SSH, or service mutations occur. The core
guarantees: explicit step lifecycle, enforced dependencies, blocked children on
failure, conditional steps, partial-failure representation, cycle/invalid-plan
rejection, and truthful aggregate rendering.
"""
from __future__ import annotations

import asyncio
from types import MethodType, SimpleNamespace

import pytest

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.task_executor import (
    PlanValidationError,
    TaskExecutor,
    execute_task_plan,
    validate_plan,
)
from backend.app.orchestration.task_models import (
    IntentName,
    ResolvedIntent,
    StepCondition,
    StepStatus,
    TaskPlan,
    TaskStatus,
    TaskStep,
)
from backend.app.orchestration import verification as V
from backend.app.services.conversation_service import ConversationService


def _intent() -> ResolvedIntent:
    return ResolvedIntent(name=IntentName.DESKTOP_CONTROL, confidence=0.9, source="test")


def _plan(steps) -> TaskPlan:
    return TaskPlan(goal="t", intent=_intent(), steps=steps)


class _Resp:
    def __init__(self, answer="ok", title="Done", payload=None):
        self.answer = answer
        self.title = title
        self.payload = payload or {}
        self.sources = []


class _Runtime:
    """Mocked runtime whose _run_tool returns scripted outcomes per capability."""

    def __init__(self, script):
        self._script = script  # dict action -> callable(args)->_Resp|None

    async def _run_tool(self, action, args):
        fn = self._script.get(action)
        if fn is None:
            return _Resp(payload={"execution_failed": True, "error": f"no script for {action}"})
        return fn(args)


@pytest.fixture(autouse=True)
def _clean_checker():
    V.reset_process_checker()
    yield
    V.reset_process_checker()


# ── 8C: independent steps ────────────────────────────────────────────────────

def test_independent_steps_both_execute():
    async def scenario():
        plan = _plan([
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Windows Terminal", "modifier": ""}),
        ])
        runtime = _Runtime({"launch_application": lambda a: _Resp(f"opened {a['target']}")})
        result = await execute_task_plan(runtime, plan)
        assert result.task_status == TaskStatus.SUCCEEDED
        assert set(result.successful_steps) == {"s1", "s2"}

    asyncio.run(scenario())


def test_independent_partial_failure_not_flattened():
    async def scenario():
        plan = _plan([
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Terminal", "modifier": ""}),
        ])

        def _run(a):
            if "terminal" in a["target"].lower():
                return _Resp(payload={"execution_failed": True, "error": "no terminal"})
            return _Resp(f"opened {a['target']}")

        runtime = _Runtime({"launch_application": _run})
        result = await execute_task_plan(runtime, plan)
        assert result.task_status == TaskStatus.PARTIAL_FAILURE
        assert result.successful_steps == ["s1"]
        assert result.failed_steps == ["s2"]
        assert "failed" in result.answer.lower()

    asyncio.run(scenario())


# ── 8B / 8C: ordered sequence, failed dependency blocks child ────────────────

def test_ordered_sequence_failed_dependency_blocks_child():
    async def scenario():
        plan = _plan([
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Terminal", "modifier": ""}, dependencies=["s1"]),
        ])

        runtime = _Runtime({"launch_application": lambda a: _Resp(payload={"execution_failed": True, "error": "boom"})})
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["s1"] == "failed"
        assert statuses["s2"] == "blocked"
        assert result.task_status in (TaskStatus.FAILED, TaskStatus.BLOCKED)

    asyncio.run(scenario())


def test_ordered_sequence_succeeds_in_order():
    async def scenario():
        order = []

        def _run(a):
            order.append(a["target"])
            return _Resp(f"opened {a['target']}")

        plan = _plan([
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Terminal", "modifier": ""}, dependencies=["s1"]),
        ])
        runtime = _Runtime({"launch_application": _run})
        result = await execute_task_plan(runtime, plan)
        assert result.task_status == TaskStatus.SUCCEEDED
        assert order == ["Fusion 360", "Terminal"]

    asyncio.run(scenario())


# ── 8B: SSH/service sequence, SSH failure blocks restart ─────────────────────

def test_ssh_failure_blocks_restart():
    async def scenario():
        plan = _plan([
            TaskStep(id="ssh", action="open_ssh_terminal", arguments={"node": "pi"}),
            TaskStep(id="restart", action="execute_registered_service_capability",
                     arguments={"capability": "ha.restart", "node": "pi", "args": {}},
                     dependencies=["ssh"]),
        ])
        runtime = _Runtime({
            "open_ssh_terminal": lambda a: _Resp(payload={"execution_failed": True, "error": "ssh refused"}),
            "execute_registered_service_capability": lambda a: _Resp("restarted"),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["ssh"] == "failed"
        assert statuses["restart"] == "blocked"

    asyncio.run(scenario())


# ── 8D: conditional service task ─────────────────────────────────────────────

def _conditional_plan():
    return _plan([
        TaskStep(id="check", action="list_services", arguments={"node": "pi"}),
        TaskStep(
            id="restart", action="execute_registered_service_capability",
            arguments={"capability": "ha.restart", "node": "pi", "args": {}},
            dependencies=["check"],
            condition=StepCondition(when_step="check", field="running", equals=False),
        ),
        TaskStep(
            id="verify", action="list_services", arguments={"node": "pi"},
            dependencies=["restart"],
        ),
    ])


def test_conditional_already_running_skips_restart():
    async def scenario():
        plan = _conditional_plan()
        runtime = _Runtime({
            "list_services": lambda a: _Resp("state", payload={"state": {"running": True}}),
            "execute_registered_service_capability": lambda a: _Resp("restarted"),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["restart"] == "skipped"
        # verify depends on a skipped step -> also skipped (no restart to verify)
        assert statuses["verify"] == "skipped"

    asyncio.run(scenario())


def test_conditional_stopped_triggers_restart():
    async def scenario():
        plan = _conditional_plan()
        runtime = _Runtime({
            "list_services": lambda a: _Resp("state", payload={"state": {"running": False}}),
            "execute_registered_service_capability": lambda a: _Resp("restarted"),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["restart"] == "succeeded"
        assert statuses["verify"] == "succeeded"

    asyncio.run(scenario())


def test_conditional_state_lookup_failure_blocks_restart():
    async def scenario():
        plan = _conditional_plan()
        runtime = _Runtime({
            "list_services": lambda a: _Resp(payload={"execution_failed": True, "error": "no state"}),
            "execute_registered_service_capability": lambda a: _Resp("restarted"),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["check"] == "failed"
        assert statuses["restart"] == "blocked"
        assert statuses["verify"] == "blocked"

    asyncio.run(scenario())


def test_conditional_restart_fails():
    async def scenario():
        plan = _conditional_plan()
        runtime = _Runtime({
            "list_services": lambda a: _Resp("state", payload={"state": {"running": False}}),
            "execute_registered_service_capability": lambda a: _Resp(payload={"execution_failed": True, "error": "restart failed"}),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["restart"] == "failed"
        assert statuses["verify"] == "blocked"

    asyncio.run(scenario())


def test_conditional_restart_succeeds_but_verification_unknown():
    async def scenario():
        plan = _conditional_plan()
        runtime = _Runtime({
            "list_services": lambda a: _Resp("state", payload={"state": {"running": False}}),
            "execute_registered_service_capability": lambda a: _Resp(
                "restarted", payload={"verification_status": "unknown"}),
        })
        result = await execute_task_plan(runtime, plan)
        statuses = {s["id"]: s["status"] for s in result.steps}
        assert statuses["restart"] == "succeeded"
        assert result.verification_summary.get("restart") == "unknown"

    asyncio.run(scenario())


# ── 8F / 8G: invalid plan rejection ──────────────────────────────────────────

def test_unknown_capability_rejected():
    plan = _plan([TaskStep(id="s1", action="totally_made_up", arguments={})])
    with pytest.raises(PlanValidationError) as exc:
        validate_plan(plan)
    assert exc.value.code == "unknown_capability"


def test_malformed_arguments_rejected():
    plan = _plan([TaskStep(id="s1", action="launch_application", arguments={"bogus": 1})])
    with pytest.raises(PlanValidationError) as exc:
        validate_plan(plan)
    assert exc.value.code == "invalid_arguments"


def test_missing_dependency_rejected():
    plan = _plan([
        TaskStep(id="s1", action="launch_application", arguments={"target": "A", "modifier": ""}, dependencies=["ghost"]),
    ])
    with pytest.raises(PlanValidationError) as exc:
        validate_plan(plan)
    assert exc.value.code == "missing_dependency"


def test_dependency_cycle_rejected():
    plan = _plan([
        TaskStep(id="a", action="launch_application", arguments={"target": "A", "modifier": ""}, dependencies=["b"]),
        TaskStep(id="b", action="launch_application", arguments={"target": "B", "modifier": ""}, dependencies=["a"]),
    ])
    with pytest.raises(PlanValidationError) as exc:
        validate_plan(plan)
    assert exc.value.code == "dependency_cycle"


# ── live end-to-end through handle(): "Open Fusion and terminal" ─────────────

def test_live_multi_target_desktop_through_handle(monkeypatch):
    async def scenario():
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.services.conversation_service.route_social",
            lambda _q: (None, None),
        )

        async def no_local(_self, _request):
            return None

        service._handle_local_command = MethodType(no_local, service)

        opened = []

        def _open(target, modifier=""):
            opened.append(target)
            if "terminal" in target.lower():
                return {"ok": False, "summary": "no terminal"}
            return {"ok": True, "summary": f"opened {target}"}

        monkeypatch.setattr("backend.app.tools.desktop_tool.open_target", _open)
        resp = await service.handle(AssistantRequest(query="Open Fusion and terminal"))
        assert resp.payload.get("task_status") == "partial_failure"
        statuses = {s["id"]: s["status"] for s in resp.payload["steps"]}
        assert "succeeded" in statuses.values()
        assert "failed" in statuses.values()

    asyncio.run(scenario())
