"""PolyStrata HTTP client — OpenAI-compatible + Anthropic-compatible endpoints."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator

import httpx

from .base import (
    InferenceClient, ChatMessage, CompletionResult, ModelInfo, ToolCall
)


class PolyStrataClient(InferenceClient):
    """Client for PolyStrata's server.py (OpenAI-compatible /v1/* endpoints)."""

    def __init__(self, base_url: str = "http://127.0.0.1:8080/v1", timeout: int = 180):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base,
                timeout=httpx.Timeout(connect=5.0, read=self._timeout, write=10.0, pool=5.0),
            )
        return self._client

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
        max_tokens: int = 8192,
        stream: bool = False,
        on_token=None,
    ) -> CompletionResult:
        payload: dict[str, Any] = {
            "messages": [m.to_openai() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if on_token is not None:
            from .base import stream_completion
            return await stream_completion(self._get_client(), payload, on_token,
                                           engine="PolyStrata", base=self._base)

        t0 = time.monotonic()
        client = self._get_client()
        try:
            resp = await client.post("/chat/completions", json=payload)
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise RuntimeError(f"PolyStrata returned {e.response.status_code}: {e.response.text[:300]}") from e
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise RuntimeError(f"Cannot reach PolyStrata at {self._base}: {e}") from e

        latency = (time.monotonic() - t0) * 1000
        data = resp.json()
        choice = data["choices"][0]
        msg = choice["message"]
        content = msg.get("content") or ""

        tool_calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc["function"]
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_raw": args}
            tool_calls.append(ToolCall(id=tc.get("id", str(uuid.uuid4())), name=fn["name"], arguments=args))

        usage = data.get("usage", {})
        return CompletionResult(
            content=content,
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason", "stop"),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            model=data.get("model", ""),
            latency_ms=latency,
        )

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
        max_tokens: int = 8192,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "messages": [m.to_openai() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        client = self._get_client()
        try:
            async with client.stream("POST", "/chat/completions", json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "replace")
                    raise RuntimeError(f"PolyStrata returned {resp.status_code}: {body[:300]}")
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
                    delta = d["choices"][0].get("delta", {})
                    text = delta.get("content") or ""
                    if text:
                        yield text
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise RuntimeError(f"Cannot reach PolyStrata at {self._base}: {e}") from e

    async def health_check(self) -> bool:
        """Online once a model is loaded.

        The base URL ends in /v1, where PolyStrata serves /models but not
        /health (that lives at the server root) — so ask /v1/models first and
        fall back to the root /health.
        """
        client = self._get_client()
        try:
            resp = await client.get("/models", timeout=5.0)
            if resp.status_code == 200:
                entries = resp.json().get("data", [])
                statuses = [(m.get("status") or {}).get("value") for m in entries]
                # Older builds report no status; treat a listed model as ready.
                return bool(entries) and any(st in (None, "loaded") for st in statuses)
        except Exception:
            pass
        root = self._base[: -len("/v1")] if self._base.endswith("/v1") else self._base
        try:
            resp = await client.get(f"{root}/health", timeout=5.0)
            return resp.status_code == 200 and resp.json().get("loaded", True) is not False
        except Exception:
            return False

    async def list_models(self) -> list[ModelInfo]:
        client = self._get_client()
        try:
            resp = await client.get("/models", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
            return [
                ModelInfo(id=m["id"], name=m.get("id", ""), context_length=m.get("context_length", 131072))
                for m in data.get("data", [])
            ]
        except Exception:
            return []

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
