"""Phase 8 — dependency-aware multi-step execution.

A deterministic scheduler that executes a validated ``TaskPlan`` step by step,
honouring dependencies and conditions, recording a structured ``ExecutionOutcome``
and ``VerificationOutcome`` per step, blocking dependents of failed steps, and
aggregating a truthful ``TaskExecutionResult``.

This replaces the old "LLM loop calling tools and feeding rendered prose back as
state" behaviour. The plan is validated against the capability registry before any
execution; prose is never used to represent execution state.
"""
from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.tracing import record_trace
from backend.app.orchestration.task_models import (
    ExecutionOutcome,
    OutcomeStatus,
    StepStatus,
    TaskExecutionResult,
    TaskPlan,
    TaskStatus,
    TaskStep,
    VerificationOutcome,
    VerificationStatus,
)


class PlanValidationError(Exception):
    """Raised when a TaskPlan cannot be safely executed (Phase 8F)."""

    def __init__(self, code: str, message: str, step_id: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.step_id = step_id


# ── 8F / 8G: plan validation ─────────────────────────────────────────────────

def _detect_cycle(steps: list[TaskStep]) -> list[str] | None:
    graph = {step.id: list(step.dependencies) for step in steps}
    WHITE, GREY, BLACK = 0, 1, 2
    color = {sid: WHITE for sid in graph}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        color[node] = GREY
        stack.append(node)
        for dep in graph.get(node, []):
            if color.get(dep) == GREY:
                return stack[stack.index(dep):] + [dep]
            if color.get(dep) == WHITE:
                cycle = visit(dep)
                if cycle:
                    return cycle
        color[node] = BLACK
        stack.pop()
        return None

    for sid in graph:
        if color[sid] == WHITE:
            cycle = visit(sid)
            if cycle:
                return cycle
    return None


def validate_plan(plan: TaskPlan) -> None:
    """Validate a plan before execution. Raises PlanValidationError if unsafe."""
    registry = get_capability_registry()
    steps = plan.steps
    if not steps:
        raise PlanValidationError("empty_plan", "The plan has no steps.")

    ids = [step.id for step in steps]
    if len(ids) != len(set(ids)):
        raise PlanValidationError("duplicate_step_id", "Step IDs are not unique.")

    id_set = set(ids)
    for step in steps:
        for dep in step.dependencies:
            if dep not in id_set:
                raise PlanValidationError(
                    "missing_dependency",
                    f"Step '{step.id}' depends on unknown step '{dep}'.",
                    step_id=step.id,
                )
        if step.condition and step.condition.when_step not in id_set:
            raise PlanValidationError(
                "missing_condition_step",
                f"Step '{step.id}' condition references unknown step "
                f"'{step.condition.when_step}'.",
                step_id=step.id,
            )

    cycle = _detect_cycle(steps)
    if cycle:
        raise PlanValidationError(
            "dependency_cycle", f"Dependency cycle detected: {' -> '.join(cycle)}"
        )

    for step in steps:
        capability = registry.resolve(step.action)
        if capability is None:
            raise PlanValidationError(
                "unknown_capability",
                f"Step '{step.id}' uses unknown capability '{step.action}'.",
                step_id=step.id,
            )
        try:
            registry.validate(step.action, step.arguments)
        except ValidationError as exc:
            raise PlanValidationError(
                "invalid_arguments",
                f"Step '{step.id}' arguments invalid for '{step.action}': "
                f"{exc.errors(include_url=False)}",
                step_id=step.id,
            )
        if registry.verification_requirement(step.action) is None:
            raise PlanValidationError(
                "unknown_verification_policy",
                f"Step '{step.id}' capability '{step.action}' has no verification policy.",
                step_id=step.id,
            )


# ── 8H: deterministic scheduler ──────────────────────────────────────────────

class TaskExecutor:
    def __init__(self, runtime: Any) -> None:
        self._runtime = runtime
        self._state: dict[str, dict[str, Any]] = {}

    async def execute(self, plan: TaskPlan, request: Any = None) -> TaskExecutionResult:
        validate_plan(plan)
        record_trace("plan.validated", steps=len(plan.steps))
        steps = {step.id: step for step in plan.steps}
        for step in plan.steps:
            step.status = StepStatus.PENDING

        remaining = set(steps)
        guard = 0
        max_iterations = len(steps) * (max(s.max_attempts for s in plan.steps) + 2) + 2
        while remaining and guard < max_iterations:
            guard += 1
            ready = [
                sid for sid in remaining
                if self._deps_resolved(steps[sid], steps)
            ]
            if not ready:
                # Any still-remaining step whose deps are terminal-but-not-success
                # gets blocked; if nothing is actionable we stop.
                progressed = self._block_unreachable(remaining, steps)
                if not progressed:
                    break
                continue
            for sid in ready:
                step = steps[sid]
                remaining.discard(sid)
                await self._run_step(step, steps)
        # Anything still remaining is blocked.
        for sid in list(remaining):
            steps[sid].status = StepStatus.BLOCKED
            record_trace("step.blocked", step_id=sid, reason="unresolved_dependencies")

        return self._aggregate(plan)

    def _deps_resolved(self, step: TaskStep, steps: dict[str, TaskStep]) -> bool:
        for dep in step.dependencies:
            if steps[dep].status != StepStatus.SUCCEEDED:
                return False
        return True

    def _block_unreachable(self, remaining: set[str], steps: dict[str, TaskStep]) -> bool:
        """Block steps whose dependencies reached a terminal non-success state."""
        progressed = False
        for sid in list(remaining):
            step = steps[sid]
            for dep in step.dependencies:
                dep_status = steps[dep].status
                if dep_status in (StepStatus.FAILED, StepStatus.BLOCKED, StepStatus.CANCELLED):
                    step.status = StepStatus.BLOCKED
                    step.outcome = ExecutionOutcome(
                        capability=step.action, attempted=False,
                        status=OutcomeStatus.BLOCKED,
                        error_code="DEPENDENCY_FAILED",
                        error_message=f"Dependency '{dep}' did not succeed.",
                    )
                    record_trace("step.blocked", step_id=sid, dependency=dep,
                                 dependency_status=dep_status.value)
                    remaining.discard(sid)
                    progressed = True
                    break
                if dep_status == StepStatus.SKIPPED:
                    # A skipped (conditional no-op) dependency propagates skip.
                    step.status = StepStatus.SKIPPED
                    record_trace("step.skipped", step_id=sid, reason="dependency_skipped")
                    remaining.discard(sid)
                    progressed = True
                    break
        return progressed

    async def _run_step(self, step: TaskStep, steps: dict[str, TaskStep]) -> None:
        record_trace("step.ready", step_id=step.id, action=step.action)
        step.status = StepStatus.READY

        if step.condition is not None:
            holds = self._evaluate_condition(step)
            record_trace(
                "condition.evaluated", step_id=step.id,
                when_step=step.condition.when_step, holds=holds,
            )
            if not holds:
                step.status = StepStatus.SKIPPED
                step.outcome = ExecutionOutcome(
                    capability=step.action, attempted=False, status=OutcomeStatus.NOT_ATTEMPTED,
                    error_message="Condition not met; step skipped.",
                )
                record_trace("step.skipped", step_id=step.id, reason="condition_false")
                return

        attempts = 0
        while True:
            attempts += 1
            step.attempts = attempts
            step.status = StepStatus.RUNNING
            record_trace("step.started", step_id=step.id, action=step.action, attempt=attempts)
            response = await self._runtime._run_tool(step.action, dict(step.arguments))
            failed = response is None or bool(
                getattr(response, "payload", {}).get("execution_failed")
            )
            if not failed:
                break
            if attempts < step.max_attempts and step.retry_policy != "none":
                record_trace("step.retry", step_id=step.id, attempt=attempts)
                continue
            break

        self._record_step_result(step, response)

    def _record_step_result(self, step: TaskStep, response: Any) -> None:
        payload = getattr(response, "payload", {}) or {}
        failed = response is None or bool(payload.get("execution_failed"))
        ver_status = payload.get("verification_status")
        # Persist any state the tool exposed for downstream conditions.
        if isinstance(payload.get("state"), dict):
            self._state[step.id] = payload["state"]

        if failed:
            step.status = StepStatus.FAILED
            step.outcome = ExecutionOutcome.failed(
                capability=step.action,
                error_code="STEP_EXECUTION_FAILED",
                error_message=(payload.get("error") or getattr(response, "answer", None)),
            )
            record_trace("step.failed", step_id=step.id, action=step.action)
        else:
            step.status = StepStatus.SUCCEEDED
            step.outcome = ExecutionOutcome.succeeded_outcome(
                capability=step.action,
                raw_result=getattr(response, "title", None),
            )
            record_trace("step.completed", step_id=step.id, action=step.action,
                         verification=ver_status)
        if ver_status:
            step.verification = VerificationOutcome(
                capability=step.action, status=VerificationStatus(ver_status), attempted=True
            )
            step.outcome.verification_status = ver_status
        step.outcome.side_effects.append({"answer": getattr(response, "answer", None)})

    def _evaluate_condition(self, step: TaskStep) -> bool:
        cond = step.condition
        state = self._state.get(cond.when_step, {})
        value = state.get(cond.field)
        if cond.equals is not None:
            return value == cond.equals
        if cond.not_equals is not None:
            return value != cond.not_equals
        # No comparator: truthiness of the referenced field.
        return bool(value)

    # ── 8K: aggregation ─────────────────────────────────────────────────────
    def _aggregate(self, plan: TaskPlan) -> TaskExecutionResult:
        succeeded, failed, blocked, skipped = [], [], [], []
        step_dicts = []
        verification_summary: dict[str, str] = {}
        for step in plan.steps:
            step_dicts.append({
                "id": step.id,
                "action": step.action,
                "status": step.status.value,
                "error": (step.outcome.error_message if step.outcome else None),
                "verification": (step.verification.status.value if step.verification else None),
            })
            if step.verification:
                verification_summary[step.id] = step.verification.status.value
            if step.status == StepStatus.SUCCEEDED:
                succeeded.append(step.id)
            elif step.status == StepStatus.FAILED:
                failed.append(step.id)
            elif step.status == StepStatus.BLOCKED:
                blocked.append(step.id)
            elif step.status in (StepStatus.SKIPPED, StepStatus.CANCELLED):
                skipped.append(step.id)

        if failed or blocked:
            task_status = (
                TaskStatus.FAILED if not succeeded and not skipped
                else TaskStatus.PARTIAL_FAILURE
            )
            if blocked and not failed and not succeeded:
                task_status = TaskStatus.BLOCKED
        else:
            task_status = TaskStatus.SUCCEEDED

        result = TaskExecutionResult(
            task_status=task_status,
            steps=step_dicts,
            successful_steps=succeeded,
            failed_steps=failed,
            blocked_steps=blocked,
            skipped_steps=skipped,
            verification_summary=verification_summary,
        )
        result.answer = render_task_result(result, plan)
        record_trace("task.completed", task_status=task_status.value,
                     succeeded=len(succeeded), failed=len(failed),
                     blocked=len(blocked), skipped=len(skipped))
        return result


# ── 8L: truthful response rendering ──────────────────────────────────────────

def _label(step_dict: dict) -> str:
    args_target = None
    return step_dict.get("action", "step")


def render_task_result(result: TaskExecutionResult, plan: TaskPlan) -> str:
    by_id = {s.id: s for s in plan.steps}

    def target(step_id: str) -> str:
        step = by_id.get(step_id)
        if not step:
            return step_id
        return str(step.arguments.get("target") or step.arguments.get("capability")
                   or step.arguments.get("name") or step.action)

    parts: list[str] = []
    for sd in result.steps:
        name = target(sd["id"])
        status = sd["status"]
        if status == "succeeded":
            if sd.get("verification") == "unknown":
                parts.append(f"{name} was requested, but I couldn't verify it completed")
            else:
                parts.append(f"{name} succeeded")
        elif status == "failed":
            parts.append(f"{name} failed")
        elif status == "blocked":
            parts.append(f"{name} was not attempted because a prerequisite failed")
        elif status == "skipped":
            parts.append(f"{name} was not needed")
    summary = "; ".join(parts) if parts else "No steps were executed."

    if result.task_status == TaskStatus.SUCCEEDED:
        return summary + "."
    if result.task_status == TaskStatus.PARTIAL_FAILURE:
        return summary + "."
    if result.task_status == TaskStatus.BLOCKED:
        return summary + "."
    return summary + "."


async def execute_task_plan(runtime: Any, plan: TaskPlan, request: Any = None) -> TaskExecutionResult:
    return await TaskExecutor(runtime).execute(plan, request)
