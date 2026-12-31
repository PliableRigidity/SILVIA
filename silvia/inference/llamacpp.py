"""llama.cpp HTTP client — talks to llama serve's OpenAI-compatible API."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator

import httpx

from .base import (
    InferenceClient, ChatMessage, CompletionResult, ModelInfo, ToolCall
)


class LlamaCppClient(InferenceClient):
    """Client for llama.exe serve (OpenAI-compatible endpoints).

    The llama.exe Windows build runs ``serve`` / ``service`` in *router mode*:
    one server lists every cached model and loads them on demand, so each
    request must name its model ("model name is missing from the request" →
    HTTP 400 otherwise). ``model`` is that name, e.g.
    ``LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M``.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8081/v1",
        timeout: int = 120,
        model: str = "",
    ):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._model = model
        self._client: httpx.AsyncClient | None = None

    def _payload(self, messages: list[ChatMessage], temperature: float,
                 max_tokens: int, stream: bool,
                 tools: list[dict[str, Any]] | None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "messages": [m.to_openai() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if self._model:
            payload["model"] = self._model
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    async def server_context_length(self) -> int | None:
        """Tokens one request may use on the running server (llama.cpp /props).

        In router mode the context is per model and per slot: the same model
        can run with 16384 or 4096 depending on how the service was started,
        so the configured CTX_WORKER is only an upper bound. None if unknown
        (older server, model not loaded yet).
        """
        root = self._base[:-3] if self._base.endswith("/v1") else self._base
        params = {"model": self._model} if self._model else None
        try:
            async with httpx.AsyncClient(timeout=3.0) as c:
                r = await c.get(f"{root}/props", params=params)
            if r.status_code != 200:
                return None
            n = (r.json().get("default_generation_settings") or {}).get("n_ctx")
            return int(n) if n else None
        except Exception:
            return None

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
        max_tokens: int = 4096,
        stream: bool = False,
        on_token=None,
    ) -> CompletionResult:
        payload = self._payload(messages, temperature, max_tokens, False, tools)
        if on_token is not None:
            from .base import stream_completion
            return await stream_completion(self._get_client(), payload, on_token,
                                           engine="llama.cpp", base=self._base)

        t0 = time.monotonic()
        client = self._get_client()
        try:
            resp = await client.post("/chat/completions", json=payload)
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise RuntimeError(f"llama.cpp returned {e.response.status_code}: {e.response.text[:300]}") from e
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise RuntimeError(f"Cannot reach llama.cpp at {self._base}: {e}") from e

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
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        payload = self._payload(messages, temperature, max_tokens, True, tools)

        client = self._get_client()
        try:
            async with client.stream("POST", "/chat/completions", json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "replace")
                    raise RuntimeError(f"llama.cpp returned {resp.status_code}: {body[:300]}")
                ttft_set = False
                t0 = time.monotonic()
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
                        if not ttft_set:
                            ttft_set = True
                        yield text
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise RuntimeError(f"Cannot reach llama.cpp at {self._base}: {e}") from e

    async def health_check(self) -> bool:
        client = self._get_client()
        try:
            resp = await client.get("/models", timeout=5.0)
            if resp.status_code != 200:
                return False
            if not self._model:
                return True
            entries = resp.json().get("data", [])
            # Router mode lists every cached model (with a "status" field); the
            # server is only useful to us if our model is among them. A plain
            # single-model llama-server lists just its own alias — accept it.
            if not any("status" in m for m in entries):
                return True
            return any(
                self._model == m.get("id") or self._model in (m.get("aliases") or [])
                for m in entries
            )
        except Exception:
            return False

    async def list_models(self) -> list[ModelInfo]:
        client = self._get_client()
        try:
            resp = await client.get("/models", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
            return [
                ModelInfo(id=m["id"], name=m.get("id", ""), context_length=m.get("context_length", 0))
                for m in data.get("data", [])
            ]
        except Exception:
            return []

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
