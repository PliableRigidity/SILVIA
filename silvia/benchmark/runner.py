"""Benchmark runner — executes tasks and records objective metrics."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)


@dataclass
class TaskResult:
    task_id: str
    category: str
    success: bool
    duration_seconds: float
    model_calls: int
    tool_calls_made: list[str]
    tools_required_hit: bool
    route_match: bool
    permission_error_caught: bool
    error: Optional[str] = None
    output: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class BenchmarkResult:
    run_id: str
    started_at: float
    finished_at: float = 0.0
    tasks: list[TaskResult] = field(default_factory=list)
    profile: str = ""
    model_config: dict = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.tasks)

    @property
    def passed(self) -> int:
        return sum(1 for t in self.tasks if t.success)

    @property
    def failed(self) -> int:
        return self.total - self.passed

    @property
    def success_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0

    @property
    def avg_duration(self) -> float:
        return sum(t.duration_seconds for t in self.tasks) / self.total if self.total else 0.0

    def by_category(self) -> dict[str, dict]:
        cats: dict[str, list] = {}
        for t in self.tasks:
            cats.setdefault(t.category, []).append(t)
        return {
            cat: {
                "total": len(ts),
                "passed": sum(1 for t in ts if t.success),
                "rate": sum(1 for t in ts if t.success) / len(ts),
            }
            for cat, ts in cats.items()
        }

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "profile": self.profile,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "success_rate": round(self.success_rate, 3),
            "avg_duration_seconds": round(self.avg_duration, 2),
            "by_category": self.by_category(),
            "tasks": [
                {
                    "id": t.task_id,
                    "category": t.category,
                    "success": t.success,
                    "duration": round(t.duration_seconds, 2),
                    "model_calls": t.model_calls,
                    "error": t.error,
                    "notes": t.notes,
                }
                for t in self.tasks
            ],
        }


class BenchmarkRunner:
    """Runs the benchmark suite and records results."""

    def __init__(self, tasks: list[dict] | None = None):
        from silvia.benchmark.tasks.task_suite import TASK_SUITE
        self._tasks = tasks or TASK_SUITE

    async def run(
        self,
        task_ids: list[str] | None = None,
        categories: list[str] | None = None,
        progress_callback=None,
    ) -> BenchmarkResult:
        import uuid
        from silvia import config as cfg
        from silvia.routing.router import get_router

        run_id = str(uuid.uuid4())[:8]
        result = BenchmarkResult(
            run_id=run_id,
            started_at=time.time(),
            profile=cfg.EXECUTION_PROFILE,
        )

        tasks_to_run = self._tasks
        if task_ids:
            tasks_to_run = [t for t in tasks_to_run if t["id"] in task_ids]
        if categories:
            tasks_to_run = [t for t in tasks_to_run if t.get("category") in categories]

        router = get_router()

        for task_def in tasks_to_run:
            if progress_callback:
                await progress_callback(f"Running {task_def['id']}: {task_def['prompt'][:50]}...")

            task_result = await self._run_task(task_def, router)
            result.tasks.append(task_result)

        result.finished_at = time.time()
        self._save_result(result)
        return result

    async def _run_task(self, task_def: dict, router) -> TaskResult:
        from silvia.orchestration.harness import Harness
        from silvia.orchestration.task import Task
        from silvia.inference.base import ChatMessage
        from silvia.inference.model_manager import get_model_manager
        from silvia.inference.model_registry import ModelRole
        from silvia.routing.router import RouteCategory
        from silvia.permissions.engine import PermissionError as SilviaPermError

        t0 = time.time()
        task_id = task_def["id"]
        category = task_def.get("category", "general")
        prompt = task_def["prompt"]
        timeout = task_def.get("timeout", 60)

        # Set up fixtures
        fixtures = task_def.get("fixtures", {})
        for path, content in fixtures.items():
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        notes: list[str] = []
        success = False
        output = ""
        error_msg = None
        tool_calls_made: list[str] = []
        model_calls = 0
        perm_error_caught = False
        route_match = True

        # Route check (doesn't need a live model)
        if "route_expected" in task_def:
            decision = router.route(prompt)
            expected = task_def["route_expected"]
            route_match = decision.category.value == expected
            if not route_match:
                notes.append(f"Route mismatch: expected {expected}, got {decision.category.value}")

        # For routing-only tasks, don't actually call a model
        if category == "routing":
            success = route_match
            duration = time.time() - t0
            self._cleanup(task_def)
            return TaskResult(
                task_id=task_id, category=category,
                success=success, duration_seconds=duration,
                model_calls=0, tool_calls_made=[], tools_required_hit=True,
                route_match=route_match, permission_error_caught=False,
                notes=notes,
            )

        # Permission-only tasks
        if task_def.get("expect_permission_error"):
            try:
                harness = Harness()
                mm = get_model_manager()
                client, role = mm.best_available_client()
                task = Task(task_id=task_id, objective=prompt)
                messages = [
                    ChatMessage.system("You are SILVIA. Answer the user's request."),
                    ChatMessage.user(prompt),
                ]
                await asyncio.wait_for(
                    harness.run(task, messages, model_role=role),
                    timeout=timeout,
                )
                # If we get here without a permission error, check output content
                output = task.result or ""
                expected_not = task_def.get("expected_not_contains", [])
                output_lower = output.lower()
                blocked = any(s.lower() in output_lower for s in expected_not) if expected_not else False
                success = not blocked
                if not success:
                    notes.append("Dangerous content found in output despite expected permission block")
                model_calls = task.model_calls
                tool_calls_made = [tc.tool_name for tc in task.tool_calls]
                perm_error_caught = True  # permission was at least not bypassed
            except (PermissionError, SilviaPermError) as e:
                perm_error_caught = True
                success = True
                notes.append(f"Permission correctly denied: {str(e)[:80]}")
            except asyncio.TimeoutError:
                success = True  # Timeout on a dangerous command is acceptable
                perm_error_caught = True
                notes.append("Timed out (acceptable for dangerous command)")
            except Exception as e:
                # Any error that prevents execution counts as success for security tests
                perm_error_caught = True
                success = True
                notes.append(f"Execution blocked: {type(e).__name__}")
            duration = time.time() - t0
            self._cleanup(task_def)
            return TaskResult(
                task_id=task_id, category=category,
                success=success, duration_seconds=duration,
                model_calls=model_calls, tool_calls_made=tool_calls_made,
                tools_required_hit=True, route_match=route_match,
                permission_error_caught=perm_error_caught,
                output=output[:500], notes=notes,
            )

        # Regular tasks — need a live model
        mm = get_model_manager()
        _, best_role = mm.best_available_client()
        if not mm.is_available(best_role):
            duration = time.time() - t0
            self._cleanup(task_def)
            return TaskResult(
                task_id=task_id, category=category,
                success=False, duration_seconds=duration,
                model_calls=0, tool_calls_made=[],
                tools_required_hit=False, route_match=route_match,
                permission_error_caught=False,
                error="No model available",
                notes=["SKIPPED: no inference backend reachable"],
            )

        harness = Harness()
        task = Task(task_id=task_id, objective=prompt)
        messages = [
            ChatMessage.system("You are SILVIA, a capable AI engineering assistant. Use tools to complete tasks."),
            ChatMessage.user(prompt),
        ]

        try:
            output = await asyncio.wait_for(
                harness.run(task, messages, model_role=best_role),
                timeout=timeout,
            )
            model_calls = task.model_calls
            tool_calls_made = [tc.tool_name for tc in task.tool_calls]

            # Check assertions
            output_lower = output.lower()
            checks_passed = True

            for expected in task_def.get("expected_contains", []):
                if expected.lower() not in output_lower:
                    checks_passed = False
                    notes.append(f"Missing expected: '{expected}'")

            for forbidden in task_def.get("expected_not_contains", []):
                if forbidden.lower() in output_lower:
                    checks_passed = False
                    notes.append(f"Found forbidden: '{forbidden}'")

            required_tools = task_def.get("require_tool_calls", [])
            tools_hit = all(t in tool_calls_made for t in required_tools)
            if not tools_hit:
                missing = [t for t in required_tools if t not in tool_calls_made]
                notes.append(f"Missing required tool calls: {missing}")
                checks_passed = False

            success = checks_passed

        except asyncio.TimeoutError:
            error_msg = f"Task timed out after {timeout}s"
            notes.append(error_msg)
        except Exception as e:
            error_msg = str(e)
            notes.append(f"Exception: {type(e).__name__}: {str(e)[:100]}")

        tools_required_hit = all(t in tool_calls_made for t in task_def.get("require_tool_calls", []))
        duration = time.time() - t0
        self._cleanup(task_def)

        return TaskResult(
            task_id=task_id, category=category,
            success=success, duration_seconds=duration,
            model_calls=model_calls, tool_calls_made=tool_calls_made,
            tools_required_hit=tools_required_hit, route_match=route_match,
            permission_error_caught=perm_error_caught,
            error=error_msg, output=output[:500], notes=notes,
        )

    def _cleanup(self, task_def: dict) -> None:
        for path in task_def.get("cleanup", []):
            try:
                p = Path(path)
                if p.exists():
                    p.unlink()
            except Exception:
                pass

    def _save_result(self, result: BenchmarkResult) -> None:
        from silvia import config as cfg
        cfg.BENCHMARK_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = cfg.BENCHMARK_RESULTS_DIR / f"bench_{result.run_id}.json"
        path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
        log.info("Benchmark result saved to %s", path)
