"""Desktop/app/URL capability specifications and executors."""
from __future__ import annotations

from importlib import import_module
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.app.orchestration.capability_registry import Capability


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LaunchArgs(StrictArgs):
    target: str = Field(min_length=1)
    modifier: str = Field(default="", pattern=r"^(|web|app|folder)$")


class NameArgs(StrictArgs):
    name: str = Field(min_length=1)


class UrlArgs(StrictArgs):
    url: str = Field(min_length=1)


class EmptyArgs(StrictArgs):
    pass


async def _invoke(runtime: Any, arguments: BaseModel, *, tool: str, ok_title: str, fail_title: str | None = None):
    module = import_module("backend.app.tools.desktop_tool")
    function = getattr(module, tool)
    values = arguments.model_dump()
    await runtime._emit_tool(f"[TOOL] {tool}", f"Executing with {values}")
    result = function(**values)
    ok = bool(result.get("ok", True))
    runtime._last_tool_ok = ok
    await runtime._emit_tool(
        f"[TOOL] {tool}",
        result.get("summary", ""),
        "info" if ok else "warning",
    )
    title = ok_title if ok or not fail_title else fail_title
    return runtime._simple_response(title, result.get("summary", ""))


async def launch(runtime, args):
    return await _invoke(runtime, args, tool="open_target", ok_title="Opened", fail_title="Not Found")


async def launch_registered(runtime, args):
    return await _invoke(runtime, args, tool="open_app", ok_title="App Launched", fail_title="App Not Found")


async def open_url(runtime, args):
    return await _invoke(runtime, args, tool="open_url", ok_title="Browser", fail_title="Browser")


async def open_location(runtime, args):
    return await _invoke(runtime, args, tool="open_location", ok_title="Location Opened", fail_title="Location Not Found")


async def show_app(runtime, args):
    return await _invoke(runtime, args, tool="show_app", ok_title="Application", fail_title="Application Not Found")


async def list_apps(runtime, args):
    return await _invoke(runtime, args, tool="list_apps", ok_title="Applications")


async def list_locations(runtime, args):
    return await _invoke(runtime, args, tool="list_locations", ok_title="Trusted Locations")


async def close_app(runtime, args):
    return await _invoke(runtime, args, tool="close_app", ok_title="App Closed", fail_title="Close Failed")


async def app_status(runtime, args):
    return await _invoke(runtime, args, tool="app_status", ok_title="App Status")


async def list_running(runtime, args):
    return await _invoke(runtime, args, tool="list_running_apps", ok_title="Running Applications")


async def show_runtime(runtime, args):
    return await _invoke(runtime, args, tool="show_app_runtime", ok_title="App Runtime")


def specs() -> list[Capability]:
    read_contract = "desktop_tool_result_returned; ok_field_is_legacy_success_signal"
    launch_contract = "legacy_ok_means_spawn_attempt_succeeded; running_state_not_verified"
    return [
        Capability("launch_application", "Launch a canonical local application or resolve an explicit modifier.", LaunchArgs, launch, "application_process_or_window_not_yet_confirmed", "assistant_response", launch_contract, aliases=("open_target",), eligible_intents=("desktop_control",)),
        Capability("launch_registered_application", "Launch an application directly from the desktop registry.", NameArgs, launch_registered, "application_process_or_window_not_yet_confirmed", "assistant_response", launch_contract, aliases=("open_app",), eligible_intents=("desktop_control",)),
        Capability("open_url", "Open an explicit URL or domain in the default browser.", UrlArgs, open_url, "browser_spawn_not_content_verified", "assistant_response", launch_contract, eligible_intents=("desktop_control", "web_research")),
        Capability("open_location", "Open a trusted local folder or project location.", NameArgs, open_location, "explorer_spawn_not_window_verified", "assistant_response", launch_contract, eligible_intents=("desktop_control",)),
        Capability("lookup_application", "Read registered application metadata and launch candidates.", NameArgs, show_app, "read_only_registry_result", "assistant_response", read_contract, aliases=("show_app",), hermes_eligible=False),
        Capability("list_applications", "List registered desktop applications.", EmptyArgs, list_apps, "read_only_registry_result", "assistant_response", read_contract, aliases=("list_apps",), hermes_eligible=False),
        Capability("list_locations", "List trusted local locations.", EmptyArgs, list_locations, "read_only_registry_result", "assistant_response", read_contract, hermes_eligible=False),
        Capability("close_application", "Gracefully close a running registered application.", NameArgs, close_app, "legacy_lifecycle_tool_rechecks_process_exit", "assistant_response", "ok_requires_processes_to_exit_after_WM_CLOSE", risk="medium", aliases=("close_app",)),
        Capability("application_status", "Inspect whether a registered application is running.", NameArgs, app_status, "read_only_process_snapshot", "assistant_response", read_contract, aliases=("app_status",)),
        Capability("list_running_applications", "List registered applications currently observed running.", EmptyArgs, list_running, "read_only_process_snapshot", "assistant_response", read_contract, aliases=("list_running_apps",)),
        Capability("application_runtime", "Inspect runtime process/window information for an application.", NameArgs, show_runtime, "read_only_process_snapshot", "assistant_response", read_contract, aliases=("show_app_runtime",)),
    ]
