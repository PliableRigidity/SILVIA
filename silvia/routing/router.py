"""Combined router — deterministic rules first, then optional LLM classification."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

log = logging.getLogger(__name__)

_instance: Optional["Router"] = None


def get_router() -> "Router":
    global _instance
    if _instance is None:
        _instance = Router()
    return _instance


class RouteCategory(str, Enum):
    DIRECT   = "DIRECT"        # Deterministic, no model needed
    WORKER   = "WORKER"        # Routine task for LFM2.5-8B-A1B
    ORCHESTRATOR = "ORCHESTRATOR"  # Complex task for Ornith
    UNCERTAIN = "UNCERTAIN"    # Needs clarification


@dataclass
class RouteDecision:
    category: RouteCategory
    confidence: float = 1.0
    reasoning: str = ""
    model_role_hint: str = ""


# ── Deterministic rule-based router ──────────────────────────────────────────

# "how are you", "how r u", "what's up", "sup", "how's it going" — optionally
# after a greeting ("hey, how are you?"). The small worker model can't be
# talked out of answering these with a self-introduction, so answer locally.
SMALL_TALK_PATTERN = re.compile(
    r"^\s*((hi|hello|hey|yo)[\s,!]*)?"
    r"(how\s*(are|r)\s*(you|u|ya)(\s+doing)?|how'?s\s+it\s+going|wh?at'?s\s*up|sup)"
    r"([\s,]+(silvia|there|today|man|bro))?[\s?!.]*$",
    re.I,
)

_DIRECT_PATTERNS = [
    SMALL_TALK_PATTERN,
    # A bare greeting, optionally addressing someone ("hey silvia") — but not
    # "hello, can you read main.py", which needs a model.
    re.compile(r"^\s*(hi|hello|hey|howdy|greetings|yo)([\s,]+(there|silvia|all|everyone|friend))?[\s!?.,]*$", re.I),
    re.compile(r"^\s*good\s+(morning|afternoon|evening)\b[\s!?.,]*$", re.I),
    re.compile(r"^\s*what\s+(time|date)\s+is\s+it", re.I),
    re.compile(r"^\s*thank(s|\s+you)[\s!.]*$", re.I),
    re.compile(r"^\s*bye[\s!.]*$", re.I),
]

_WORKER_PATTERNS = [
    re.compile(r"\b(read|show|display|print|cat)\s+(the\s+)?(file|code|function|class|method)\b", re.I),
    re.compile(r"\b(list|ls|dir)\s+(files|directory|folder)\b", re.I),
    re.compile(r"\b(search|find|grep|look for)\b.*\b(file|function|class|pattern)\b", re.I),
    re.compile(r"\b(write|create|add)\s+(a\s+)?(file|function|class|test|script)\b", re.I),
    re.compile(r"\b(fix|debug|patch|correct)\s+(this\s+)?(bug|error|issue|problem)\b", re.I),
    re.compile(r"\b(run|execute|test)\b.*\b(command|test|script)\b", re.I),
    re.compile(r"\bgit\s+(status|diff|log|commit|add|push|pull|branch)\b", re.I),
    re.compile(r"\b(explain|describe|summarize)\s+(this|the)\s+(code|function|file|class)\b", re.I),
    re.compile(r"\b(rename|move|delete|copy)\s+(the\s+)?(file|folder|function)\b", re.I),
    re.compile(r"\b(install|pip|npm|yarn|cargo)\b", re.I),
]

_ORCHESTRATOR_PATTERNS = [
    re.compile(r"\b(architect|design|refactor|restructure)\b.*\b(system|service|services|module|codebase|architecture|platform|infrastructure)\b", re.I),
    re.compile(r"\b(analyze|audit|review)\b.*\b(entire|whole|full|complete)\b", re.I),
    re.compile(r"\b(multi.?step|step.?by.?step|complex|sophisticated)\b", re.I),
    re.compile(r"\b(implement|build|design)\b.{20,}\b(from scratch|end.to.end|complete)\b", re.I),
    re.compile(r"\b(orchestrate|coordinate|plan)\b.*\b(task|workflow|pipeline)\b", re.I),
    re.compile(r"\b(research|investigate)\b.{20,}\b(and|then)\b.{10,}\b(implement|build|create)\b", re.I),
    re.compile(r"\b(compare|evaluate)\b.*\b(approaches|options|alternatives|trade.?offs)\b", re.I),
    re.compile(r"\b(debug)\b.{10,}\b(architecture|design|flow|pipeline)\b", re.I),
    re.compile(r"\b(microservices|distributed|event.driven)\b.*\b(architecture|system|platform)\b", re.I),
]

_UNCERTAIN_PATTERNS = [
    re.compile(r"^.{0,20}$"),  # Very short unclear requests
]


class Router:
    """Route requests to the appropriate model tier."""

    def __init__(self):
        self._llm_router_enabled = False  # Set True when LFM2.5-350M is available

    @staticmethod
    def _profile_route() -> Optional[RouteDecision]:
        """The decision an execution profile forces, if any (cfg.EXECUTION_PROFILES)."""
        from silvia import config as cfg
        profile = cfg.EXECUTION_PROFILE
        if profile == "worker_only":
            return RouteDecision(RouteCategory.WORKER, 1.0, "profile=worker_only")
        if profile == "orchestrator_only":
            return RouteDecision(RouteCategory.ORCHESTRATOR, 1.0, "profile=orchestrator_only")
        return None

    def route(self, text: str) -> RouteDecision:
        """Classify a request using deterministic rules."""
        # Profile overrides, then the deterministic rules (always run, never fail)
        return self._profile_route() or self._rule_based_route(text)

    def _rule_based_route(self, text: str) -> RouteDecision:
        # Direct — no model needed
        for p in _DIRECT_PATTERNS:
            if p.search(text):
                return RouteDecision(RouteCategory.DIRECT, 1.0, "matched direct pattern")

        # Orchestrator — complex tasks
        orc_hits = sum(1 for p in _ORCHESTRATOR_PATTERNS if p.search(text))
        if orc_hits >= 1 or len(text) > 500:
            return RouteDecision(RouteCategory.ORCHESTRATOR, 0.8 + min(orc_hits * 0.05, 0.19),
                                 f"orchestrator patterns: {orc_hits}")

        # Worker — routine tasks
        worker_hits = sum(1 for p in _WORKER_PATTERNS if p.search(text))
        if worker_hits >= 1:
            return RouteDecision(RouteCategory.WORKER, 0.7 + min(worker_hits * 0.05, 0.25),
                                 f"worker patterns: {worker_hits}")

        # Default: worker handles most things
        return RouteDecision(RouteCategory.WORKER, 0.5, "default routing")

    async def route_with_llm(self, text: str) -> RouteDecision:
        """Enhanced routing using LFM2.5-350M if available, with rule-based fallback."""
        from silvia.inference.model_manager import get_model_manager
        from silvia.inference.model_registry import ModelRole
        from silvia.inference.base import ChatMessage

        forced = self._profile_route()
        if forced:
            return forced
        mm = get_model_manager()
        if not mm.is_available(ModelRole.ROUTER):
            return self.route(text)

        client = mm.client(ModelRole.ROUTER)
        prompt = (
            "Classify this request into exactly one category:\n"
            "DIRECT - simple greeting or trivial question\n"
            "WORKER - routine coding/file/command task\n"
            "ORCHESTRATOR - complex multi-step reasoning or planning\n"
            "UNCERTAIN - unclear request\n\n"
            f"Request: {text[:500]}\n\n"
            "Reply with ONLY the category name."
        )
        try:
            result = await client.chat(
                [ChatMessage.user(prompt)],
                temperature=0.0,
                max_tokens=10,
            )
            cat_text = (result.content or "").strip().upper()
            # The first word, without punctuation ("WORKER." is common)
            cat_word = cat_text.split()[0].strip(".,:;!\"'*`") if cat_text else "WORKER"
            try:
                cat = RouteCategory(cat_word)
            except ValueError:
                log.warning("LLM router returned unknown category: %s", cat_word)
                return self.route(text)
            if cat == RouteCategory.UNCERTAIN:
                return self.route(text)
            if cat == RouteCategory.DIRECT:
                # A DIRECT reply is a canned local answer (time, greeting), so it
                # is only right when the rules also recognise the message: the
                # router model calling "read main.py" DIRECT must not answer it.
                rules = self._rule_based_route(text)
                if rules.category == RouteCategory.DIRECT:
                    return rules
                return RouteDecision(RouteCategory.WORKER, 0.6, "llm_router said DIRECT; not a local request")
            return RouteDecision(cat, 0.9, "llm_router")
        except Exception as e:
            log.warning("LLM router failed: %s, falling back to rules", e)
            return self.route(text)
