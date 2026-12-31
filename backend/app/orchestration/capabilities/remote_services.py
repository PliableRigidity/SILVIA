"""Dynamic registered-service query and execution bridge specifications."""
from __future__ import annotations

import time
from importlib import import_module
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.app.orchestration.capability_registry import Capability
from backend.app.services.capability_verification import CapabilityExecutionResult as VerificationResult


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListServicesArgs(StrictArgs):
    node: str = ""


class ExecuteCapabilityArgs(StrictArgs):
    capability: str = Field(min_length=1)
    node: str = ""
    args: dict[str, Any] = Field(default_factory=dict)


async def list_services(runtime, args: ListServicesArgs):
    node_name = args.node.strip()
    executor_type = import_module("backend.app.services.capability_executor").CapabilityExecutor
    result = await executor_type().list_node_services(node_name or None)
    result.setdefault("tool", "list_services")
    result.setdefault("node", node_name or None)
    result.setdefault("summary", "Service registry query returned no summary.")
    result.setdefault("data", None)
    result.setdefault("error", None)
    ok = result.get("ok")
    runtime._last_tool_ok = ok if isinstance(ok, bool) else False
    return runtime._node_response(
        f"Services — {node_name or 'All Nodes'}" if ok is not False else "Services Failed",
        runtime._render_services(result),
        result,
    )


async def execute_registered_capability(runtime, args: ExecuteCapabilityArgs):
    capability = args.capability.strip()
    node_name = args.node.strip()

    service_registry = import_module("backend.app.services.service_registry").ServiceRegistry()
    matches = service_registry.find_capability(capability, node_name=node_name or None)
    if matches:
        first = matches[0]
        if first.capability_confirmation or first.capability_risk in ("high", "critical"):
            runtime._pending_command = {
                "_capability": capability,
                "node": node_name,
                "args": args.args,
            }
            runtime._last_tool_ok = False
            return runtime._simple_response(
                "Confirm Action",
                f"Execute '{capability}' on {first.node_name}? Reply 'yes' to confirm.",
            )

    executor_type = import_module("backend.app.services.capability_executor").CapabilityExecutor
    result = await executor_type().execute(
        capability,
        args=args.args,
        node_name=node_name or None,
        _intent=getattr(runtime, "_current_intent", ""),
    )
    result.setdefault("tool", "execute_capability")
    result.setdefault("node", node_name or None)
    result.setdefault("summary", "Service execution returned no summary.")
    result.setdefault("data", None)
    result.setdefault("error", None)
    ok = result.get("ok")
    if not isinstance(ok, bool):
        result = {
            **result,
            "ok": False,
            "error": result.get("error") or "Executor result did not include an explicit boolean 'ok' field.",
            "summary": result.get("summary") or "Service execution returned an unconfirmed result.",
        }
        ok = False
    runtime._last_tool_ok = ok
    runtime._verification.record_result(VerificationResult(
        success=ok,
        executed=True,
        source=(result.get("data") or {}).get("transport", "capability_executor"),
        raw_output=result.get("summary", ""),
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        node=node_name or result.get("node", ""),
        capability=capability,
        tool="execute_capability",
        error=result.get("error", "") if not ok else "",
    ))
    return runtime._node_response(
        "Capability" if ok else "Capability Failed",
        runtime._render_capability_result(result),
        result,
    )


def specs() -> list[Capability]:
    return [
        Capability(
            "list_services",
            "List registered services and enabled capabilities, optionally for one node.",
            ListServicesArgs,
            list_services,
            "read_only_service_registry_result",
            "node_response",
            "explicit_boolean_ok_required; registry_snapshot_only",
            eligible_intents=("infrastructure",),
        ),
        Capability(
            "execute_registered_service_capability",
            "Resolve and execute a dynamically registered service capability on an optional node.",
            ExecuteCapabilityArgs,
            execute_registered_capability,
            "transport_result_only; remote_effect_not_independently_verified",
            "node_response",
            "explicit_boolean_ok_required; missing_ok_is_failure; confirmation_preserved_for_high_risk",
            risk="dynamic_registry",
            aliases=("execute_capability",),
            eligible_intents=("infrastructure",),
        ),
    ]
