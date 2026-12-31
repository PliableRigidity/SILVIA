from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from backend.app.api.deps import get_router
from backend.app.models.assistant import AssistantRequest, AssistantResponse
from backend.app.orchestration.assistant_router import AssistantPlatformRouter
from backend.app.orchestration.tracing import trace_store
from backend.app.orchestration.presentation import as_sse_full


router = APIRouter(tags=["assistant"])


@router.post("/chat", response_model=AssistantResponse)
async def chat(
    request: AssistantRequest,
    platform_router: AssistantPlatformRouter = Depends(get_router),
) -> AssistantResponse:
    trace_id, token = trace_store.start(request, "chat")
    try:
        response = await platform_router.orchestrate(request)
        trace_store.complete(provenance="orchestration.response", response=response)
        await platform_router.event_service.emit(
            "Chat response",
            f"Handled query in {response.mode} mode. Trace={trace_id}",
        )
        return response
    except Exception as exc:
        trace_store.complete(
            provenance="chat.exception",
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        raise
    finally:
        trace_store.reset(token)


@router.post("/chat/stream")
async def chat_stream(
    request: AssistantRequest,
    platform_router: AssistantPlatformRouter = Depends(get_router),
) -> StreamingResponse:
    async def generate():
        trace_id, token = trace_store.start(request, "chat_stream")
        try:
            response = await platform_router.orchestrate(request)
            trace_store.complete(provenance="orchestration.response", response=response)
            yield as_sse_full(response, trace_id)
            await platform_router.event_service.emit(
                "Chat response", f"Handled streaming conversation. Trace={trace_id}"
            )
        except Exception as exc:
            trace_store.complete(
                provenance="chat_stream.exception",
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
            )
            raise
        finally:
            trace_store.reset(token)

    return StreamingResponse(generate(), media_type="text/event-stream")
