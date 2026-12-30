"""Tool registry — single source of truth for all tools available to the harness."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable, Optional

log = logging.getLogger(__name__)

_instance: Optional["ToolRegistry"] = None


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
        from . import fs, process, research, coordination
        fs.register_all(self)
        process.register_all(self)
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

    def all_schemas(self) -> list[dict[str, Any]]:
        return [t.to_openai_schema() for t in self._tools.values()]

    async def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(tool_name=name, success=False, output=None, error=f"Unknown tool: {name}")

        from silvia.permissions import get_permission_engine
        perm = get_permission_engine()
        try:
            perm.check_tool(name, arguments)
        except Exception as e:
            return ToolResult(tool_name=name, success=False, error=str(e))

        t0 = time.monotonic()
        try:
            import asyncio
            result = await asyncio.wait_for(tool.handler(**arguments), timeout=tool.timeout_seconds)
            duration = (time.monotonic() - t0) * 1000
            perm.record(name, str(arguments)[:100], "ok", True)
            return ToolResult(tool_name=name, success=True, output=result, duration_ms=duration)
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
            log.exception("Tool %s raised an error", name)
            return ToolResult(tool_name=name, success=False, error=str(e), duration_ms=duration)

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
