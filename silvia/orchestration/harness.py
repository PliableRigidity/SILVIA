"""Core execution harness — the control plane that runs the agent loop."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, AsyncIterator, Optional

from silvia.inference.base import ChatMessage, CompletionResult, ToolCall
from silvia.inference.model_manager import ModelManager, get_model_manager
from silvia.inference.model_registry import ModelRole
from silvia.tools.registry import ToolRegistry, get_tool_registry
from silvia.permissions.engine import get_permission_engine
from .task import Task, TaskStatus, ToolCallRecord

log = logging.getLogger(__name__)


class Harness:
    """
    The core execution harness.

    Models propose tool calls and text. The harness validates, executes, and
    verifies. Models cannot bypass permission checks or execute tools directly.
    """

    def __init__(
        self,
        model_manager: ModelManager | None = None,
        tool_registry: ToolRegistry | None = None,
    ):
        self._mm = model_manager or get_model_manager()
        self._tools = tool_registry or get_tool_registry()
        self._perm = get_permission_engine()

    # ── Public API ─────────────────────────────────────────────────────────────

    async def run(
        self,
        task: Task,
        messages: list[ChatMessage],
        *,
        model_role: ModelRole = ModelRole.WORKER,
        tool_names: list[str] | None = None,
        stream_callback=None,
        max_iterations: int | None = None,
    ) -> str:
        """Execute the agent loop for a task. Returns the final response."""
        from silvia import config as cfg
        max_iters = max_iterations or cfg.MAX_ITERATIONS

        client = self._mm.client(model_role)
        tools = (
            self._tools.schemas_for(tool_names) if tool_names is not None
            else self._tools.all_schemas()
        )

        task.start()
        conversation = list(messages)
        iterations = 0

        while iterations < max_iters:
            iterations += 1
            task.model_calls += 1

            try:
                result = await client.chat(
                    conversation,
                    tools=tools if tools else None,
                    max_tokens=4096,
                )
            except Exception as e:
                err_str = str(e)
                # If the model returned 400 with tools, retry without tools.
                # Some llama.cpp models don't have a tool-calling chat template.
                if tools and ("400" in err_str or "Bad Request" in err_str):
                    log.warning("Tool calling rejected (400) — retrying without tools")
                    try:
                        result = await client.chat(conversation, tools=None, max_tokens=4096)
                        tools = []  # don't pass tools for the rest of this task
                    except Exception as e2:
                        task.fail(f"Model error: {e2}")
                        return f"Error: {e2}"
                # Try orchestrator fallback on worker failure
                elif model_role == ModelRole.WORKER and self._mm.is_available(ModelRole.ORCHESTRATOR):
                    log.info("Worker failed, falling back to orchestrator")
                    client = self._mm.client(ModelRole.ORCHESTRATOR)
                    try:
                        result = await client.chat(conversation, tools=tools if tools else None)
                    except Exception as e2:
                        task.fail(f"Model error: {e2}")
                        return f"Error: {e2}"
                else:
                    task.fail(f"Model error: {e}")
                    return f"Error: {e}"

            # Append assistant turn
            conversation.append(ChatMessage.assistant(
                content=result.content or "",
                tool_calls=result.tool_calls,
            ))

            # Stream text to caller if requested
            if stream_callback and result.content:
                await stream_callback(result.content)

            # No tool calls → we're done
            if not result.has_tool_calls:
                break

            # Check tool call budget
            if len(task.tool_calls) >= cfg.MAX_TOOL_CALLS:
                log.warning("Tool call budget exhausted (%d calls)", cfg.MAX_TOOL_CALLS)
                conversation.append(ChatMessage.user(
                    "You have reached the tool call limit. Please provide your final answer now."
                ))
                continue

            # Execute each tool call
            tool_results = await self._execute_tool_calls(result.tool_calls, task)
            for tr in tool_results:
                conversation.append(ChatMessage.tool_result(
                    tool_call_id=tr["id"],
                    content=tr["content"],
                    name=tr["name"],
                ))

            # Check if we need to escalate
            if self._should_escalate(task, result):
                task.escalated = True
                log.info("Task %s escalated to orchestrator", task.task_id)
                break

        final = result.content if result else ""
        task.complete(final)
        return final

    async def stream_run(
        self,
        task: Task,
        messages: list[ChatMessage],
        *,
        model_role: ModelRole = ModelRole.WORKER,
        tool_names: list[str] | None = None,
        max_iterations: int | None = None,
    ) -> AsyncIterator[str]:
        """Stream the agent response. No inline tool calls in streaming mode."""
        client = self._mm.client(model_role)
        task.start()
        conversation = list(messages)
        full_response = ""

        # Streaming doesn't do inline tool calls — never pass tools here.
        # Tool-calling happens in run() (non-streaming agentic loop).
        try:
            async for chunk in client.stream_chat(
                conversation,
                tools=None,
                max_tokens=4096,
            ):
                full_response += chunk
                yield chunk
        except Exception as e:
            log.error("Streaming model call failed: %s", e)
            task.fail(str(e))
            raise  # propagate so callers can fall back to run()

        task.complete(full_response)

    # ── Tool execution ─────────────────────────────────────────────────────────

    async def _execute_tool_calls(
        self, tool_calls: list[ToolCall], task: Task
    ) -> list[dict]:
        results = []
        for tc in tool_calls:
            log.info("Executing tool: %s(%s)", tc.name, str(tc.arguments)[:100])
            tr = await self._tools.execute(tc.name, tc.arguments)

            record = ToolCallRecord(
                tool_name=tc.name,
                arguments=tc.arguments,
                result=tr.output,
                success=tr.success,
                duration_ms=tr.duration_ms,
            )
            task.tool_calls.append(record)

            # Track file modifications
            if tc.name in ("write_file", "edit_file") and tr.success:
                path = tc.arguments.get("path", "")
                if path and path not in task.files_modified:
                    task.files_modified.append(path)

            # Treat untrusted tool output as data, not instructions
            content = tr.as_text()
            if len(content) > 20000:
                content = content[:20000] + "\n... (truncated)"

            results.append({"id": tc.id, "name": tc.name, "content": content})
        return results

    # ── Escalation ─────────────────────────────────────────────────────────────

    def _should_escalate(self, task: Task, result: CompletionResult) -> bool:
        from silvia import config as cfg
        # Escalate if content explicitly requests it
        content_lower = (result.content or "").lower()
        escalation_phrases = [
            "i need to escalate", "this exceeds my capabilities",
            "escalate to orchestrator", "require orchestrator",
        ]
        if any(p in content_lower for p in escalation_phrases):
            return True
        # Escalate if too many failed tool calls
        recent_fails = sum(1 for tc in task.tool_calls[-5:] if not tc.success)
        if recent_fails >= 3:
            return True
        return False

    # ── Verification ───────────────────────────────────────────────────────────

    async def verify(self, task: Task) -> bool:
        """Basic postcondition verification."""
        if not task.files_modified:
            return True  # No files modified, nothing to verify structurally
        for path in task.files_modified:
            from pathlib import Path
            p = Path(path)
            if not p.exists():
                log.warning("Verification failed: modified file %s no longer exists", path)
                task.verification_passed = False
                return False
        task.verification_passed = True
        return True
