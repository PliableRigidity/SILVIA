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
from silvia.events import emit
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

    async def run(self, task: Task, messages: list[ChatMessage], *,
                  model_role: ModelRole = ModelRole.WORKER, stream: bool = False, **kw) -> str:
        """Execute the agent loop for a task; see ``_run`` for the arguments.

        Publishes ``turn_start``/``turn_end`` (and, inside, model, token, tool,
        escalation and fallback events) on the event bus. ``stream=True``
        streams each model reply, publishing ``token`` events as text arrives;
        the result is identical to a non-streamed run.
        """
        emit("turn_start", objective=task.objective[:300], role=model_role.value)
        status = "failed"
        try:
            out = await self._run(task, messages, model_role=model_role, stream=stream, **kw)
            status = "failed" if out.startswith("Error:") else "completed"
            return out
        except asyncio.CancelledError:
            status = "cancelled"
            task.status = TaskStatus.CANCELLED
            raise
        finally:
            emit("turn_end", status=status, model_calls=task.model_calls,
                 tool_calls=len(task.tool_calls))

    def _model_name(self, role: ModelRole) -> str:
        try:
            spec = self._mm.registry().get(role)
            return spec.display_name or spec.id
        except Exception:
            return role.value

    async def _chat(self, client, role: ModelRole, conversation, *, stream: bool,
                    iteration: int, ctx: int, **kw) -> CompletionResult:
        """One model call, with its events. Streaming only when asked."""
        emit("model_call", role=role.value, model=self._model_name(role),
             iteration=iteration, context_limit=ctx, streaming=stream)
        if stream:
            kw["on_token"] = lambda text, reasoning=False: emit(
                "token", text=text, reasoning=reasoning)
        result = await client.chat(conversation, **kw)
        emit("model_result", role=role.value, prompt_tokens=result.prompt_tokens,
             completion_tokens=result.completion_tokens, finish_reason=result.finish_reason,
             latency_ms=round(result.latency_ms), tool_calls=len(result.tool_calls))
        return result

    async def _run(
        self,
        task: Task,
        messages: list[ChatMessage],
        *,
        model_role: ModelRole = ModelRole.WORKER,
        stream: bool = False,
        tool_names: list[str] | None = None,
        stream_callback=None,
        max_iterations: int | None = None,
        max_tool_calls: int | None = None,
        on_tool_call=None,
        on_tool_result=None,
        exchange: list[ChatMessage] | None = None,
    ) -> str:
        """Execute the agent loop for a task. Returns the final response.

        ``tool_names``: None offers every usable tool; a list (even an empty
        one) restricts the model to exactly those, and calls to any other tool
        are refused at execution time, not only hidden from the schema.
        ``on_tool_call(name, arguments)`` and ``on_tool_result(name, text, ok)``
        are optional async callbacks for live display of tool activity.
        ``exchange``, if given, receives this run's tool calls and their
        results (assistant tool-call messages and tool messages, in order), so a
        chat session can keep them in its history: without them the next turn
        cannot know what was done ("where is the file?").

        Each model reply ends one of four ways, each handled explicitly
        (classification adapted from OpenCode's session runner, MIT):
          tool calls   -> run them, continue
          text         -> final answer
          empty        -> nudge for a visible answer (at most twice)
          cut off      -> ask it to continue in smaller pieces (at most twice)
        The last iteration disables tools and asks for a summary, so a long
        task ends with an answer instead of "(stopped after N iterations)".
        """
        from silvia import config as cfg
        max_iters = max_iterations or cfg.MAX_ITERATIONS
        tool_budget = cfg.MAX_TOOL_CALLS if max_tool_calls is None else max_tool_calls

        client = self._mm.client(model_role)
        if tool_names is None:  # default: the tier's tool policy
            tool_names = self._tools.names_for_role(model_role.value)
        allowed = set(tool_names)
        tools = self._tools.schemas_for(tool_names)

        task.start()
        conversation = list(messages)
        iterations = 0
        result: CompletionResult | None = None
        empty_nudges = length_nudges = 0
        # After a cut-off or malformed call, sample the next reply a little
        # warmer: at temperature 0 a model stuck in a repetition loop produces
        # the identical loop on every retry (seen with the 8B worker).
        unstick = False
        transient_retries = 0
        compacted_for_overflow = False

        while iterations < max_iters:
            iterations += 1
            task.model_calls += 1
            last_step = iterations == max_iters and bool(tools)
            if last_step:
                conversation.append(ChatMessage.user(LAST_STEP_PROMPT))
                tools = []

            ctx = self._context_length(model_role)
            self._fit_context(conversation, ctx, last_prompt_tokens=result.prompt_tokens if result else 0)
            max_tokens = self._max_tokens(conversation, ctx)

            try:
                result = await self._chat(
                    client, model_role, conversation, stream=stream,
                    iteration=iterations, ctx=ctx,
                    tools=tools if tools else None,
                    max_tokens=max_tokens,
                    temperature=max(cfg.TEMPERATURE, UNSTICK_TEMPERATURE) if unstick else cfg.TEMPERATURE,
                )
                transient_retries = 0
            except Exception as e:
                err_str = str(e)
                err_low = err_str.lower()
                kind = classify_model_error(err_str)
                tool_rejected = (
                    tools and ("400" in err_str or "bad request" in err_low)
                    and any(k in err_low for k in ("tool", "function", "template"))
                )
                if kind == "overflow" and not compacted_for_overflow:
                    # Another model won't fix an over-full context: shrink it.
                    log.warning("Context overflow — pruning old tool output and retrying")
                    emit("notice", level="warning",
                         text="Context window full: clipped old tool output and retrying")
                    compacted_for_overflow = True
                    _prune_tool_outputs(conversation, keep_last=0, clip=1500)
                    iterations -= 1
                    task.model_calls -= 1
                    continue
                if kind == "transient" and transient_retries < 2:
                    transient_retries += 1
                    delay = 2 * transient_retries
                    log.info("Model call failed transiently (%s); retry %d in %ds",
                             err_str[:100], transient_retries, delay)
                    emit("notice", level="warning",
                         text=f"Model call failed ({err_str[:80]}); retry {transient_retries} in {delay}s")
                    await asyncio.sleep(delay)
                    iterations -= 1
                    task.model_calls -= 1
                    continue
                if tool_rejected:
                    # Retry without tools only when the 400 is *about* tools (e.g. a
                    # chat template without function calling), not e.g. out of VRAM.
                    log.warning("Tool calling rejected (400) — retrying without tools")
                    emit("notice", level="warning", text="Server rejected tool calling; retrying without tools")
                    try:
                        result = await self._chat(client, model_role, conversation, stream=stream,
                                                  iteration=iterations, ctx=ctx,
                                                  tools=None, max_tokens=max_tokens)
                        tools = []  # don't pass tools for the rest of this task
                    except Exception as e2:
                        task.fail(f"Model error: {e2}")
                        return f"Error: {e2}"
                # Fall back to the other tier (either direction) if it's up —
                # e.g. Ornith out of VRAM while the worker is fine.
                elif (other := (ModelRole.ORCHESTRATOR if model_role == ModelRole.WORKER
                                else ModelRole.WORKER)) and self._mm.is_available(other):
                    log.info("%s failed (%s), falling back to %s", model_role.value, err_str[:120], other.value)
                    emit("fallback", from_role=model_role.value, to_role=other.value, error=err_str[:200])
                    model_role = other
                    client = self._mm.client(other)
                    ctx = self._context_length(model_role)
                    self._fit_context(conversation, ctx, last_prompt_tokens=0)
                    try:
                        result = await self._chat(client, model_role, conversation, stream=stream,
                                                  iteration=iterations, ctx=ctx,
                                                  tools=tools if tools else None,
                                                  max_tokens=self._max_tokens(conversation, ctx),
                                                  temperature=cfg.TEMPERATURE)
                    except Exception as e2:
                        task.fail(f"Model error: {e2}")
                        return f"Error: {e2}"
                else:
                    task.fail(f"Model error: {e}")
                    return f"Error: {e}"

            task.prompt_tokens += result.prompt_tokens
            task.completion_tokens += result.completion_tokens
            task.peak_prompt_tokens = max(task.peak_prompt_tokens, result.prompt_tokens)

            # Tools are disabled on the last step; drop any calls the model made anyway.
            if last_step and result.tool_calls:
                result.tool_calls = []

            # Empty reply: no text, no tool calls. Ask for a visible answer.
            if not result.has_tool_calls and not (result.content or "").strip():
                if empty_nudges < 2 and iterations < max_iters:
                    empty_nudges += 1
                    log.info("Empty model reply — nudging (%d)", empty_nudges)
                    conversation.append(ChatMessage.user(EMPTY_REPLY_PROMPT))
                    continue
                break

            # Append assistant turn
            conversation.append(ChatMessage.assistant(
                content=result.content or "",
                tool_calls=result.tool_calls,
            ))

            # Stream text to caller if requested
            if stream_callback and result.content:
                await stream_callback(result.content)

            if not result.has_tool_calls:
                # Cut off by max_tokens: ask it to carry on rather than return half an answer.
                if (result.finish_reason == "length" and length_nudges < 2
                        and iterations < max_iters):
                    length_nudges += 1
                    conversation.append(ChatMessage.user(OUTPUT_LIMIT_PROMPT))
                    continue
                break

            # Check tool call budget. Every assistant tool call must still be
            # answered by a tool message, or the next request is malformed.
            if len(task.tool_calls) >= tool_budget:
                log.warning("Tool call budget exhausted (%d calls)", tool_budget)
                for tc in result.tool_calls:
                    conversation.append(ChatMessage.tool_result(
                        tool_call_id=tc.id,
                        content="Error: tool call limit reached; this call was not executed.",
                        name=tc.name,
                    ))
                conversation.append(ChatMessage.user(
                    "You have reached the tool call limit. Please provide your final answer now."
                ))
                tools = []  # force a plain-text answer
                continue

            # Execute each tool call
            tool_results = await self._execute_tool_calls(
                result.tool_calls, task, allowed=allowed,
                on_tool_call=on_tool_call, on_tool_result=on_tool_result,
            )
            cut_off = result.finish_reason == "length"
            for tr, tc in zip(tool_results, result.tool_calls):
                content = tr["content"]
                if cut_off and "_raw" in (tc.arguments or {}):
                    content = TRUNCATED_CALL_PROMPT  # say why, not just "invalid JSON"
                conversation.append(ChatMessage.tool_result(
                    tool_call_id=tr["id"],
                    content=content,
                    name=tr["name"],
                ))
            recent = task.tool_calls[-len(result.tool_calls):] if result.tool_calls else []
            unstick = cut_off or any(r.invalid for r in recent)

            # Repeated failures: move a worker task up to the orchestrator if it
            # is online, and keep going (stopping here would return no answer).
            if self._should_escalate(task, result) and not task.escalated:
                task.escalated = True
                if (model_role == ModelRole.WORKER
                        and self._mm.is_available(ModelRole.ORCHESTRATOR)):
                    log.info("Task %s escalated to orchestrator", task.task_id)
                    emit("escalation", from_role=model_role.value, to_role="orchestrator",
                         reason="repeated tool failures or the model asked to escalate")
                    model_role = ModelRole.ORCHESTRATOR
                    client = self._mm.client(model_role)

        if exchange is not None:
            exchange.extend(m for m in conversation[len(messages):]
                            if m.tool_calls or m.tool_call_id)
        final = (result.content or "") if result else ""
        if not final.strip():
            if task.tool_calls:
                final = (
                    f"(No final answer after {iterations} model calls and "
                    f"{len(task.tool_calls)} tool calls.)"
                )
            elif result is not None:
                final = "(The model returned an empty reply.)"
        task.complete(final)
        return final

    # ── Context budget ─────────────────────────────────────────────────────────

    def _context_length(self, role: ModelRole) -> int:
        try:
            if hasattr(self._mm, "context_length"):
                return int(self._mm.context_length(role))
            return int(self._mm.registry().get(role).context_length)
        except Exception:
            return 16384

    @staticmethod
    def _max_tokens(conversation: list[ChatMessage], ctx: int) -> int:
        """Leave the reply as much room as the window allows, up to 4096."""
        used = estimate_tokens(conversation)
        return max(1024, min(4096, int(ctx * 0.98 - used * 1.1)))

    @staticmethod
    def _fit_context(conversation: list[ChatMessage], ctx: int, last_prompt_tokens: int) -> None:
        """Clip old tool output when the conversation nears the context window.

        Ceiling = window minus 15% reserve (OpenCode's compaction trigger). The
        newest exchange is never clipped; older tool results are cut to head +
        tail first, more aggressively if still over.
        """
        ceiling = int(ctx * 0.85) - 1024
        est = max(estimate_tokens(conversation), last_prompt_tokens)
        if est < ceiling:
            return
        for keep_last, clip in ((2, 2000), (1, 800), (0, 300)):
            _prune_tool_outputs(conversation, keep_last=keep_last, clip=clip)
            if estimate_tokens(conversation) < ceiling:
                log.info("Context trimmed to ~%d tokens (window %d)", estimate_tokens(conversation), ctx)
                return
        log.warning("Context still ~%d tokens after trimming (window %d)", estimate_tokens(conversation), ctx)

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
        self, tool_calls: list[ToolCall], task: Task,
        *, allowed: set[str] | None = None, on_tool_call=None, on_tool_result=None,
    ) -> list[dict]:
        from silvia import config as cfg
        from silvia.tools.registry import ToolResult
        results = []
        for tc in tool_calls:
            log.info("Executing tool: %s(%s)", tc.name, str(tc.arguments)[:100])
            emit("tool_call", id=tc.id, name=tc.name, arguments=tc.arguments)
            if on_tool_call:
                await on_tool_call(tc.name, tc.arguments)
            if allowed is not None and tc.name not in allowed:
                # The schema list is only advice to the model; enforce it here too.
                tr = ToolResult(
                    tool_name=tc.name, success=False, output=None, invalid=True,
                    error=(f"{tc.name} is not available for this task. Available tools: "
                           f"{', '.join(sorted(allowed)) or 'none'}."),
                )
            else:
                tr = await self._tools.execute(tc.name, tc.arguments)
            emit("tool_result", id=tc.id, name=tc.name, ok=tr.success, text=tr.as_text(),
                 error=tr.error or "", duration_ms=round(tr.duration_ms or 0), invalid=tr.invalid)
            if on_tool_result:
                await on_tool_result(tc.name, tr.as_text(), tr.success)

            record = ToolCallRecord(
                tool_name=tc.name,
                arguments=tc.arguments,
                result=tr.output,
                success=tr.success,
                duration_ms=tr.duration_ms,
                error=tr.error,
                invalid=tr.invalid,
            )
            task.tool_calls.append(record)

            # Track file modifications
            if tc.name in ("write_file", "edit_file") and tr.success:
                path = tc.arguments.get("path", "")
                if path and path not in task.files_modified:
                    task.files_modified.append(path)

            # Bound what goes back to the model: head + tail, full text on disk.
            content = truncate_tool_output(tr.as_text(), cfg.TOOL_RESULT_CHAR_LIMIT, tc.name)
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


# ── Loop prompts (wording adapted from OpenCode's runner, MIT, (c) 2025 opencode) ──

EMPTY_REPLY_PROMPT = (
    "Your previous reply had no visible text and no tool call. Continue: either "
    "call a tool or give the user your answer."
)
OUTPUT_LIMIT_PROMPT = (
    "Your reply was cut off by the output limit. Continue exactly where you "
    "stopped, without repeating yourself or apologising. If you were writing a "
    "large file, write it in smaller pieces."
)
TRUNCATED_CALL_PROMPT = (
    "Error: this tool call was cut off by the output limit before its arguments "
    "were complete; it was not run. You were probably repeating yourself. Reissue "
    "it as a short call (e.g. `Format-List *` instead of listing properties)."
)
UNSTICK_TEMPERATURE = 0.7
LAST_STEP_PROMPT = (
    "This is your last step: tools are now disabled. Reply to the user with what "
    "you found or did, what is still unfinished, and what to do next."
)

# ── Helpers ───────────────────────────────────────────────────────────────────

_OVERFLOW_MARKERS = (
    "exceeds the available context size", "context length", "context size",
    "too many tokens", "prompt is too long", "maximum context", "context window",
)
_TRANSIENT_MARKERS = (
    "cannot reach", "connection refused", "connecterror", "503", "loading model",
    "timed out", "timeout", "server disconnected",
)


def classify_model_error(message: str) -> str:
    """overflow | transient | other — decides retry, shrink or fall back."""
    low = message.lower()
    if any(m in low for m in _OVERFLOW_MARKERS):
        return "overflow"
    if any(m in low for m in _TRANSIENT_MARKERS):
        return "transient"
    return "other"


def estimate_tokens(conversation: list[ChatMessage]) -> int:
    """~4 chars per token for prose, ~3.5 for tool I/O; plus per-message overhead."""
    total = 0.0
    for m in conversation:
        n = len(m.content or "")
        if m.tool_calls:
            n += sum(len(json.dumps(tc.arguments)) + len(tc.name) for tc in m.tool_calls)
        total += n / (3.5 if (m.tool_calls or m.tool_call_id) else 4.0) + 8
    return int(total)


def _head_tail(text: str, limit: int) -> tuple[str, int]:
    if len(text) <= limit:
        return text, 0
    head = int(limit * 0.6)
    tail = limit - head
    cut = len(text) - head - tail
    return text[:head] + f"\n\n... [{cut:,} characters cut] ...\n\n" + text[-tail:], cut


def truncate_tool_output(text: str, limit: int, tool_name: str = "tool") -> str:
    """Keep the start and the end (errors and summaries are usually last) and
    save the whole output to a file the model can page through with read_file."""
    if len(text) <= limit:
        return text
    from silvia import config as cfg
    path = None
    try:
        cfg.TOOL_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path = cfg.TOOL_OUTPUT_DIR / f"{tool_name}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}.txt"
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    except OSError:
        path = None
    clipped, cut = _head_tail(text, limit)
    where = (f" Full output ({len(text):,} chars) saved to {path}; use read_file with offset "
             "to see the rest, or grep it." if path else "")
    return f"{clipped}\n[Output truncated: {cut:,} of {len(text):,} characters not shown.{where}]"


def _prune_tool_outputs(conversation: list[ChatMessage], *, keep_last: int, clip: int) -> None:
    """Clip tool results older than the last ``keep_last`` assistant turns."""
    assistant_idx = [i for i, m in enumerate(conversation) if m.role.value == "assistant"]
    boundary = assistant_idx[-keep_last] if keep_last and len(assistant_idx) >= keep_last else len(conversation)
    if keep_last == 0:
        boundary = len(conversation)
    for i in range(boundary):
        m = conversation[i]
        if m.tool_call_id and len(m.content) > clip:
            short, _ = _head_tail(m.content, clip)
            # Replace rather than mutate: the caller may hold the same objects.
            conversation[i] = ChatMessage.tool_result(
                m.tool_call_id, short + "\n[tool output clipped to save context]", m.name or "")
