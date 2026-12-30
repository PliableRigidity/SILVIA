"""Static model definitions — the registry of known models and their properties."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ModelRole(str, Enum):
    ORCHESTRATOR = "orchestrator"
    WORKER = "worker"
    ROUTER = "router"


class InferenceBackend(str, Enum):
    POLYSTRATA = "polystrata"
    LLAMACPP = "llamacpp"
    OLLAMA = "ollama"


@dataclass
class ModelSpec:
    id: str
    role: ModelRole
    backend: InferenceBackend
    base_url: str
    display_name: str = ""
    context_length: int = 16384
    supports_tools: bool = True
    supports_streaming: bool = True
    # GPU layers: 0 = CPU-only, -1 = auto/all
    gpu_layers: int = -1
    model_path: str = ""
    hf_repo: str = ""
    hf_quant: str = ""
    extra_args: list[str] = field(default_factory=list)


def build_default_registry() -> dict[str, ModelSpec]:
    """Build the default model registry from config."""
    from silvia import config as cfg
    return {
        ModelRole.ORCHESTRATOR: ModelSpec(
            id=cfg.MODEL_ORCHESTRATOR,
            role=ModelRole.ORCHESTRATOR,
            backend=InferenceBackend.POLYSTRATA,
            base_url=cfg.POLYSTRATA_BASE_URL,
            display_name="Ornith 1.5 35B-A3B (APEX-I-COMPACT)",
            context_length=131072,
            supports_tools=True,
            gpu_layers=-1,
            model_path=str(
                __import__("pathlib").Path(cfg.POLYSTRATA_DATA) /
                "models" / "ornith-APEX-I-COMPACT" /
                "Ornith-1.5-35B-A3B-APEX-MTP-I-Compact.gguf"
            ),
        ),
        ModelRole.WORKER: ModelSpec(
            id=cfg.MODEL_WORKER,
            role=ModelRole.WORKER,
            backend=InferenceBackend.LLAMACPP,
            base_url=cfg.LLAMACPP_WORKER_URL,
            display_name="LFM2.5-8B-A1B (Q4_K_M)",
            context_length=cfg.CTX_WORKER,
            supports_tools=True,
            gpu_layers=cfg.GPU_LAYERS_WORKER,
            hf_repo="LiquidAI/LFM2.5-8B-A1B-GGUF",
            hf_quant="Q4_K_M",
            model_path=cfg.LFM_WORKER_PATH,
        ),
        ModelRole.ROUTER: ModelSpec(
            id=cfg.MODEL_ROUTER,
            role=ModelRole.ROUTER,
            backend=InferenceBackend.LLAMACPP,
            base_url=cfg.LLAMACPP_ROUTER_URL,
            display_name="LFM2.5-350M (Q8_0)",
            context_length=cfg.CTX_ROUTER,
            supports_tools=False,
            gpu_layers=cfg.GPU_LAYERS_ROUTER,
            hf_repo="LiquidAI/LFM2.5-350M-GGUF",
            hf_quant="Q8_0",
            model_path=cfg.LFM_ROUTER_PATH,
        ),
    }


class ModelRegistry:
    def __init__(self, specs: dict[ModelRole, ModelSpec] | None = None):
        self._specs: dict[ModelRole, ModelSpec] = specs or build_default_registry()

    def get(self, role: ModelRole) -> ModelSpec:
        return self._specs[role]

    def all(self) -> list[ModelSpec]:
        return list(self._specs.values())

    def update(self, role: ModelRole, spec: ModelSpec) -> None:
        self._specs[role] = spec
