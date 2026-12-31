"""Execution Engine — agentic multi-step task executor via Hermes.

Routes multi-step queries to the execution model (hermes3 / qwen2.5:7b),
which can call SILVIA tools iteratively until the task is complete.
"""
from __future__ import annotations

import logging
import time

from backend.app.models.assistant import AgentStatus, AssistantResponse, CommandLogEntry
from backend.app.services.hermes_service import call_with_tools, finish_with_results, get_execution_model
from backend.app.services.speech_sanitizer import sanitize_for_speech
from backend.app.orchestration.tracing import record_trace
from backend.app.orchestration.task_context import (
    get_current_task,
    reset_current_task,
    set_current_task,
)
from backend.app.orchestration.task_interpreter import interpret_request
from backend.app.orchestration.capability_registry import get_capability_registry

logger = logging.getLogger(__name__)

_MAX_ITERATIONS = 5

# Tools exposed to Hermes — matches the tools wired in conversation_service._run_tool
_HERMES_TOOLS = [
    {"name": "get_time", "description": "Get current local time", "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "get_time_in", "description": "Get time in a city/country", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}},
    {"name": "get_weather", "description": "Get weather for a place", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}},
    {"name": "get_stock_price", "description": "Get stock price", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "get_watch_alerts", "description": "Get active Watch Officer alerts", "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "run_command", "description": "Run a shell command", "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}, "required": ["cmd"]}},
    {"name": "semantic_search", "description": "Search past conversations semantically", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
]


def _hermes_tools() -> list[dict]:
    """Combine unmigrated legacy tools with registry-generated definitions."""
    registered = get_capability_registry().hermes_tools()
    registered_names = {tool["name"] for tool in registered}
    return [tool for tool in _HERMES_TOOLS if tool["name"] not in registered_names] + registered


def is_multistep(query: str) -> bool:
    """Detect if a query requires multi-step execution."""
    lowered = query.lower()
    multistep_signals = [
        " then ", " after that", " followed by", " and then ",
        "if it's online", "if it is online", "if it's offline", "if they're",
        "when it", "once you", "first check", "check if",
        " also ", "and show me", "and tell me", "give me both",
    ]
    # Need at least 2 distinct intent phrases
    found = sum(1 for s in multistep_signals if s in lowered)
    return found >= 1 and len(query.split()) > 8


class ExecutionEngine:
    def __init__(self, conversation_service=None) -> None:
        self._cs = conversation_service

    async def run(self, task: str, request) -> AssistantResponse | None:
        typed_task = get_current_task()
        token = None
        if typed_task is None:
            typed_task = interpret_request(request)
            token = set_current_task(typed_task)
        record_trace("task.execution_entered", task_id=typed_task.id)
        try:
            return await self._run_impl(task, request)
        finally:
            if token is not None:
                reset_current_task(token)

    async def _run_impl(self, task: str, request) -> AssistantResponse | None:
        """
        Run an agentic execution loop for a multi-step task.
        Returns AssistantResponse or None if execution model unavailable.
        """
        model = await get_execution_model()
        if model is None:
            record_trace(
                "fallback.transition",
                source="execution_engine",
                target="legacy_operational_path",
                reason="execution_model_unavailable",
            )
            return None

        started = time.perf_counter()
        tool_results: list[dict] = []
        iterations = 0
        history: list[dict] = []
        final_content = ""

        await self._emit(f"[HERMES] {model}", f"Executing: {task[:80]}")

        while iterations < _MAX_ITERATIONS:
            iterations += 1

            step = await call_with_tools(task, _hermes_tools(), history=history, model=model)

            if step.get("error"):
                logger.warning("Hermes step error: %s", step["error"])
                break

            # Hermes returned content (final answer) with no more tool calls
            if step["done"] and step["content"]:
                final_content = step["content"]
                break

            # No tool calls and no content — done
            if not step["tool_calls"] and not step["content"]:
                break

            # Execute each tool call
            step_results = []
            for tc in step["tool_calls"]:
                tool_name = tc["name"]
                tool_args = tc["arguments"]
                await self._emit(f"[HERMES] {tool_name}", str(tool_args)[:80])

                tool_resp = await self._execute_tool(tool_name, tool_args)
                failed = tool_resp is not None and bool(
                    getattr(tool_resp, "payload", {}).get("execution_failed")
                )
                record_trace(
                    "hermes.tool_result",
                    status=(
                        "failed" if failed
                        else "response" if tool_resp is not None
                        else "none"
                    ),
                    name=tool_name,
                    args=tool_args,
                )
                # Phase 6: feed failures back as explicit failures so the model
                # cannot treat a failed step as a silent success.
                if tool_resp is None:
                    result_str = f"[{tool_name}: no result]"
                elif failed:
                    result_str = f"[{tool_name} FAILED] {tool_resp.answer}"
                else:
                    result_str = tool_resp.answer
                step_results.append({"tool": tool_name, "result": result_str[:500]})
                tool_results.append({"tool": tool_name, "result": result_str[:500]})

            # Feed tool results back into the conversation
            history.append({"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": tc["name"], "arguments": tc["arguments"]}}
                for tc in step["tool_calls"]
            ]})
            for r in step_results:
                history.append({
                    "role": "tool",
                    "content": r["result"],
                })

        # Synthesize final answer if Hermes didn't provide one
        if not final_content and tool_results:
            final_content = await finish_with_results(task, tool_results, model=model)
        elif not final_content:
            record_trace(
                "fallback.transition",
                source="execution_engine",
                target="legacy_operational_path",
                reason="no_final_content_or_tool_results",
            )
            return None  # Let normal flow handle it

        elapsed = (time.perf_counter() - started) * 1000
        tool_names = list({r["tool"] for r in tool_results})

        return AssistantResponse(
            mode="conversation",
            title="Execution Engine",
            answer=final_content,
            confidence=0.88,
            reasoning=f"Hermes multi-step execution ({iterations} iteration{'s' if iterations != 1 else ''}, {len(tool_results)} tool call{'s' if len(tool_results) != 1 else ''})",
            processing_time_ms=elapsed,
            sources=[],
            agents=[AgentStatus(
                name=f"Hermes ({model})",
                role="execution",
                state="complete",
                confidence=88,
                summary=f"Executed {len(tool_results)} tool calls: {', '.join(tool_names) or 'none'}",
            )],
            logs=[CommandLogEntry(
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                title="Hermes Execution",
                detail=f"{iterations} iter · {len(tool_results)} calls · {elapsed:.0f}ms",
            )],
            payload={"speech_text": sanitize_for_speech(final_content), "tool_results": tool_results},
        )

    async def _execute_tool(self, name: str, args: dict):
        if self._cs is None:
            record_trace("hermes.tool_result", status="none", name=name, args=args, reason="no_conversation_service")
            return None
        try:
            response = await self._cs._run_tool(name, args)
            record_trace(
                "hermes.tool_result",
                status="response" if response is not None else "none",
                name=name,
                args=args,
            )
            return response
        except Exception as exc:
            logger.warning("Hermes tool execution failed %s(%s): %s", name, args, exc)
            record_trace(
                "hermes.tool_result",
                status="exception_swallowed",
                name=name,
                args=args,
                error=f"{type(exc).__name__}: {exc}",
            )
            return None

    async def _emit(self, title: str, detail: str, level: str = "info") -> None:
        if self._cs and self._cs.event_service:
            await self._cs.event_service.emit(title, detail, level)
