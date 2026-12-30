"""Agent coordination tools — delegation, task tracking, user clarification."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any, Optional


# ── ask_user ──────────────────────────────────────────────────────────────────

async def ask_user(question: str, choices: Optional[list[str]] = None) -> str:
    """Request clarification or approval from the user via the terminal."""
    prompt = f"\n[SILVIA needs input]\n{question}"
    if choices:
        for i, c in enumerate(choices, 1):
            prompt += f"\n  {i}. {c}"
        prompt += "\n> "
    else:
        prompt += "\n> "
    # In interactive mode this writes to stdout and reads stdin
    # In non-interactive mode this returns a placeholder
    try:
        loop = asyncio.get_event_loop()
        answer = await loop.run_in_executor(None, lambda: input(prompt).strip())
        return answer
    except (EOFError, OSError):
        return "(non-interactive — no user input available)"


# ── tool_search ───────────────────────────────────────────────────────────────

async def tool_search(query: str, limit: int = 8) -> str:
    """Find relevant tools without loading all schemas into the prompt."""
    from silvia.tools.registry import get_tool_registry
    reg = get_tool_registry()
    results = reg.search(query, limit=limit)
    if not results:
        return f"No tools found matching '{query}'"
    lines = [f"Tools matching '{query}':"]
    for t in results:
        lines.append(f"  {t.name}: {t.description[:100]}")
    return "\n".join(lines)


# ── skill discovery ───────────────────────────────────────────────────────────

async def find_skill(query: str) -> str:
    """Search installed skills by name and description."""
    from silvia.skills.registry import get_skill_registry
    reg = get_skill_registry()
    results = reg.search(query)
    if not results:
        return f"No skills found matching '{query}'"
    lines = [f"Skills matching '{query}':"]
    for s in results[:8]:
        lines.append(f"  {s.name}: {s.description[:100]}")
    return "\n".join(lines)


async def load_skill(name: str) -> str:
    """Load a skill's instructions into context."""
    from silvia.skills.registry import get_skill_registry
    reg = get_skill_registry()
    skill = reg.get(name)
    if skill is None:
        return f"Skill '{name}' not found. Use find_skill to discover available skills."
    return skill.full_instructions()


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="ask_user",
        description="Request clarification or a decision from the user via the terminal.",
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Question to ask the user"},
                "choices": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional list of choices",
                },
            },
            "required": ["question"],
        },
        handler=ask_user,
        category="coordination",
        tags=["user", "clarify", "approve", "ask"],
    ))
    registry.register(ToolDefinition(
        name="tool_search",
        description="Discover available tools by keyword. Returns names and descriptions.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keyword to search tools"},
                "limit": {"type": "integer", "default": 8},
            },
            "required": ["query"],
        },
        handler=tool_search,
        category="coordination",
        tags=["tools", "discover", "search"],
    ))
    registry.register(ToolDefinition(
        name="find_skill",
        description="Discover installed skills by name or description.",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Search keyword"}},
            "required": ["query"],
        },
        handler=find_skill,
        category="skills",
        tags=["skill", "discover"],
    ))
    registry.register(ToolDefinition(
        name="load_skill",
        description="Load a skill's full instructions into the context.",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Exact skill name"}},
            "required": ["name"],
        },
        handler=load_skill,
        category="skills",
        tags=["skill", "load", "instructions"],
    ))
