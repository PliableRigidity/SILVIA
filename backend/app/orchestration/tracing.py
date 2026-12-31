"""Request-scoped orchestration traces.

This module is deliberately observational.  It records the choices made by the
legacy orchestration stack without participating in those choices.
"""
from __future__ import annotations

from collections import deque
from contextvars import ContextVar, Token
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4

from backend.app.models.assistant import AssistantRequest, AssistantResponse


_current_trace_id: ContextVar[str | None] = ContextVar(
    "silvia_orchestration_trace_id", default=None
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe(value: Any) -> Any:
    """Convert trace fields to stable JSON-compatible values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return _safe(value.model_dump())
    return repr(value)


class OrchestrationTraceStore:
    """Thread-safe, bounded trace store intended for diagnostics and tests."""

    def __init__(self, max_traces: int = 200) -> None:
        self._max_traces = max_traces
        self._order: deque[str] = deque()
        self._traces: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    def start(self, request: AssistantRequest, transport: str) -> tuple[str, Token]:
        trace_id = uuid4().hex
        trace = {
            "trace_id": trace_id,
            "status": "running",
            "transport": transport,
            "session_id": request.session_id,
            "raw_input": request.query,
            "normalized_input": None,
            "route": None,
            "winning_handler": None,
            "selected_tools": [],
            "execution_outcomes": [],
            "verification": [],
            "fallbacks": [],
            "final_provenance": None,
            "started_at": _now(),
            "completed_at": None,
            "events": [],
        }
        with self._lock:
            while len(self._order) >= self._max_traces:
                expired = self._order.popleft()
                self._traces.pop(expired, None)
            self._order.append(trace_id)
            self._traces[trace_id] = trace
        token = _current_trace_id.set(trace_id)
        self.record("request.received", transport=transport, mode=request.mode)
        return trace_id, token

    def reset(self, token: Token) -> None:
        _current_trace_id.reset(token)

    def record(self, stage: str, *, status: str = "observed", **data: Any) -> None:
        trace_id = _current_trace_id.get()
        if trace_id is None:
            return
        event = {
            "sequence": 0,
            "timestamp": _now(),
            "stage": stage,
            "status": status,
            "data": _safe(data),
        }
        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None:
                return
            event["sequence"] = len(trace["events"]) + 1
            trace["events"].append(event)
            if stage == "input.normalized":
                trace["normalized_input"] = data.get("normalized_input")
            elif stage == "route.classified":
                trace["route"] = _safe(data)
            elif stage == "handler.won":
                trace["winning_handler"] = data.get("handler")
            elif stage == "tool.selected":
                trace["selected_tools"].append(_safe(data))
            elif stage == "tool.completed":
                trace["execution_outcomes"].append(_safe({"status": status, **data}))
            elif stage.startswith("verification."):
                trace["verification"].append(
                    _safe({"stage": stage, "status": status, **data})
                )
            elif stage == "fallback.transition":
                trace["fallbacks"].append(_safe(data))

    def complete(
        self,
        *,
        provenance: str,
        response: AssistantResponse | None = None,
        status: str = "completed",
        error: str | None = None,
    ) -> None:
        trace_id = _current_trace_id.get()
        if trace_id is None:
            return
        if response is not None:
            response.payload = dict(response.payload)
            response.payload["trace_id"] = trace_id
            with self._lock:
                trace = self._traces.get(trace_id)
                needs_handler = trace is not None and trace["winning_handler"] is None
            if needs_handler:
                self.record(
                    "handler.won",
                    handler=response.title or "conversation",
                    reasoning=response.reasoning,
                )
        self.record(
            "response.finalized",
            status=status,
            provenance=provenance,
            title=response.title if response else None,
            error=error,
        )
        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is not None:
                trace["status"] = status
                trace["final_provenance"] = provenance
                trace["completed_at"] = _now()

    def current_id(self) -> str | None:
        return _current_trace_id.get()

    def get(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            trace = self._traces.get(trace_id)
            return deepcopy(trace) if trace is not None else None

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            ids = list(self._order)[-max(0, min(limit, self._max_traces)) :]
            return [deepcopy(self._traces[trace_id]) for trace_id in reversed(ids)]

    def clear(self) -> None:
        """Test helper; production callers should rely on bounded eviction."""
        with self._lock:
            self._order.clear()
            self._traces.clear()


trace_store = OrchestrationTraceStore()


def record_trace(stage: str, *, status: str = "observed", **data: Any) -> None:
    trace_store.record(stage, status=status, **data)

