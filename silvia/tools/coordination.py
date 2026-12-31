"""Agent coordination tools — delegation, task tracking, user clarification."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any, Optional


# ── ask_user ──────────────────────────────────────────────────────────────────

# An interface (the TUI) can answer ask_user itself: reading stdin with input()
# would fight it for the terminal. None means the plain terminal prompt below.
_asker = None


def set_user_asker(fn) -> None:
    """Install (or with None remove) an async ``(question, choices) -> str``."""
    global _asker
    _asker = fn


async def ask_user(question: str, choices: Optional[list[str]] = None) -> str:
    """Request clarification or approval from the user via the terminal."""
    if _asker is not None:
        return await _asker(question, choices)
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
        # Fail loudly: a made-up "answer" would be treated as the user's reply.
        raise RuntimeError(
            "No user is available to answer (non-interactive run). Decide using sensible "
            "defaults and state your assumption, or put the question in your final answer."
        )


# ── delegate ─────────────────────────────────────────────────────────────────

async def delegate(agent: str, task: str, context: str = "") -> str:
    """Run a subagent synchronously and return its report."""
    from silvia.orchestration.agent_manager import AGENT_PROFILES, get_agent_manager
    if agent not in AGENT_PROFILES:
        raise ValueError(f"Unknown agent '{agent}'. Available: {', '.join(AGENT_PROFILES)}")
    mgr = get_agent_manager()
    agent_id = mgr.spawn_agent(agent, task, context=context)
    try:
        report = await mgr.run_agent(agent_id)
        state = "completed"
    except Exception as e:
        report, state = f"The subagent failed: {e}", "failed"
    s = mgr._sessions.get(agent_id)
    calls = len(s.task.tool_calls) if s else 0
    return (f'<subagent-result agent="{agent}" id="{agent_id}" state="{state}" tool_calls="{calls}">\n'
            f"{report}\n</subagent-result>")


def _delegate_description() -> str:
    from silvia.orchestration.agent_manager import AGENT_PROFILES
    agents = "; ".join(f"{k}: {v.system_instructions.split('.')[0]}" for k, v in AGENT_PROFILES.items())
    return (
        "Hand a self-contained piece of work to a subagent and get its report back. "
        "The subagent starts with a fresh context: put everything it needs (paths, "
        "goals, constraints) in task. Use it for broad searches or independent "
        "sub-tasks, not for one quick lookup you can do yourself. Agents: " + agents
    )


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
        name="delegate",
        description=_delegate_description(),
        parameters={
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": "Agent profile name"},
                "task": {"type": "string", "description": "Complete instructions for the subagent"},
                "context": {"type": "string", "default": "", "description": "Extra background, e.g. file contents"},
            },
            "required": ["agent", "task"],
        },
        handler=delegate,
        timeout_seconds=900,
        category="coordination",
        tags=["agent", "subagent", "delegate", "parallel"],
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
