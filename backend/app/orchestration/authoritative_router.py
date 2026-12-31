"""Phase 5 — Authoritative routing.

Once the typed task interpreter (Phase 2) and entity resolver (Phase 3) have
produced a ``TaskRequest``, this module turns that understanding into the single
definitive routing decision for the request: an :class:`AuthoritativeRoute`.

The guarantees Phase 5 establishes:

* Exactly one route object is computed per request.
* Capability eligibility is enforced against the Phase 4 registry.  The planner
  may only choose among capabilities eligible for the resolved intent.
* Migrated families (currently ``desktop_control`` app/URL/location launches) are
  owned here.  Their execution plan is derived from the typed task, so no later
  regex/LLM layer can re-interpret the original string into a different action.
* Explicit operational commands cannot be stolen by the social engine.
* Everything not yet migrated is marked ``legacy_fallback_required`` and reaches
  its executor only through the existing, trace-visible legacy adapter — never by
  re-running the whole competing router stack.

This module does not execute anything; it only decides.  ``ConversationService``
consumes the route and dispatches.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.task_models import IntentName, TaskRequest


# Intents that represent an explicit operational command.  Social/conversational
# generation must never pre-empt these.
_OPERATIONAL_INTENTS = {IntentName.DESKTOP_CONTROL, IntentName.WEB_RESEARCH}

# The one intent family this phase owns end-to-end (migrated in Phase 4A).
_OWNED_INTENTS = {IntentName.DESKTOP_CONTROL}


class AuthoritativeRoute(BaseModel):
    """The definitive routing decision for a single request."""

    request_id: str
    task_id: str
    intent: str
    confidence: float = 0.0
    entities: list[dict[str, Any]] = Field(default_factory=list)
    eligible_capabilities: list[str] = Field(default_factory=list)
    selected_capability: str | None = None
    selected_plan: dict[str, Any] | None = None
    ambiguity: bool = False
    clarification_required: bool = False
    clarification_prompt: str | None = None
    reason: str = ""
    legacy_fallback_required: bool = False
    legacy_family: str | None = None
    force_web: bool = False

    @property
    def is_operational(self) -> bool:
        """True when the request is an explicit operational command."""
        try:
            return IntentName(self.intent) in _OPERATIONAL_INTENTS
        except ValueError:
            return False

    @property
    def owned(self) -> bool:
        """True when Phase 5 authoritatively owns execution for this request."""
        return self.selected_plan is not None and not self.clarification_required

    def trace_fields(self) -> dict[str, Any]:
        return {
            "authoritative_intent": self.intent,
            "confidence": self.confidence,
            "eligible_capabilities": self.eligible_capabilities,
            "selected_capability": self.selected_capability,
            "selected_plan": self.selected_plan,
            "clarification_required": self.clarification_required,
            "legacy_fallback_required": self.legacy_fallback_required,
            "legacy_family": self.legacy_family,
            "ambiguity": self.ambiguity,
            "reason": self.reason,
        }


def eligible_capabilities_for(intent: str) -> list[str]:
    """Capabilities the registry declares eligible for ``intent`` (enforced set).

    Only capabilities that explicitly tag the intent are eligible.  A capability
    with no declared intents is a general read helper, not an operational action,
    and is excluded from operational eligibility enforcement.
    """
    registry = get_capability_registry()
    names: list[str] = []
    for name in registry.names():
        capability = registry.resolve(name)
        if capability and intent in capability.eligible_intents:
            names.append(name)
    return sorted(names)


def _entity_summaries(task: TaskRequest) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for entity in task.plan.entities:
        summaries.append(
            {
                "type": entity.type.value,
                "name": entity.name,
                "canonical_id": entity.canonical_id,
                "confidence": entity.confidence,
                "ambiguity": entity.ambiguity,
                "candidates": [
                    {"canonical_id": c.canonical_id, "name": c.name}
                    for c in entity.candidates
                ],
            }
        )
    return summaries


def _clarification_prompt(task: TaskRequest) -> str | None:
    """Build a clarification prompt when a target genuinely has rival candidates.

    Pass-through (single unresolved target, e.g. a loosely named but real app) is
    intentionally *not* a clarification: the desktop tool performs its own fuzzy
    matching and will report not-found truthfully.  We only refuse to guess when
    there are multiple concrete candidates, or an unanchored deictic reference.
    """
    for entity in task.plan.entities:
        if entity.ambiguity and len(entity.candidates) >= 2:
            options = ", ".join(
                c.name for c in entity.candidates[:5] if c.name
            )
            return (
                f"'{entity.input_text or entity.name}' matches multiple things "
                f"({options}). Which one did you mean?"
            )
        if entity.reference and entity.ambiguity and not entity.canonical_id:
            return (
                "I'm not sure which item you mean — there's no recent context to "
                "resolve that reference. Can you name it explicitly?"
            )
    return None


def _desktop_plan(task: TaskRequest) -> dict[str, Any] | None:
    """Derive the authoritative execution plan from the typed task steps."""
    launch_steps = [
        step for step in task.plan.steps if step.action == "launch_application"
    ]
    if not launch_steps:
        return None
    calls = [
        {
            "name": "launch_application",
            "args": {
                "target": step.arguments.get("target", ""),
                "modifier": step.arguments.get("modifier", ""),
            },
        }
        for step in launch_steps
    ]
    if len(calls) == 1:
        return {"action": "call_tool", "name": calls[0]["name"], "args": calls[0]["args"]}
    return {"action": "call_tools", "calls": calls}


def build_authoritative_route(task: TaskRequest, command_route: Any = None) -> AuthoritativeRoute:
    """Compute the single authoritative route for a typed request."""
    intent = task.plan.intent
    intent_value = intent.name.value if hasattr(intent.name, "value") else str(intent.name)
    eligible = eligible_capabilities_for(intent_value)

    route = AuthoritativeRoute(
        request_id=task.id,
        task_id=task.id,
        intent=intent_value,
        confidence=intent.confidence,
        entities=_entity_summaries(task),
        eligible_capabilities=eligible,
        ambiguity=task.plan.ambiguity,
    )

    if intent.name in _OWNED_INTENTS:
        prompt = _clarification_prompt(task)
        if prompt is not None:
            route.clarification_required = True
            route.clarification_prompt = prompt
            route.reason = "ambiguous_entity_requires_clarification"
            return route
        plan = _desktop_plan(task)
        if plan is not None:
            route.selected_capability = "launch_application"
            route.selected_plan = plan
            route.reason = "authoritative_desktop_control"
            return route
        # Owned intent but no actionable launch step — defer to legacy adapter
        # rather than fabricate a plan.
        route.legacy_fallback_required = True
        route.legacy_family = "desktop_control"
        route.reason = "desktop_control_without_launch_step"
        return route

    if intent.name == IntentName.WEB_RESEARCH:
        # search_web remains a legacy (Phase 6-deferred) capability.  Authoritative
        # routing only forces the web intent; the scoped legacy adapter executes it.
        route.legacy_fallback_required = True
        route.legacy_family = "web_research"
        route.force_web = True
        route.selected_capability = "search_web"
        route.reason = "web_research_via_legacy_search_adapter"
        return route

    route.legacy_fallback_required = True
    route.legacy_family = intent_value
    route.reason = "legacy_adapter_required"
    return route
