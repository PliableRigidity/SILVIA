"""Tool registry — single source of truth for all tools available to the harness."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable, Optional

log = logging.getLogger(__name__)

_instance: Optional["ToolRegistry"] = None

# Argument names that hold filesystem paths (see _coerce).
PATH_ARGS = {"path", "base_path", "working_directory", "file_path", "directory"}
_PATH_ESCAPES = str.maketrans({"\t": "\\t", "\n": "\\n", "\r": "\\r",
                               "\b": "\\b", "\f": "\\f", "\v": "\\v", "\a": "\\a"})
_PATH_ESCAPES_RX = re.compile(r"[\t\n\r\b\f\v\a]")

ROLE_HIDDEN_TOOLS = {"worker": {"delegate"}}

# Names small models reach for instead of SILVIA's tool names. A repaired call
# runs and the model is told the correct name (idea from OpenCode's
# tool-input-repair plugin; MIT, (c) 2025 opencode).
TOOL_ALIASES = {
    "bash": "execute_command", "shell": "execute_command", "run": "execute_command",
    "run_command": "execute_command", "terminal": "execute_command", "cmd": "execute_command",
    "powershell": "execute_command", "exec": "execute_command", "run_shell_command": "execute_command",
    "read": "read_file", "cat": "read_file", "open_file": "read_file", "view_file": "read_file",
    "ls": "list_directory", "list_dir": "list_directory", "list_files": "list_directory", "dir": "list_directory",
    "write": "write_file", "create_file": "write_file",
    "edit": "edit_file", "replace": "edit_file", "str_replace": "edit_file", "replace_in_file": "edit_file",
    "search": "grep", "search_files": "grep", "find_in_files": "grep",
    "find": "glob", "find_files": "glob", "glob_files": "glob",
    "skill": "load_skill", "use_skill": "load_skill",
    "fetch": "web_fetch", "fetch_url": "web_fetch",
}


def get_tool_registry() -> "ToolRegistry":
    global _instance
    if _instance is None:
        _instance = ToolRegistry()
        _instance.register_builtins()
    return _instance


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]       # JSON Schema object
    handler: Callable[..., Awaitable[Any]]
    timeout_seconds: int = 30
    requires_permission: bool = False
    category: str = "general"
    output_schema: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolResult:
    tool_name: str
    success: bool
    output: Any
    error: Optional[str] = None
    duration_ms: float = 0.0
    invalid: bool = False  # malformed call: unknown tool or arguments not matching the schema

    def as_text(self) -> str:
        if not self.success:
            return f"Error in {self.tool_name}: {self.error}"
        if isinstance(self.output, str):
            return self.output
        import json
        return json.dumps(self.output, default=str)


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool
        log.debug("Registered tool: %s", tool.name)

    def register_builtins(self) -> None:
        from . import fs, process, research, coordination, system
        fs.register_all(self)
        process.register_all(self)
        system.register_all(self)
        research.register_all(self)
        coordination.register_all(self)

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def list_tools(self, category: str | None = None) -> list[ToolDefinition]:
        tools = list(self._tools.values())
        if category:
            tools = [t for t in tools if t.category == category]
        return tools

    def schemas_for(self, names: list[str]) -> list[dict[str, Any]]:
        return [self._tools[n].to_openai_schema() for n in names if n in self._tools]

    # ── Argument repair and validation ───────────────────────────────────────

    @staticmethod
    def _coerce(arguments: dict[str, Any], schema: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """Fix the type slips small models make, per the tool's JSON schema."""
        import json
        props = schema.get("properties", {})
        required = set(schema.get("required", []))
        fixed: dict[str, Any] = {}
        notes: list[str] = []
        for key, val in arguments.items():
            want = (props.get(key) or {}).get("type")
            if val is None and key not in required:
                continue  # an explicit null for an optional argument means "default"
            if isinstance(val, str) and key in PATH_ARGS and _PATH_ESCAPES_RX.search(val):
                # 'C:\new\tools' sent as JSON without doubled backslashes decodes
                # to newline/tab characters. No real path contains them.
                val = val.translate(_PATH_ESCAPES)
            if isinstance(val, str):
                v = val.strip()
                try:
                    if want == "integer" and v.lstrip("-").isdigit():
                        val = int(v)
                    elif want == "number":
                        val = float(v)
                    elif want == "boolean" and v.lower() in ("true", "false", "1", "0", "yes", "no"):
                        val = v.lower() in ("true", "1", "yes")
                    elif want in ("array", "object") and v[:1] in "[{":
                        val = json.loads(v)
                except (ValueError, json.JSONDecodeError):
                    pass
            elif want == "integer" and isinstance(val, float) and val.is_integer():
                val = int(val)
            elif want == "array" and isinstance(val, str) is False and not isinstance(val, list) and val is not None:
                val = [val]
            fixed[key] = val
        return fixed, notes

    @staticmethod
    def _validation_error(name: str, arguments: dict[str, Any], schema: dict[str, Any]) -> Optional[str]:
        """Return a model-facing error if arguments don't match the schema."""
        import json
        try:
            import jsonschema
        except ImportError:  # validation is best-effort without the package
            return None
        problems = []
        known = set(schema.get("properties", {}))
        for key in arguments:
            if known and key not in known:
                problems.append(f"- {key}: not a parameter of {name} (valid: {', '.join(sorted(known))})")
        validator = jsonschema.Draft202012Validator(schema)
        for err in sorted(validator.iter_errors(arguments), key=lambda e: list(e.path)):
            where = ".".join(str(p) for p in err.path) or "(arguments)"
            problems.append(f"- {where}: {err.message}")
        if not problems:
            return None
        shown = problems[:5] + ([f"...and {len(problems) - 5} more"] if len(problems) > 5 else [])
        return (
            f"Invalid arguments for {name}:\n" + "\n".join(shown)
            + f"\nYou sent: {json.dumps(arguments, default=str)[:500]}"
            + "\nFix the arguments and call the tool again."
        )

    def all_schemas(self) -> list[dict[str, Any]]:
        """Schemas offered to the model — minus tools that can't work here.

        A model shown web_search will claim it can search the web even when no
        SearXNG instance is configured, so unusable tools are not offered.
        """
        return [t.to_openai_schema() for t in self._tools.values() if self._usable(t.name)]

    def names_for_role(self, role: str | None) -> list[str]:
        """Tools offered to a model tier (model-specific tool policy).

        The 8B worker has a 16k window and picks tools less reliably, so it is
        not offered delegate (a worker delegating to worker subagents only adds
        latency). The orchestrator gets everything usable.
        """
        hidden = ROLE_HIDDEN_TOOLS.get((role or "").lower(), set())
        return [t.name for t in self._tools.values() if self._usable(t.name) and t.name not in hidden]

    @staticmethod
    def _usable(name: str) -> bool:
        from silvia import config as cfg
        if name == "web_search":
            return bool(cfg.SEARXNG_URL)
        return True

    async def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        import difflib
        repair_notes: list[str] = []
        arguments = dict(arguments or {})

        tool = self._tools.get(name)
        if tool is None:
            alias = TOOL_ALIASES.get((name or "").strip().lower())
            if alias and alias in self._tools:
                repair_notes.append(f"'{name}' is not a tool name; ran {alias} instead. Use {alias} next time.")
                name, tool = alias, self._tools[alias]
        if tool is None:
            usable = [t for t in self._tools if self._usable(t)]
            close = difflib.get_close_matches(name or "", usable, n=3, cutoff=0.5)
            hint = f" Did you mean {', '.join(close)}?" if close else ""
            return ToolResult(
                tool_name=name, success=False, output=None, invalid=True,
                error=f"Unknown tool: {name}.{hint} Available tools: {', '.join(sorted(usable))}.",
            )

        if "_raw" in arguments and len(arguments) == 1:
            return ToolResult(
                tool_name=name, success=False, output=None, invalid=True,
                error=(f"The arguments for {name} were not valid JSON: {str(arguments['_raw'])[:300]!r}. "
                       "Reissue the call with a JSON object of arguments."),
            )

        arguments, _ = self._coerce(arguments, tool.parameters)
        problem = self._validation_error(name, arguments, tool.parameters)
        if problem:
            return ToolResult(tool_name=name, success=False, output=None, error=problem, invalid=True)

        from silvia.permissions import get_permission_engine
        perm = get_permission_engine()
        if name == "execute_command":
            from .process import bare_cd_error
            cd_err = bare_cd_error(str(arguments.get("command", "")))
            if cd_err:
                return ToolResult(tool_name=name, success=False, output=None, error=cd_err)
        try:
            perm.check_tool(name, arguments)
            await perm.approve_tool(name, arguments)
        except Exception as e:
            return ToolResult(tool_name=name, success=False, output=None, error=str(e))

        import inspect
        try:
            inspect.signature(tool.handler).bind(**arguments)
            bad_args = None
        except TypeError as e:
            bad_args = e

        t0 = time.monotonic()
        try:
            import asyncio
            if bad_args is not None:
                raise bad_args
            result = await asyncio.wait_for(tool.handler(**arguments), timeout=tool.timeout_seconds)
            duration = (time.monotonic() - t0) * 1000
            perm.record(name, str(arguments)[:100], "ok", True)
            if repair_notes and isinstance(result, str):
                result = "[note] " + " ".join(repair_notes) + "\n" + result
            return ToolResult(tool_name=name, success=True, output=result, duration_ms=duration,
                              invalid=False)
        except asyncio.TimeoutError:
            duration = (time.monotonic() - t0) * 1000
            perm.record(name, str(arguments)[:100], "timeout", True)
            return ToolResult(
                tool_name=name, success=False,
                error=f"Tool timed out after {tool.timeout_seconds}s",
                duration_ms=duration,
            )
        except Exception as e:
            duration = (time.monotonic() - t0) * 1000
            perm.record(name, str(arguments)[:100], f"error: {e}", True)
            from silvia.permissions import PermissionError as _PermError
            if isinstance(e, (_PermError, FileNotFoundError, NotADirectoryError,
                              IsADirectoryError, ValueError, TimeoutError)):
                # Expected refusals/misses: the model gets the error text; no traceback.
                log.info("Tool %s failed: %s", name, e)
            else:
                log.exception("Tool %s raised an error", name)
            return ToolResult(tool_name=name, success=False, output=None, error=str(e),
                              duration_ms=duration, invalid=bad_args is not None)

    def search(self, query: str, limit: int = 10) -> list[ToolDefinition]:
        """Find relevant tools using simple keyword matching."""
        q = query.lower()
        scored: list[tuple[int, ToolDefinition]] = []
        for tool in self._tools.values():
            score = 0
            if q in tool.name.lower():
                score += 3
            if q in tool.description.lower():
                score += 2
            if any(q in tag for tag in tool.tags):
                score += 1
            if score > 0:
                scored.append((score, tool))
        scored.sort(key=lambda x: -x[0])
        return [t for _, t in scored[:limit]]
