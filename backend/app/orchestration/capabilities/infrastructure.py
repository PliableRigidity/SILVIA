"""Node inspection and SSH-terminal capability specifications."""
from __future__ import annotations

import asyncio
from importlib import import_module

from pydantic import BaseModel, ConfigDict, Field

from backend.app.orchestration.capability_registry import Capability
from backend.app.orchestration.entity_resolver import get_entity_resolver
from backend.app.orchestration.task_models import EntityType


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyArgs(StrictArgs):
    pass


class NodeArgs(StrictArgs):
    node: str = Field(min_length=1)


class SshArgs(NodeArgs):
    username: str = ""


def _canonical_node(name: str):
    return get_entity_resolver().resolve(name, EntityType.NODE)


async def _node_tool(runtime, args, *, function: str, title: str, renderer: str):
    entity = _canonical_node(args.node)
    if entity.ambiguity:
        runtime._last_tool_ok = False
        choices = ", ".join(candidate.name for candidate in entity.candidates) or "no registered candidates"
        return runtime._simple_response("Ambiguous Node", f"'{args.node}' is ambiguous: {choices}.")
    tool = getattr(import_module("backend.app.tools.node_tool"), function)
    result = await asyncio.to_thread(tool, entity.name)
    runtime._last_tool_ok = bool(result.get("ok"))
    answer = getattr(runtime, renderer)(result)
    return runtime._node_response(title, answer, result)


async def list_nodes(runtime, _args):
    tool = import_module("backend.app.tools.node_tool").list_nodes_status
    result = await asyncio.to_thread(tool)
    runtime._last_tool_ok = bool(result.get("ok", True))
    return runtime._node_response("Node List", runtime._render_node_list(result), result)


async def node_info(runtime, args):
    return await _node_tool(runtime, args, function="get_node_info", title="Node Info", renderer="_render_node_info")


async def node_ip(runtime, args):
    return await _node_tool(runtime, args, function="resolve_node_ip", title="Node Lookup", renderer="_render_node_ip")


async def node_telemetry(runtime, args):
    if args.node.lower() == "all":
        tool = import_module("backend.app.tools.node_tool").get_node_telemetry
        result = await asyncio.to_thread(tool, "all")
        runtime._last_tool_ok = bool(result.get("ok"))
        return runtime._node_response("Node Telemetry", runtime._render_node_telemetry(result), result)
    return await _node_tool(runtime, args, function="get_node_telemetry", title="Node Telemetry", renderer="_render_node_telemetry")


async def probe_node(runtime, args):
    return await _node_tool(runtime, args, function="probe_node_by_name", title="Node Probe", renderer="_render_node_probe")


async def open_ssh_terminal(runtime, args):
    entity = _canonical_node(args.node)
    if entity.ambiguity:
        runtime._last_tool_ok = False
        choices = ", ".join(candidate.name for candidate in entity.candidates) or "no registered candidates"
        return runtime._simple_response("SSH Failed", f"'{args.node}' is ambiguous: {choices}.")
    node_tool = import_module("backend.app.tools.node_tool")
    node = node_tool._find_node(entity.name)
    if not node:
        runtime._last_tool_ok = False
        return runtime._simple_response("SSH Failed", f"Node '{entity.name}' not found in registry.")
    ip, source = node_tool._ip_source(node)
    host = ip or node.hostname or ""
    if not host or host == "local":
        runtime._last_tool_ok = False
        return runtime._simple_response("SSH Failed", f"No IP or hostname configured for '{node.name}'.")
    username = args.username or node.ssh_username or ""
    if not username:
        runtime._last_tool_ok = False
        runtime._pending_ssh = {"node": node.name, "host": host, "source": source}
        return runtime._simple_response("SSH — Username Required", f"Username for {node.name} ({host})?")
    result = await runtime._execute_ssh_node(entity.name, username, source="direct")
    runtime._last_tool_ok = bool(result.get("ok"))
    return runtime._node_response(
        "SSH Session" if result.get("ok") else "SSH Failed",
        runtime._format_ssh_result(result),
        result,
    )


def specs() -> list[Capability]:
    read_contract = "node_registry_or_probe_result; ok_field_is_success_signal"
    return [
        Capability("list_nodes", "List registered infrastructure nodes.", EmptyArgs, list_nodes, "read_only_registry_result", "node_response", read_contract, eligible_intents=("infrastructure",)),
        Capability("get_node_info", "Read registered information for one canonical node.", NodeArgs, node_info, "read_only_registry_result", "node_response", read_contract, eligible_intents=("infrastructure",)),
        Capability("resolve_node", "Resolve the recorded address for one canonical node.", NodeArgs, node_ip, "read_only_registry_result", "node_response", read_contract, aliases=("get_node_ip",), eligible_intents=("infrastructure",)),
        Capability("probe_node", "Probe reachability of one canonical node.", NodeArgs, probe_node, "network_probe_result_only", "node_response", "ok_means_probe_succeeded; no authentication implied", aliases=("ping_node",), eligible_intents=("infrastructure",)),
        Capability("get_node_telemetry", "Read current registered telemetry for one node.", NodeArgs, node_telemetry, "read_only_telemetry_snapshot", "node_response", read_contract, eligible_intents=("infrastructure",)),
        Capability("open_ssh_terminal", "Open an interactive SSH terminal for a canonical node.", SshArgs, open_ssh_terminal, "terminal_process_spawn_only; authentication_not_confirmed", "node_response", "ok_means_terminal_launch_attempt_succeeded; not_ssh_authenticated", risk="medium", aliases=("ssh_node",), eligible_intents=("infrastructure",)),
    ]
