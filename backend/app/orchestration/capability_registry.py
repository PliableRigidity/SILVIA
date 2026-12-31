"""Single-source capability definitions with legacy execution adapters."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field


CapabilityExecutor = Callable[[Any, BaseModel], Awaitable[Any]]


class CapabilityExecutionResult(BaseModel):
    attempted: bool = True
    executor_returned: bool = False
    raw_result: Any = None
    response: Any = None
    error: str | None = None
    legacy_success_signal: bool | None = None
    verification_policy: str
    success_contract: str


@dataclass(frozen=True)
class Capability:
    name: str
    description: str
    input_model: type[BaseModel]
    executor: CapabilityExecutor
    verifier_policy: str
    renderer: str
    success_contract: str = "executor_returned_without_exception"
    result_type: str = "assistant_response"
    risk: str = "low"
    aliases: tuple[str, ...] = ()
    eligible_intents: tuple[str, ...] = ()
    hermes_eligible: bool = True
    planner_visible: bool = True
    trace_metadata: dict[str, Any] = field(default_factory=dict)
    # Phase 7: explicit verification policy. When empty it is derived from the
    # descriptive verifier_policy/risk by the verification module's classifier,
    # so every capability still resolves to exactly one declared policy.
    verification: str = ""

    def tool_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_model.model_json_schema(),
        }


class CapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[str, Capability] = {}
        self._aliases: dict[str, str] = {}

    def register(self, capability: Capability) -> None:
        if capability.name in self._capabilities:
            raise ValueError(f"Capability already registered: {capability.name}")
        collisions = [alias for alias in capability.aliases if alias in self._aliases]
        if collisions:
            raise ValueError(f"Capability aliases already registered: {collisions}")
        self._capabilities[capability.name] = capability
        self._aliases[capability.name] = capability.name
        for alias in capability.aliases:
            self._aliases[alias] = capability.name

    def resolve(self, name: str) -> Capability | None:
        canonical = self._aliases.get(name)
        return self._capabilities.get(canonical) if canonical else None

    def validate(self, name: str, arguments: dict[str, Any]) -> BaseModel:
        capability = self.resolve(name)
        if capability is None:
            raise KeyError(name)
        return capability.input_model.model_validate(arguments)

    async def execute(self, runtime: Any, name: str, arguments: dict[str, Any]) -> CapabilityExecutionResult:
        capability = self.resolve(name)
        if capability is None:
            raise KeyError(name)
        validated = capability.input_model.model_validate(arguments)
        try:
            raw = await capability.executor(runtime, validated)
            if isinstance(raw, CapabilityExecutionResult):
                return raw
            return CapabilityExecutionResult(
                executor_returned=True,
                raw_result=raw,
                response=raw,
                legacy_success_signal=getattr(runtime, "_last_tool_ok", None),
                verification_policy=capability.verifier_policy,
                success_contract=capability.success_contract,
            )
        except Exception as exc:
            return CapabilityExecutionResult(
                executor_returned=False,
                error=f"{type(exc).__name__}: {exc}",
                verification_policy=capability.verifier_policy,
                success_contract=capability.success_contract,
            )

    def planner_tools(self, intent: str | None = None) -> list[dict[str, Any]]:
        capabilities = self._capabilities.values()
        if intent:
            capabilities = [
                capability
                for capability in capabilities
                if not capability.eligible_intents or intent in capability.eligible_intents
            ]
        return [capability.tool_schema() for capability in capabilities if capability.planner_visible]

    def hermes_tools(self) -> list[dict[str, Any]]:
        return [
            capability.tool_schema()
            for capability in self._capabilities.values()
            if capability.hermes_eligible
        ]

    def verification_policy(self, name: str) -> str | None:
        capability = self.resolve(name)
        return capability.verifier_policy if capability else None

    def verification_requirement(self, name: str) -> str | None:
        """Phase 7: the declared verification policy (one of the four values).

        Returns the explicit ``verification`` field when set, otherwise derives it
        from the descriptive verifier policy and risk so that every registry-backed
        capability resolves to exactly one declared policy.
        """
        capability = self.resolve(name)
        if capability is None:
            return None
        if capability.verification:
            return capability.verification
        from backend.app.orchestration.verification import classify_requirement

        return classify_requirement(capability)

    def names(self) -> list[str]:
        return sorted(self._capabilities)


_registry = CapabilityRegistry()
from backend.app.orchestration.capabilities.desktop import specs as _desktop_specs

for _spec in _desktop_specs():
    _registry.register(_spec)

from backend.app.orchestration.capabilities.local_read import specs as _local_read_specs

for _spec in _local_read_specs():
    _registry.register(_spec)

from backend.app.orchestration.capabilities.infrastructure import specs as _infrastructure_specs

for _spec in _infrastructure_specs():
    _registry.register(_spec)

from backend.app.orchestration.capabilities.remote_services import specs as _remote_service_specs

for _spec in _remote_service_specs():
    _registry.register(_spec)

from backend.app.orchestration.capabilities.productivity import specs as _productivity_specs

for _spec in _productivity_specs():
    _registry.register(_spec)


def get_capability_registry() -> CapabilityRegistry:
    return _registry


def planner_capability_block() -> str:
    lines = ["Registered capabilities (authoritative schemas):"]
    for tool in _registry.planner_tools():
        lines.append(f"- {tool['name']}: {tool['description']} schema={tool['parameters']}")
    return "\n".join(lines)

