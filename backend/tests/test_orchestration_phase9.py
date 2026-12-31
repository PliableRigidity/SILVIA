"""Phase 9 — memory provenance and context hygiene.

All tests run against an isolated temporary SQLite database (no real-world side
effects on the user's data).
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import backend.memory.database as database
from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration import memory_provenance as MP
from backend.app.orchestration.memory_provenance import (
    ContextBudget,
    MemoryItem,
    MemorySource,
    ProvenanceMemory,
    build_bounded_context,
    extract_structured_fact,
    resolve_deictic,
)
from backend.memory.memory_service import MemoryService
from backend.app.services.conversation_service import ConversationService


@pytest.fixture(autouse=True)
def _temp_db(tmp_path, monkeypatch):
    db_file = tmp_path / "phase9.db"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.init_db()
    MP._provenance_memory = None
    yield
    MP._provenance_memory = None


def _service() -> ConversationService:
    return ConversationService(memory_service=MemoryService())


# ── 9A/9B: provenance + structured facts ─────────────────────────────────────

def test_memory_item_carries_provenance():
    item = MemoryItem(relation="favorite_car", object="BMW E46")
    assert item.source == MemorySource.USER_STATEMENT.value
    assert item.confidence == 1.0


def test_extract_structured_fact():
    item = extract_structured_fact("my favourite test car is an E46")
    assert item is not None
    assert item.relation == "favourite_test_car"
    assert item.object == "an E46"


def test_structured_fact_roundtrip():
    pmem = ProvenanceMemory()
    pmem.record_user_fact("favorite_car", "BMW E46", session_id="s1")
    recall = pmem.recall("favorite_car", session_id="s1")
    assert recall.status == "found"
    assert recall.value == "BMW E46"


# ── 9C: deictic resolution ───────────────────────────────────────────────────

def test_resolve_deictic_with_referent():
    resolved, err = resolve_deictic("that", {"last_rememberable": "my car is an E46"})
    assert resolved == "my car is an E46"
    assert err is None


def test_resolve_deictic_without_referent_refuses():
    resolved, err = resolve_deictic("that", {})
    assert resolved is None
    assert err == "ambiguous_referent"


# ── 9D: assistant replies are not factual memory ─────────────────────────────

def test_assistant_reply_excluded_from_factual_recall():
    pmem = ProvenanceMemory()
    pmem.record_assistant_reply("project_status", "the rover is finished (false)", session_id="s1")
    recall = pmem.recall("project_status", session_id="s1", factual_only=True)
    assert recall.status == "no_result"  # not surfaced as fact
    # But it is retrievable when explicitly including non-factual sources.
    loose = pmem.recall("project_status", session_id="s1", factual_only=False)
    assert loose.status == "found"
    assert loose.items[0].source == MemorySource.ASSISTANT_RESPONSE.value


# ── 9E: tool observations are ephemeral/timestamped ──────────────────────────

def test_tool_observation_has_source_and_ttl_expiry():
    pmem = ProvenanceMemory()
    pmem.record_tool_observation("ha_state", "running", session_id="s1", ttl=300.0)
    fresh = pmem.recall("ha_state", session_id="s1")
    assert fresh.status == "found"
    assert fresh.items[0].source == MemorySource.TOOL_RESULT.value
    assert fresh.items[0].updated_at is not None

    # Expired observation is not returned.
    pmem.record_tool_observation("stale_state", "x", session_id="s1", ttl=-1.0)
    assert pmem.recall("stale_state", session_id="s1").status == "no_result"


# ── 9H: session isolation ─────────────────────────────────────────────────────

def test_session_isolation():
    pmem = ProvenanceMemory()
    pmem.record_user_fact("active_project", "rover", session_id="s1")
    pmem.record_user_fact("active_project", "drone", session_id="s2")
    assert pmem.recall("active_project", session_id="s1").value == "rover"
    assert pmem.recall("active_project", session_id="s2").value == "drone"


# ── 9I: truthful persistence ─────────────────────────────────────────────────

def test_persistence_failure_is_not_claimed_as_saved(monkeypatch):
    pmem = ProvenanceMemory()

    def _boom(**_kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(database, "set_memory_fact", _boom)
    result = pmem.record_user_fact("favorite_car", "E46", session_id="s1")
    assert result.saved is False
    assert "disk full" in result.error


def test_handle_memory_command_reports_save_failure(monkeypatch):
    async def scenario():
        service = _service()

        def _boom(**_kw):
            raise RuntimeError("disk full")

        monkeypatch.setattr(database, "set_memory_fact", _boom)
        resp = service._handle_memory_command(
            AssistantRequest(query="remember that my favorite car is an E46", session_id="s1")
        )
        assert resp is not None
        assert "couldn't save" in resp.answer.lower()

    asyncio.run(scenario())


# ── 9J: provider failure vs no result ────────────────────────────────────────

def test_provider_failure_differs_from_no_result(monkeypatch):
    pmem = ProvenanceMemory()
    # Genuine miss.
    assert pmem.recall("nonexistent", session_id="s1").status == "no_result"

    # Provider failure.
    def _boom(**_kw):
        raise RuntimeError("db offline")

    monkeypatch.setattr(database, "get_memory_facts", _boom)
    failed = pmem.recall("anything", session_id="s1")
    assert failed.status == "provider_failed"
    assert "db offline" in failed.error


# ── end-to-end memory command ────────────────────────────────────────────────

def test_end_to_end_remember_and_recall():
    service = _service()
    save = service._handle_memory_command(
        AssistantRequest(query="remember that my favorite car is an E46", session_id="s1")
    )
    assert "noted" in save.answer.lower()
    recall = service._handle_memory_command(
        AssistantRequest(query="what's my favorite car", session_id="s1")
    )
    assert "E46" in recall.answer


def test_end_to_end_ambiguous_deictic_not_stored():
    service = _service()
    resp = service._handle_memory_command(
        AssistantRequest(query="remember that", session_id="s_new")
    )
    assert resp is not None
    assert "refers to" in resp.answer.lower() or "what" in resp.title.lower()
    # Nothing about the literal word "that" should be stored.
    assert ProvenanceMemory().recall("note", session_id="s_new").status == "no_result"


# ── 9K: bounded context ──────────────────────────────────────────────────────

def test_bounded_context_enforces_limits():
    ctx = build_bounded_context(
        recent_conversation=list(range(100)),
        user_facts=list(range(100)),
        entities=list(range(100)),
        project_knowledge=list(range(100)),
        tool_state=list(range(100)),
        budget=ContextBudget(),
    )
    assert len(ctx["recent_conversation"]) == 6
    assert len(ctx["user_facts"]) == 5
    assert len(ctx["entities"]) == 5
    assert len(ctx["project_knowledge"]) == 3
    assert len(ctx["tool_state"]) == 3
