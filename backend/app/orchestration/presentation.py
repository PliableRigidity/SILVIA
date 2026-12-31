"""Transport presentation for completed orchestration responses.

Presentation is intentionally unable to route, plan, or execute.  Both chat
transports receive the same completed AssistantResponse from the authoritative
platform orchestrator and differ only in serialization.
"""
from __future__ import annotations

import json

from backend.app.models.assistant import AssistantResponse


def as_sse_full(response: AssistantResponse, trace_id: str) -> str:
    """Serialize a completed response using the existing SSE `full` event."""
    response.payload = dict(response.payload)
    response.payload["trace_id"] = trace_id
    event = {
        "type": "full",
        "trace_id": trace_id,
        "response": response.model_dump(),
    }
    return f"data: {json.dumps(event)}\n\n"

