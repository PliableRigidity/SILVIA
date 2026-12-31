"""Compatibility interpreter that turns current routing evidence into typed tasks.

It does not replace routing yet.  Phase 5 will make this stage authoritative; in
Phase 2 it gives every execution path an explicit, inspectable task contract.
"""
from __future__ import annotations

import re

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration.task_models import (
    EntityCandidate,
    EntityType,
    IntentName,
    ResolvedEntity,
    ResolvedIntent,
    TaskPlan,
    TaskRequest,
    TaskStep,
)
from backend.app.services.command_router import classify, strip_wake_prefix


_CATEGORY_INTENTS = {
    "application_control": IntentName.DESKTOP_CONTROL,
    "web_search": IntentName.WEB_RESEARCH,
    "infrastructure": IntentName.INFRASTRUCTURE,
    "knowledge": IntentName.KNOWLEDGE,
    "productivity": IntentName.PRODUCTIVITY,
    "conversation": IntentName.CONVERSATION,
}
_WEB_PREFIX = re.compile(r"^(?:search\s+for|google|look\s+up|find\s+.+\s+online)\b", re.I)
_APP_PREFIX = re.compile(
    r"^(?:open|launch|start|run|pull\s+up|bring\s+up|fire\s+up|boot\s+up)\s+", re.I
)
_REFERENCE = re.compile(r"^(?:it|that|this)(?:\s+(app|application|project|file|one))?$", re.I)


def _intent_for(normalized: str, category: str, confidence: int) -> ResolvedIntent:
    # Explicit web syntax is represented accurately even where today's legacy
    # command router still classifies it as conversation.
    if _WEB_PREFIX.match(normalized):
        name = IntentName.WEB_RESEARCH
        source = "explicit_web_syntax"
        score = max(confidence / 100, 0.9)
    elif _APP_PREFIX.match(normalized):
        # Explicit launch syntax is authoritative desktop control even where the
        # legacy command router (which only knows open/launch/start/run) would
        # fall through to conversation.
        name = IntentName.DESKTOP_CONTROL
        source = "explicit_app_syntax"
        score = max(confidence / 100, 0.9)
    else:
        name = _CATEGORY_INTENTS.get(category, IntentName.UNKNOWN)
        source = "command_router"
        score = confidence / 100
    return ResolvedIntent(name=name, confidence=score, source=source)


def _reference_entity(text: str, pending: dict) -> ResolvedEntity | None:
    match = _REFERENCE.match(text.strip())
    if not match:
        return None
    from backend.app.orchestration.entity_resolver import get_entity_resolver
    return get_entity_resolver().resolve(text.strip(), session_context=pending)


def _desktop_parts(normalized: str) -> tuple[list[str], bool]:
    body = _APP_PREFIX.sub("", normalized, count=1).strip()
    sequential = bool(re.search(r",?\s+then\s+(?:open|launch|start|run)?\s*", body, re.I))
    parts = re.split(
        r",?\s+then\s+(?:open|launch|start|run)?\s*|\s+and\s+(?:open|launch|start|run)?\s*",
        body,
        flags=re.I,
    )
    return [part.strip(" ,") for part in parts if part.strip(" ,")], sequential


def interpret_request(request: AssistantRequest, trace_id: str | None = None) -> TaskRequest:
    normalized = strip_wake_prefix(request.query.strip())
    route = classify(normalized)
    intent = _intent_for(normalized, route.category, route.confidence)
    pending = dict(request.context.get("pending", {}))
    entities: list[ResolvedEntity] = []
    steps: list[TaskStep] = []

    if intent.name == IntentName.DESKTOP_CONTROL:
        from backend.app.orchestration.entity_resolver import get_entity_resolver
        resolver = get_entity_resolver()
        parts, sequential = _desktop_parts(normalized)
        for index, part in enumerate(parts, 1):
            reference = _reference_entity(part, pending)
            entity = reference or resolver.resolve(part, EntityType.APPLICATION)
            entities.append(entity)
            step_id = f"step_{index}"
            steps.append(
                TaskStep(
                    id=step_id,
                    action="launch_application",
                    arguments={
                        "target": entity.name
                        if entity.canonical_id and not entity.ambiguity
                        else part
                    },
                    entity_ids=[entity.canonical_id] if entity.canonical_id else [],
                    dependencies=[f"step_{index - 1}"] if sequential and index > 1 else [],
                )
            )
    elif intent.name == IntentName.WEB_RESEARCH:
        query = re.sub(r"^(?:search\s+for|google|look\s+up)\s+", "", normalized, flags=re.I)
        entities.append(
            ResolvedEntity(
                type=EntityType.WEB_QUERY,
                name=query,
                confidence=0.9,
                source="request_text",
            )
        )
        steps.append(TaskStep(id="step_1", action="search_web", arguments={"query": query}))
    else:
        reference_text = re.sub(r"^(?:open|show|describe|use)\s+", "", normalized, flags=re.I)
        reference = _reference_entity(reference_text, pending)
        if reference:
            entities.append(reference)

    ambiguity = any(entity.ambiguity for entity in entities)
    return TaskRequest(
        trace_id=trace_id,
        session_id=request.session_id,
        raw_text=request.query,
        normalized_text=normalized,
        pending_context=pending,
        plan=TaskPlan(
            goal=request.goal or request.query,
            intent=intent,
            entities=entities,
            steps=steps,
            ambiguity=ambiguity,
        ),
    )


def attach_planner_decision(task: TaskRequest, decision: dict) -> TaskRequest:
    """Add planner calls to the typed plan without changing planner behavior."""
    action = decision.get("action")
    if action not in {"call_tool", "call_tools"}:
        return task
    calls = (
        [{"name": decision.get("name", ""), "args": decision.get("args", {})}]
        if action == "call_tool"
        else decision.get("calls", [])
    )
    steps = []
    for index, call in enumerate(calls, 1):
        arguments = dict(call.get("args", {}))
        matched_entities = []
        for entity in task.plan.entities:
            raw_names = {entity.name.lower()}
            if entity.input_text:
                raw_names.add(entity.input_text.lower())
            for key in ("target", "project", "node", "service", "name"):
                value = arguments.get(key)
                if (
                    isinstance(value, str)
                    and value.lower() in raw_names
                    and entity.canonical_id
                    and not entity.ambiguity
                ):
                    arguments[key] = entity.name
                    matched_entities.append(entity.canonical_id)
        steps.append(
            TaskStep(
                id=f"step_{index}",
                action=call.get("name", ""),
                arguments=arguments,
                entity_ids=matched_entities,
                dependencies=[],
            )
        )
    task.plan.steps = steps
    return task

