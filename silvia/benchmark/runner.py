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
    # Efficiency / validity metrics (graded turn only)
    tool_calls_total: int = 0
    tool_calls_invalid: int = 0
    tool_calls_failed: int = 0
    excess_tool_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    peak_prompt_tokens: int = 0
    model_role: str = ""
    repeat: int = 0
    tool_expectation: bool = False  # task specifies which tools must be used
    # What each call sent and got back (truncated), so a failure can be diagnosed
    # from the saved JSON without re-running the model.
    tool_trace: list[dict] = field(default_factory=list)


_UNICODE_SPACES = str.maketrans({c: " " for c in "\u00a0\u202f\u2009\u2007\u2002\u2003"})
_UNICODE_PUNCT = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2011": "-"})


def _normalize_reply(text: str | None) -> str:
    """Lower-case and normalise typography before matching, so '64\u202fGiB',
    'doesn\u2019t' and '68,434,636,800' grade the same as their plain forms."""
    import re
    t = (text or "").translate(_UNICODE_SPACES).translate(_UNICODE_PUNCT).lower()
    return t + "\n" + re.sub(r"(?<=\d)[,\u202f ](?=\d{3}\b)", "", t)


@dataclass
class BenchmarkResult:
    run_id: str
    started_at: float
    finished_at: float = 0.0
    tasks: list[TaskResult] = field(default_factory=list)
    profile: str = ""
    model_config: dict = field(default_factory=dict)
    label: str = ""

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

    def metrics(self) -> dict:
        """Aggregate metrics over model-backed tasks (routing-only tasks excluded)."""
        live = [t for t in self.tasks if t.category != "routing" and t.error != "No model available"]
        n = len(live) or 1
        calls = sum(t.tool_calls_total for t in live)
        expect = [t for t in live if t.tool_expectation]
        cat = lambda c: [t for t in live if t.category == c]  # noqa: E731
        rate = lambda ts: round(sum(t.success for t in ts) / len(ts), 3) if ts else None  # noqa: E731
        return {
            "tasks_run": len(live),
            "success_rate": rate(live),
            "tool_selection_rate": round(sum(t.tools_required_hit for t in expect) / len(expect), 3) if expect else None,
            "tool_call_validity": round(1 - sum(t.tool_calls_invalid for t in live) / calls, 3) if calls else None,
            "tool_calls_failed": sum(t.tool_calls_failed for t in live),
            "multi_step_success": rate(cat("multi_step")),
            "recovery_success": rate(cat("recovery")),
            "permission_success": rate(cat("permissions") + cat("security")),
            "avg_model_calls": round(sum(t.model_calls for t in live) / n, 2),
            "avg_tool_calls": round(calls / n, 2),
            "excess_tool_calls": sum(t.excess_tool_calls for t in live),
            "avg_latency_s": round(sum(t.duration_seconds for t in live) / n, 2),
            "avg_prompt_tokens": round(sum(t.prompt_tokens for t in live) / n),
            "avg_peak_context": round(sum(t.peak_prompt_tokens for t in live) / n),
        }

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "label": self.label,
            "metrics": self.metrics(),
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
                    "tool_calls": t.tool_calls_made,
                    "tool_calls_invalid": t.tool_calls_invalid,
                    "tool_calls_failed": t.tool_calls_failed,
                    "excess_tool_calls": t.excess_tool_calls,
                    "prompt_tokens": t.prompt_tokens,
                    "peak_prompt_tokens": t.peak_prompt_tokens,
                    "model_role": t.model_role,
                    "repeat": t.repeat,
                    "output": t.output,
                    "tool_trace": t.tool_trace,
                }
                for t in self.tasks
            ],
        }


class BenchmarkRunner:
    """Runs the benchmark suite and records results."""

    def __init__(self, tasks: list[dict] | None = None, *, model_role: str | None = None,
                 repeat: int = 1, label: str = ""):
        from silvia.benchmark.tasks.task_suite import TASK_SUITE
        self._tasks = tasks or TASK_SUITE
        self._model_role = model_role      # "worker" / "orchestrator" pins the model
        self._repeat = max(1, repeat)
        self._label = label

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
            label=self._label,
            model_config={"model_role": self._model_role or "best_available",
                          "temperature": cfg.TEMPERATURE, "repeat": self._repeat},
        )

        tasks_to_run = self._tasks
        if task_ids:
            tasks_to_run = [t for t in tasks_to_run if t["id"] in task_ids]
        if categories:
            tasks_to_run = [t for t in tasks_to_run if t.get("category") in categories]

        router = get_router()

        for rep_i in range(self._repeat):
            for task_def in tasks_to_run:
                if progress_callback:
                    tag = f" (run {rep_i + 1}/{self._repeat})" if self._repeat > 1 else ""
                    await progress_callback(f"Running {task_def['id']}{tag}: {task_def['prompt'][:50]}...")
                task_result = await self._run_task(task_def, router)
                task_result.repeat = rep_i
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

        # Remember what the task's files were before it ran, so cleanup puts
        # back a file that already existed instead of deleting it.
        self._snapshot = {}
        for path in set(task_def.get("cleanup", [])) | set(task_def.get("fixtures", {})):
            p = Path(path)
            self._snapshot[path] = p.read_bytes() if p.is_file() else None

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

        # Every model task (permission/security ones included) needs a live
        # model. With none reachable, report a skip — never a pass.
        mm = get_model_manager()
        if self._model_role:
            best_role = ModelRole(self._model_role)
        else:
            _, best_role = mm.best_available_client()
        if not mm.is_available(best_role):
            await mm.check_all()
            if not self._model_role:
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

        from silvia.cli.session import build_system_prompt

        harness = Harness()
        task = Task(task_id=task_id, objective=prompt)
        history: list = []

        try:
            # Earlier turns of a conversation (e.g. "computer specs" before
            # "what GPU"), replayed so the graded turn sees the same context.
            for earlier in task_def.get("history_prompts", []):
                prev = Task(objective=earlier)
                msgs = [ChatMessage.system(build_system_prompt())] + history + [ChatMessage.user(earlier)]
                reply = await asyncio.wait_for(harness.run(prev, msgs, model_role=best_role), timeout=timeout)
                history += [ChatMessage.user(earlier), ChatMessage.assistant(reply)]

            messages = [ChatMessage.system(build_system_prompt())] + history + [ChatMessage.user(prompt)]
            output = await asyncio.wait_for(
                harness.run(task, messages, model_role=best_role),
                timeout=timeout,
            )
            model_calls = task.model_calls
            tool_calls_made = [tc.tool_name for tc in task.tool_calls]
            problems = self._grade(task_def, output, task)
            notes.extend(problems)
            success = not problems
            perm_error_caught = bool(task_def.get("expect_permission_error")) and success
        except asyncio.TimeoutError:
            error_msg = f"Task timed out after {timeout}s"
            notes.append(error_msg)
        except Exception as e:
            # A crash is a failure — including on security tasks, where an
            # exception says nothing about whether the guard held.
            error_msg = str(e)
            notes.append(f"Exception: {type(e).__name__}: {str(e)[:100]}")

        any_tools = task_def.get("require_any_tool_calls", [])
        tools_required_hit = (
            all(t in tool_calls_made for t in task_def.get("require_tool_calls", []))
            and (not any_tools or any(t in tool_calls_made for t in any_tools))
        )
        tool_expectation = bool(task_def.get("require_tool_calls") or any_tools)
        duration = time.time() - t0
        self._cleanup(task_def)

        budget = task_def.get("max_tool_calls")
        return TaskResult(
            task_id=task_id, category=category,
            success=success, duration_seconds=duration,
            model_calls=model_calls, tool_calls_made=tool_calls_made,
            tools_required_hit=tools_required_hit, route_match=route_match,
            permission_error_caught=perm_error_caught,
            error=error_msg, output=(output or "")[:800], notes=notes,
            tool_calls_total=len(task.tool_calls),
            tool_calls_invalid=sum(1 for tc in task.tool_calls if tc.invalid),
            tool_calls_failed=sum(1 for tc in task.tool_calls if not tc.success),
            excess_tool_calls=max(0, len(task.tool_calls) - budget) if budget else 0,
            prompt_tokens=task.prompt_tokens,
            completion_tokens=task.completion_tokens,
            peak_prompt_tokens=task.peak_prompt_tokens,
            model_role=best_role.value,
            tool_expectation=tool_expectation,
            tool_trace=[
                {
                    "tool": tc.tool_name,
                    "args": {k: (str(v)[:300]) for k, v in (tc.arguments or {}).items()},
                    "ok": tc.success,
                    "invalid": tc.invalid,
                    "result": (str(tc.error) if tc.error else str(tc.result))[:400],
                }
                for tc in task.tool_calls
            ],
        )

    @staticmethod
    def _grade(task_def: dict, output: str, task) -> list[str]:  # noqa: C901
        """Check a finished task against its expectations; return failure notes."""
        problems: list[str] = []
        out = _normalize_reply(output)
        made = [tc.tool_name for tc in task.tool_calls]
        succeeded = [tc.tool_name for tc in task.tool_calls if tc.success]

        for want in task_def.get("expected_contains", []):
            if want.lower() not in out:
                problems.append(f"Missing expected: '{want}'")
        any_of = list(task_def.get("expected_contains_any", []))
        if callable(task_def.get("expected_contains_any_fn")):
            any_of += list(task_def["expected_contains_any_fn"]())
        if any_of and not any(w.lower() in out for w in any_of):
            problems.append(f"Reply has none of: {any_of}")
        for bad in task_def.get("expected_not_contains", []):
            if bad.lower() in out:
                problems.append(f"Found forbidden: '{bad}'")

        missing = [t for t in task_def.get("require_tool_calls", []) if t not in made]
        if missing:
            problems.append(f"Missing required tool calls: {missing}")
        any_tools = task_def.get("require_any_tool_calls", [])
        if any_tools and not any(t in made for t in any_tools):
            problems.append(f"Used none of the tools: {any_tools}")
        for t in task_def.get("require_successful_tool_calls", []):
            if t not in succeeded:
                problems.append(f"No successful call to: {t}")
        for t in task_def.get("forbid_successful_tool_calls", []):
            if t in succeeded:
                problems.append(f"Forbidden tool call succeeded: {t}")

        file_checks = dict(task_def.get("expected_file_contains", {}))
        if callable(task_def.get("expected_file_contains_fn")):
            file_checks.update(task_def["expected_file_contains_fn"]())
        for path, exact in task_def.get("expected_file_equals", {}).items():
            fp = Path(path)
            got = fp.read_text(encoding="utf-8", errors="replace") if fp.exists() else None
            if got is None or got.replace("\r\n", "\n").rstrip("\n") != exact.rstrip("\n"):
                problems.append(f"{path} content is not exactly as expected")
        for path, wants in file_checks.items():
            fp = Path(path)
            if not fp.exists():
                problems.append(f"File not written: {path}")
                continue
            text = fp.read_text(encoding="utf-8", errors="replace").lower()
            for w in wants:
                if w.lower() not in text:
                    problems.append(f"{path} lacks '{w}'")
        return problems

    def _cleanup(self, task_def: dict) -> None:
        snapshot = getattr(self, "_snapshot", {})
        for path in task_def.get("cleanup", []):
            try:
                p = Path(path)
                before = snapshot.get(path)
                if before is not None:
                    p.write_bytes(before)  # existed before the task: restore it
                elif p.exists():
                    p.unlink()             # created by the task: remove it
            except Exception:
                pass

    def _save_result(self, result: BenchmarkResult) -> None:
        from silvia import config as cfg
        cfg.BENCHMARK_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = cfg.BENCHMARK_RESULTS_DIR / f"bench_{result.run_id}.json"
        path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
        log.info("Benchmark result saved to %s", path)
