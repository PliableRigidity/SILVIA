from backend.app.models.assistant import AssistantRequest, AssistantResponse, ModeSelection
from backend.app.services.action_service import ActionService
from backend.app.services.brain63_service import Brain63Service
from backend.app.services.conversation_service import ConversationService
from backend.app.services.decision_service import DecisionService
from backend.app.services.device_manager import DeviceManager
from backend.app.services.event_service import EventService
from backend.app.services.maps_service import MapsService
from backend.app.services.system_control_service import SystemControlService
from backend.app.services.mission_service import MissionService
from backend.app.services.semantic_memory_service import SemanticMemoryService
from backend.app.services.voice_service import VoiceService
from backend.app.orchestration.execution_engine import ExecutionEngine
from backend.app.services.web_service import WebIntelligenceService
from backend.app.services.world_events_service import WorldEventsService
from backend.memory.memory_service import MemoryService
from backend.config import BRAIN63_VAULT_PATH
from backend.app.orchestration.tracing import record_trace, trace_store
from backend.app.orchestration.task_context import reset_current_task, set_current_task
from backend.app.orchestration.task_interpreter import interpret_request


class AssistantPlatformRouter:
    def __init__(self) -> None:
        self.mode_selection = ModeSelection(active_mode="conversation", reason="Default startup mode")
        self.event_service = EventService()
        self.web_service = WebIntelligenceService()
        self.action_service = ActionService()
        self.system_control_service = SystemControlService()
        self.maps_service = MapsService()
        self.voice_service = VoiceService()
        self.memory_service = MemoryService()
        self.semantic_memory_service = SemanticMemoryService()
        self.brain63_service = Brain63Service(vault_path=BRAIN63_VAULT_PATH)
        self.conversation_service = ConversationService(
            web_service=self.web_service,
            action_service=self.action_service,
            system_control_service=self.system_control_service,
            maps_service=self.maps_service,
            memory_service=self.memory_service,
            event_service=self.event_service,
            semantic_memory_service=self.semantic_memory_service,
            brain63_service=self.brain63_service,
        )
        self.execution_engine = ExecutionEngine(conversation_service=self.conversation_service)
        self.conversation_service.execution_engine = self.execution_engine
        self.decision_service = DecisionService()
        self.device_manager = DeviceManager()
        self.world_events_service = WorldEventsService()
        self.mission_service = MissionService()

    async def orchestrate(self, request: AssistantRequest) -> AssistantResponse:
        """Authoritative orchestration entry point for every chat transport."""
        task = interpret_request(request, trace_id=trace_store.current_id())
        task_token = set_current_task(task)
        record_trace("task.interpreted", task=task.model_dump(mode="json"))
        try:
            mode = self._resolve_mode(request)
            record_trace(
                "mode.selected",
                mode=mode,
                reason=self.mode_selection.reason,
            )
            if mode == "decision":
                response = await self.decision_service.handle(request)
                # Persist decision exchanges too
                self.memory_service.save_turn(
                    request.session_id, request.query, response.answer, "decision"
                )
                return response
            return await self.conversation_service.handle(request)
        finally:
            reset_current_task(task_token)

    async def handle(self, request: AssistantRequest) -> AssistantResponse:
        """Backward-compatible alias for non-HTTP callers."""
        return await self.orchestrate(request)

    def _resolve_mode(self, request: AssistantRequest) -> str:
        if request.mode in {"conversation", "decision"}:
            self.mode_selection = ModeSelection(
                active_mode=request.mode,
                reason="Explicit mode requested by client",
            )
            return request.mode

        lowered = request.query.lower()
        if request.metadata.get("use_web") is True or any(
            keyword in lowered for keyword in ("latest", "current", "today", "news", "search", "web", "docs")
        ):
            self.mode_selection = ModeSelection(
                active_mode="conversation",
                reason="Auto-routed to conversation mode with live web intelligence",
            )
            return "conversation"

        decision_keywords = ("should", "decide", "compare", "best", "tradeoff", "pros", "cons", "evaluate")
        if any(keyword in lowered for keyword in decision_keywords):
            self.mode_selection = ModeSelection(
                active_mode="decision",
                reason="Auto-routed to decision mode based on deliberation keywords",
            )
            return "decision"

        self.mode_selection = ModeSelection(
            active_mode="conversation",
            reason="Auto-routed to conversation mode for direct assistance",
        )
        return "conversation"

    def set_mode(self, mode: str) -> ModeSelection:
        self.mode_selection = ModeSelection(
            active_mode=mode,
            reason="Mode updated by client request",
        )
        self.event_service.emit_nowait("Mode changed", f"Assistant mode switched to {mode}.")
        return self.mode_selection

    def get_mode(self) -> ModeSelection:
        return self.mode_selection
