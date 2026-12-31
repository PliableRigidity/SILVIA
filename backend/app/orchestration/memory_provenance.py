"""Phase 9 — memory provenance and context hygiene.

Stops memory from polluting routing or reinforcing earlier assistant mistakes by
making provenance explicit and separating:

* user facts (trusted),
* assistant replies (searchable, low trust, never auto-facts),
* tool/system observations (ephemeral, timestamped),
* conversation history,
* inferred content.

It also enforces truthful persistence ("I'll remember that" only after a durable
write succeeds), distinguishes provider failure from an empty recall, resolves
deictic references before storing, and bounds context injection.
"""
from __future__ import annotations

import re
import time
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from backend.memory import database as db


class MemorySource(str, Enum):
    USER_STATEMENT = "user_statement"
    ASSISTANT_RESPONSE = "assistant_response"
    TOOL_RESULT = "tool_result"
    SYSTEM_OBSERVATION = "system_observation"
    PROJECT_DOCUMENT = "project_document"
    EXECUTION_RESULT = "execution_result"
    INFERRED = "inferred"


# Sources trusted for factual grounding (assistant replies are deliberately absent).
FACTUAL_SOURCES = [
    MemorySource.USER_STATEMENT.value,
    MemorySource.PROJECT_DOCUMENT.value,
    MemorySource.TOOL_RESULT.value,
]


class MemoryItem(BaseModel):
    subject: str = "user"
    relation: str
    object: str
    source: str = MemorySource.USER_STATEMENT.value
    confidence: float = 1.0
    session_id: str = ""
    ttl: float | None = None
    updated_at: float | None = None


class PersistResult(BaseModel):
    saved: bool
    item: MemoryItem | None = None
    error: str | None = None


class RecallResult(BaseModel):
    """Distinguishes a genuine miss from a provider failure (9J)."""

    status: str  # "found" | "no_result" | "provider_failed"
    items: list[MemoryItem] = Field(default_factory=list)
    error: str | None = None

    @property
    def value(self) -> str | None:
        return self.items[0].object if self.items else None


_DEICTIC = {"this", "that", "it", "these", "those", "the above", "what i said", "what i just said"}

# "my X is Y" / "remember that my X is Y" -> structured (relation=X, object=Y).
_MY_X_IS_Y = re.compile(r"\bmy\s+(?P<relation>[\w\s]+?)\s+is\s+(?P<object>.+)", re.I)


def extract_structured_fact(text: str) -> MemoryItem | None:
    """Extract a structured user fact where the phrasing makes it obvious (9B)."""
    match = _MY_X_IS_Y.search(text.strip())
    if not match:
        return None
    relation = re.sub(r"\s+", "_", match.group("relation").strip().lower())
    obj = match.group("object").strip().rstrip(".")
    if not relation or not obj:
        return None
    return MemoryItem(subject="user", relation=relation, object=obj,
                      source=MemorySource.USER_STATEMENT.value, confidence=1.0)


def resolve_deictic(value: str, session_context: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """Resolve a bare 'this/that' referent before persistence (9C).

    Returns (resolved_value, error). If the value is deictic and no referent is
    available, returns (None, reason) so the caller refuses to store 'that'.
    """
    stripped = value.strip().rstrip(".").lower()
    if stripped in _DEICTIC:
        last = (session_context or {}).get("last_rememberable")
        if isinstance(last, str) and last.strip():
            return last.strip(), None
        return None, "ambiguous_referent"
    return value.strip().rstrip("."), None


class ProvenanceMemory:
    """Provenance-aware facade over the durable fact store."""

    def record_fact(self, item: MemoryItem) -> PersistResult:
        """Durably persist a fact. Truthful: ``saved`` is True only on success (9I)."""
        try:
            db.set_memory_fact(
                session_id=item.session_id, subject=item.subject,
                relation=item.relation, object=item.object, source=item.source,
                confidence=item.confidence, ttl=item.ttl,
            )
            return PersistResult(saved=True, item=item)
        except Exception as exc:  # durable write failed — never claim success
            return PersistResult(saved=False, error=f"{type(exc).__name__}: {exc}")

    def record_user_fact(self, relation: str, obj: str, *, session_id: str = "",
                         confidence: float = 1.0) -> PersistResult:
        return self.record_fact(MemoryItem(
            relation=re.sub(r"\s+", "_", relation.strip().lower()), object=obj.strip(),
            source=MemorySource.USER_STATEMENT.value, session_id=session_id,
            confidence=confidence,
        ))

    def record_tool_observation(self, relation: str, obj: str, *, session_id: str = "",
                                ttl: float | None = 300.0) -> PersistResult:
        return self.record_fact(MemoryItem(
            relation=relation, object=obj, source=MemorySource.TOOL_RESULT.value,
            session_id=session_id, confidence=0.9, ttl=ttl,
        ))

    def record_assistant_reply(self, relation: str, obj: str, *, session_id: str = "") -> PersistResult:
        """Assistant replies are stored with low trust and never as factual grounding."""
        return self.record_fact(MemoryItem(
            relation=relation, object=obj, source=MemorySource.ASSISTANT_RESPONSE.value,
            session_id=session_id, confidence=0.2,
        ))

    def recall(self, relation: str, *, session_id: str | None = None,
               factual_only: bool = True) -> RecallResult:
        """Recall a fact. Distinguishes provider failure from no result (9J)."""
        try:
            rows = db.get_memory_facts(
                relation=re.sub(r"\s+", "_", relation.strip().lower()),
                sources=FACTUAL_SOURCES if factual_only else None,
            )
        except Exception as exc:
            return RecallResult(status="provider_failed", error=f"{type(exc).__name__}: {exc}")
        if session_id is not None:
            rows = [r for r in rows if r.get("session_id") in (session_id, "")]
        now = time.time()
        live = [r for r in rows if not r.get("ttl") or (r["updated_at"] + r["ttl"]) >= now]
        if not live:
            return RecallResult(status="no_result")
        items = [MemoryItem(**{k: r[k] for k in (
            "subject", "relation", "object", "source", "confidence", "session_id",
            "ttl", "updated_at") if k in r}) for r in live]
        return RecallResult(status="found", items=items)


_provenance_memory: ProvenanceMemory | None = None


def get_provenance_memory() -> ProvenanceMemory:
    global _provenance_memory
    if _provenance_memory is None:
        _provenance_memory = ProvenanceMemory()
    return _provenance_memory


# ── 9K: bounded, source-aware context builder ───────────────────────────────

class ContextBudget(BaseModel):
    recent_conversation: int = 6
    user_facts: int = 5
    entities: int = 5
    project_knowledge: int = 3
    tool_state: int = 3


def build_bounded_context(
    *,
    recent_conversation: list[Any] | None = None,
    user_facts: list[Any] | None = None,
    entities: list[Any] | None = None,
    project_knowledge: list[Any] | None = None,
    tool_state: list[Any] | None = None,
    budget: ContextBudget | None = None,
) -> dict[str, list[Any]]:
    """Assemble an LLM context with per-category limits, never a blind concat."""
    budget = budget or ContextBudget()
    return {
        "recent_conversation": (recent_conversation or [])[-budget.recent_conversation:],
        "user_facts": (user_facts or [])[: budget.user_facts],
        "entities": (entities or [])[: budget.entities],
        "project_knowledge": (project_knowledge or [])[: budget.project_knowledge],
        "tool_state": (tool_state or [])[: budget.tool_state],
    }
