"""Inference abstraction layer — engine-agnostic model access."""
from .base import InferenceClient, ChatMessage, ChatRole, ToolCall, ToolResult, CompletionResult, ModelInfo
from .llamacpp import LlamaCppClient
from .polystrata import PolyStrataClient
from .model_registry import ModelRegistry, ModelSpec, ModelRole, InferenceBackend
from .model_manager import ModelManager, get_model_manager

__all__ = [
    "InferenceClient", "ChatMessage", "ChatRole", "ToolCall", "ToolResult",
    "CompletionResult", "ModelInfo",
    "LlamaCppClient", "PolyStrataClient",
    "ModelRegistry", "ModelSpec", "ModelRole", "InferenceBackend",
    "ModelManager", "get_model_manager",
]
