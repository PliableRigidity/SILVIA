"""Read-only filesystem and local system capability specifications."""
from __future__ import annotations

import asyncio
from importlib import import_module

from pydantic import BaseModel, ConfigDict, Field

from backend.app.orchestration.capability_registry import Capability


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FileSearchArgs(StrictArgs):
    query: str = ""
    extension: str = ""
    location: str = ""


class RecentFilesArgs(StrictArgs):
    location: str = ""


class EmptyArgs(StrictArgs):
    pass


class ProcessArgs(StrictArgs):
    top_n: int = Field(default=15, ge=1, le=100)


async def find_files(runtime, args):
    tool = import_module("backend.app.tools.desktop_tool").find_files
    result = await asyncio.to_thread(tool, **args.model_dump())
    runtime._last_tool_ok = bool(result.get("ok", True))
    return runtime._simple_response("File Search", result.get("summary", ""))


async def recent_files(runtime, args):
    tool = import_module("backend.app.tools.desktop_tool").recent_files
    result = await asyncio.to_thread(tool, **args.model_dump())
    runtime._last_tool_ok = bool(result.get("ok", True))
    return runtime._simple_response("Recent Files", result.get("summary", ""))


async def system_specs(runtime, _args):
    tool = import_module("backend.app.tools.system_tool").get_system_specs
    result = await asyncio.to_thread(tool)
    runtime._last_tool_ok = bool(result.get("ok"))
    answer, speech = runtime._render_system_specs(result)
    return runtime._system_response("System Specs", answer, speech, result)


async def network_info(runtime, _args):
    tool = import_module("backend.app.tools.system_tool").get_network_info
    result = await asyncio.to_thread(tool)
    runtime._last_tool_ok = bool(result.get("ok"))
    answer, speech = runtime._render_network_info(result)
    return runtime._system_response("Network Interfaces", answer, speech, result)


async def process_info(runtime, args):
    tool = import_module("backend.app.tools.system_tool").get_process_info
    result = await asyncio.to_thread(tool, args.top_n)
    runtime._last_tool_ok = bool(result.get("ok"))
    answer, speech = runtime._render_process_info(result)
    return runtime._system_response("Process List", answer, speech, result)


def specs() -> list[Capability]:
    contract = "read_only_tool_result; ok_field_is_success_signal; no_state_change"
    return [
        Capability("search_files", "Search trusted local locations for matching files.", FileSearchArgs, find_files, "read_only_result", "assistant_response", contract, aliases=("find_files",), eligible_intents=("knowledge", "desktop_control")),
        Capability("recent_files", "List recent files from trusted local locations.", RecentFilesArgs, recent_files, "read_only_result", "assistant_response", contract, eligible_intents=("knowledge",)),
        Capability("get_system_specs", "Read local system hardware and operating-system information.", EmptyArgs, system_specs, "read_only_local_snapshot", "system_response", contract, eligible_intents=("infrastructure",)),
        Capability("get_network_info", "Read local network interface information.", EmptyArgs, network_info, "read_only_local_snapshot", "system_response", contract, eligible_intents=("infrastructure",)),
        Capability("get_process_info", "Read a bounded snapshot of local processes.", ProcessArgs, process_info, "read_only_local_snapshot", "system_response", contract, eligible_intents=("infrastructure",)),
    ]
