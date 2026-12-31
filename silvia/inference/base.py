"""Base abstractions for all inference engines."""
from __future__ import annotations

import abc
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Optional


class ChatRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class ChatMessage:
    role: ChatRole
    content: str
    tool_calls: list["ToolCall"] = field(default_factory=list)
    tool_call_id: Optional[str] = None
    name: Optional[str] = None

    def to_openai(self) -> dict[str, Any]:
        d: dict[str, Any] = {"role": self.role.value, "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = [tc.to_openai() for tc in self.tool_calls]
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        if self.name:
            d["name"] = self.name
        return d

    @classmethod
    def system(cls, content: str) -> "ChatMessage":
        return cls(role=ChatRole.SYSTEM, content=content)

    @classmethod
    def user(cls, content: str) -> "ChatMessage":
        return cls(role=ChatRole.USER, content=content)

    @classmethod
    def assistant(cls, content: str, tool_calls: list["ToolCall"] | None = None) -> "ChatMessage":
        return cls(role=ChatRole.ASSISTANT, content=content, tool_calls=tool_calls or [])

    @classmethod
    def tool_result(cls, tool_call_id: str, content: str, name: str = "") -> "ChatMessage":
        return cls(role=ChatRole.TOOL, content=content, tool_call_id=tool_call_id, name=name)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]

    def to_openai(self) -> dict[str, Any]:
        import json
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": json.dumps(self.arguments)},
        }


@dataclass
class ToolResult:
    tool_call_id: str
    content: str
    is_error: bool = False


@dataclass
class CompletionResult:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    latency_ms: float = 0.0
    ttft_ms: float = 0.0

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


@dataclass
class ModelInfo:
    id: str
    name: str
    context_length: int = 0
    supports_tools: bool = True
    supports_streaming: bool = True


TokenCallback = Any  # (text: str, reasoning: bool) -> None


async def stream_completion(client, payload: dict[str, Any], on_token: TokenCallback,
                            *, engine: str, base: str) -> CompletionResult:
    """POST an OpenAI-style chat request with ``stream: true`` and assemble the
    same CompletionResult a non-streaming call returns, calling
    ``on_token(text, reasoning)`` for each piece of text as it arrives.

    Tool calls arrive as fragments keyed by ``index`` (name first, then the
    JSON arguments in pieces) and are joined before parsing, so a streamed
    reply and a non-streamed one give the harness identical results.
    Errors are raised with the same messages as the non-streaming path, so the
    harness's retry and fallback logic is unchanged.
    """
    import json
    import uuid

    import httpx

    payload = dict(payload, stream=True, stream_options={"include_usage": True})
    t0 = time.monotonic()
    ttft = 0.0
    content: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    finish = "stop"
    usage: dict[str, Any] = {}
    timings: dict[str, Any] = {}
    model = ""
    try:
        async with client.stream("POST", "/chat/completions", json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"{engine} returned {resp.status_code}: {body[:300]}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    d = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                model = d.get("model") or model
                usage = d.get("usage") or usage
                timings = d.get("timings") or timings
                for choice in d.get("choices") or []:
                    delta = choice.get("delta") or {}
                    for key, is_reasoning in (("reasoning_content", True), ("content", False)):
                        text = delta.get(key)
                        if text:
                            if not ttft:
                                ttft = (time.monotonic() - t0) * 1000
                            if not is_reasoning:
                                content.append(text)
                            on_token(text, is_reasoning)
                    for frag in delta.get("tool_calls") or []:
                        slot = calls.setdefault(int(frag.get("index", len(calls))),
                                                {"id": "", "name": "", "args": []})
                        slot["id"] = frag.get("id") or slot["id"]
                        fn = frag.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        if fn.get("arguments"):
                            slot["args"].append(fn["arguments"])
                    if choice.get("finish_reason"):
                        finish = choice["finish_reason"]
    except (httpx.ConnectError, httpx.TimeoutException) as e:
        raise RuntimeError(f"Cannot reach {engine} at {base}: {e}") from e

    tool_calls: list[ToolCall] = []
    for _, slot in sorted(calls.items()):
        raw = "".join(slot["args"]) or "{}"
        try:
            args = json.loads(raw)
        except json.JSONDecodeError:
            args = {"_raw": raw}
        tool_calls.append(ToolCall(id=slot["id"] or str(uuid.uuid4()), name=slot["name"], arguments=args))
    prompt = usage.get("prompt_tokens") or (
        (timings.get("prompt_n") or 0) + (timings.get("cache_n") or 0))
    return CompletionResult(
        content="".join(content),
        tool_calls=tool_calls,
        finish_reason=finish,
        prompt_tokens=int(prompt or 0),
        completion_tokens=int(usage.get("completion_tokens") or timings.get("predicted_n") or 0),
        model=model,
        latency_ms=(time.monotonic() - t0) * 1000,
        ttft_ms=ttft,
    )


class InferenceClient(abc.ABC):
    """Engine-agnostic inference client interface."""

    @abc.abstractmethod
    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
        max_tokens: int = 4096,
        stream: bool = False,
        on_token: TokenCallback | None = None,
    ) -> CompletionResult:
        """One model reply. With ``on_token`` the reply is streamed and each
        piece of text is passed to it as it arrives; the result is the same."""
        ...

    @abc.abstractmethod
    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        ...

    @abc.abstractmethod
    async def health_check(self) -> bool:
        ...

    @abc.abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        ...

    async def close(self) -> None:
        pass
