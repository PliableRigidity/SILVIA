"""Runtime model availability — health checks and lazy client creation."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from .base import InferenceClient
from .llamacpp import LlamaCppClient
from .polystrata import PolyStrataClient
from .model_registry import ModelRegistry, ModelRole, InferenceBackend

log = logging.getLogger(__name__)

_instance: Optional["ModelManager"] = None


def get_model_manager() -> "ModelManager":
    global _instance
    if _instance is None:
        _instance = ModelManager()
    return _instance


class ModelManager:
    """Manages live inference clients and their availability."""

    def __init__(self, registry: ModelRegistry | None = None):
        self._registry = registry or ModelRegistry()
        self._clients: dict[ModelRole, InferenceClient] = {}
        self._available: dict[ModelRole, bool] = {}
        self._server_ctx: dict[ModelRole, int] = {}
        self._checked: bool = False

    def _make_client(self, role: ModelRole) -> InferenceClient:
        spec = self._registry.get(role)
        if spec.backend == InferenceBackend.POLYSTRATA:
            return PolyStrataClient(base_url=spec.base_url)
        elif spec.backend in (InferenceBackend.LLAMACPP,):
            return LlamaCppClient(base_url=spec.base_url, model=spec.id)
        else:
            raise ValueError(f"Unknown backend {spec.backend}")

    def client(self, role: ModelRole) -> InferenceClient:
        if role not in self._clients:
            self._clients[role] = self._make_client(role)
        return self._clients[role]

    async def check_availability(self, role: ModelRole) -> bool:
        try:
            c = self.client(role)
            ok = await asyncio.wait_for(c.health_check(), timeout=5.0)
            self._available[role] = ok
            if ok and hasattr(c, "server_context_length"):
                n = await c.server_context_length()
                if n:
                    self._server_ctx[role] = n
            return ok
        except Exception:
            self._available[role] = False
            return False

    async def check_all(self) -> dict[ModelRole, bool]:
        results = await asyncio.gather(
            *[self.check_availability(r) for r in ModelRole],
            return_exceptions=True,
        )
        for role, result in zip(ModelRole, results):
            if isinstance(result, Exception):
                self._available[role] = False
            # else already set in check_availability
        self._checked = True
        return dict(self._available)

    def context_length(self, role: ModelRole) -> int:
        """Usable context: the configured size, capped by what the server reports."""
        configured = self._registry.get(role).context_length
        server = self._server_ctx.get(role)
        return min(configured, server) if server else configured

    def is_available(self, role: ModelRole) -> bool:
        return self._available.get(role, False)

    def best_available_client(self) -> tuple[InferenceClient, ModelRole]:
        """Return best available client in priority order: orchestrator > worker."""
        for role in [ModelRole.ORCHESTRATOR, ModelRole.WORKER]:
            if self._available.get(role):
                return self.client(role), role
        # Fallback: return worker client even if not confirmed available
        return self.client(ModelRole.WORKER), ModelRole.WORKER

    def registry(self) -> ModelRegistry:
        return self._registry

    async def close_all(self) -> None:
        for c in self._clients.values():
            try:
                await c.close()
            except Exception:
                pass
        self._clients.clear()
