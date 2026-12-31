"""Local productivity and workflow read-model capability specifications."""
from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.orchestration.capability_registry import Capability


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyArgs(StrictArgs):
    pass


class ReminderArgs(StrictArgs):
    raw: str = Field(min_length=1)


class TaskArgs(StrictArgs):
    title: str = Field(min_length=1)
    project: str = ""


class TaskListArgs(StrictArgs):
    filter: Literal["pending", "done", "all"] = "pending"


class UpcomingArgs(StrictArgs):
    days: int = Field(default=7, ge=1, le=365)


class WorkflowCodeArgs(StrictArgs):
    code: str = Field(pattern=r"^WF-\d+$")


def _normalize(result: dict, tool_name: str) -> tuple[dict, bool]:
    normalized = {
        "tool": tool_name,
        "summary": "Tool returned no summary.",
        "data": None,
        "error": None,
        **result,
    }
    ok = normalized.get("ok")
    if not isinstance(ok, bool):
        normalized["ok"] = False
        normalized["error"] = normalized.get("error") or "Tool result did not include an explicit boolean 'ok' field."
        ok = False
    return normalized, ok


async def set_reminder(runtime, args: ReminderArgs):
    tool = import_module("backend.app.tools.personal_tool").set_reminder
    result, ok = _normalize(await asyncio.to_thread(tool, args.raw.strip()), "set_reminder")
    runtime._last_tool_ok = ok
    return runtime._personal_response(
        "Reminder Set" if ok else "Reminder Error",
        runtime._render_reminder_set(result),
        result,
    )


async def list_reminders(runtime, _args: EmptyArgs):
    tool = import_module("backend.app.tools.personal_tool").list_reminders
    result, ok = _normalize(await asyncio.to_thread(tool), "list_reminders")
    runtime._last_tool_ok = ok
    return runtime._personal_response("Reminders", runtime._render_reminder_list(result), result)


async def add_task(runtime, args: TaskArgs):
    tool = import_module("backend.app.tools.personal_tool").add_task
    result, ok = _normalize(await asyncio.to_thread(tool, args.title.strip(), args.project.strip()), "add_task")
    runtime._last_tool_ok = ok
    return runtime._personal_response("Task Added" if ok else "Task Error", result["summary"], result)


async def list_tasks(runtime, args: TaskListArgs):
    tool = import_module("backend.app.tools.personal_tool").list_tasks
    result, ok = _normalize(await asyncio.to_thread(tool, args.filter), "list_tasks")
    runtime._last_tool_ok = ok
    return runtime._personal_response("Tasks", runtime._render_task_list(result), result)


async def calendar_today(runtime, _args: EmptyArgs):
    tool = import_module("backend.app.tools.personal_tool").get_calendar_today
    result, ok = _normalize(await asyncio.to_thread(tool), "get_calendar_today")
    runtime._last_tool_ok = ok
    return runtime._personal_response("Calendar — Today", runtime._render_calendar_events(result, "today"), result)


async def upcoming_events(runtime, args: UpcomingArgs):
    tool = import_module("backend.app.tools.personal_tool").get_upcoming_events
    result, ok = _normalize(await asyncio.to_thread(tool, args.days), "get_upcoming_events")
    runtime._last_tool_ok = ok
    return runtime._personal_response(
        f"Calendar — Next {args.days} Days",
        runtime._render_calendar_events(result, f"next {args.days} days"),
        result,
    )


def _workflow_engine():
    return import_module("backend.app.services.workflow_engine").get_workflow_engine()


async def list_workflows(runtime, _args: EmptyArgs):
    rows = await asyncio.to_thread(_workflow_engine().get_all, 50)
    runtime._last_tool_ok = True
    return runtime._simple_response("Workflows", runtime._render_workflow_list(rows))


async def pending_workflows(runtime, _args: EmptyArgs):
    rows = await asyncio.to_thread(_workflow_engine().get_pending)
    runtime._last_tool_ok = True
    return runtime._simple_response("Pending Workflows", runtime._render_workflow_list(rows, title="Pending Workflows"))


async def workflow_history(runtime, _args: EmptyArgs):
    rows = await asyncio.to_thread(_workflow_engine().get_history, 50)
    runtime._last_tool_ok = True
    return runtime._simple_response("Workflow History", runtime._render_workflow_list(rows, title="Workflow History"))


async def get_workflow(runtime, args: WorkflowCodeArgs):
    workflow = await asyncio.to_thread(_workflow_engine().get, args.code)
    runtime._last_tool_ok = workflow is not None
    if workflow is None:
        return runtime._simple_response("Workflow", f"Workflow '{args.code}' not found.")
    return runtime._simple_response("Workflow Detail", runtime._render_workflow_detail(workflow))


def specs() -> list[Capability]:
    db_write = "explicit_boolean_ok_required; local_database_commit_result"
    db_read = "explicit_boolean_ok_required; local_database_snapshot"
    workflow_read = "executor_returned_structured_local_workflow_snapshot"
    return [
        Capability("set_reminder", "Create a local reminder from natural-language reminder text.", ReminderArgs, set_reminder, "local_database_result; trigger_not_yet_fired", "personal_response", db_write, risk="low", eligible_intents=("productivity",), hermes_eligible=False),
        Capability("list_reminders", "List active local reminders.", EmptyArgs, list_reminders, "read_only_local_database", "personal_response", db_read, eligible_intents=("productivity",)),
        Capability("add_task", "Create a local task, optionally associated with a project.", TaskArgs, add_task, "local_database_result", "personal_response", db_write, risk="low", eligible_intents=("productivity",), hermes_eligible=False),
        Capability("list_tasks", "List local tasks by pending, done, or all status.", TaskListArgs, list_tasks, "read_only_local_database", "personal_response", db_read, eligible_intents=("productivity",)),
        Capability("get_calendar_today", "Read today's local calendar events.", EmptyArgs, calendar_today, "read_only_local_database", "personal_response", db_read, eligible_intents=("productivity",)),
        Capability("get_upcoming_events", "Read upcoming local calendar events for a bounded number of days.", UpcomingArgs, upcoming_events, "read_only_local_database", "personal_response", db_read, eligible_intents=("productivity",)),
        Capability("list_workflows", "List local change-control workflows.", EmptyArgs, list_workflows, "read_only_local_database", "simple_response", workflow_read, eligible_intents=("workflows",), hermes_eligible=False),
        Capability("show_pending_workflows", "List workflows currently awaiting review.", EmptyArgs, pending_workflows, "read_only_local_database", "simple_response", workflow_read, eligible_intents=("workflows",), hermes_eligible=False),
        Capability("show_workflow_history", "List resolved and cancelled workflow history.", EmptyArgs, workflow_history, "read_only_local_database", "simple_response", workflow_read, eligible_intents=("workflows",), hermes_eligible=False),
        Capability("get_workflow", "Read one workflow by its WF-number code.", WorkflowCodeArgs, get_workflow, "read_only_local_database", "simple_response", "workflow_found_or_explicit_not_found", eligible_intents=("workflows",), hermes_eligible=False),
    ]
