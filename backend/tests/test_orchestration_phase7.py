"""Phase 7 — postcondition verification.

Execution success is not the same as achieved real-world state. These tests pin
the verification policy for every registry capability, the distinction between a
spawn being accepted and a process being observed, the not-supported contract for
un-confirmable actions, the missing-`ok` HTTP contract, and response language that
never overstates certainty.
"""
from __future__ import annotations

import asyncio
from types import MethodType

import pytest

from backend.app.models.assistant import AssistantRequest
from backend.app.orchestration import verification as V
from backend.app.orchestration.capability_registry import get_capability_registry
from backend.app.orchestration.task_models import (
    VERIFICATION_NOT_REQUIRED,
    VERIFICATION_NOT_SUPPORTED,
    VERIFICATION_OPTIONAL,
    VERIFICATION_REQUIRED,
    VerificationOutcome,
    VerificationStatus,
)
from backend.app.services.conversation_service import ConversationService


_POLICIES = {
    VERIFICATION_REQUIRED,
    VERIFICATION_OPTIONAL,
    VERIFICATION_NOT_REQUIRED,
    VERIFICATION_NOT_SUPPORTED,
}


@pytest.fixture(autouse=True)
def _clean_checker():
    V.reset_process_checker()
    yield
    V.reset_process_checker()


# ── 7K: every registry capability declares exactly one of the four policies ──

def test_every_capability_declares_a_verification_policy():
    registry = get_capability_registry()
    for name in registry.names():
        policy = registry.verification_requirement(name)
        assert policy in _POLICIES, f"{name} -> {policy}"


def test_declared_policies_match_capability_semantics():
    registry = get_capability_registry()
    assert registry.verification_requirement("launch_application") == VERIFICATION_REQUIRED
    assert registry.verification_requirement("open_url") == VERIFICATION_NOT_SUPPORTED
    assert registry.verification_requirement("list_applications") == VERIFICATION_NOT_REQUIRED


# ── 7C: app spawn is not automatically verified running ──────────────────────

def test_launch_without_checker_is_unknown_not_verified():
    async def scenario():
        out = await V.verify_execution(
            ConversationService(), "launch_application", object(), {"target": "Fusion 360"}
        )
        assert out.status == VerificationStatus.UNKNOWN
        assert out.attempted is True
        assert out.policy == VERIFICATION_REQUIRED

    asyncio.run(scenario())


def test_launch_with_checker_process_found_is_verified():
    async def scenario():
        V.set_process_checker(lambda target: True)
        out = await V.verify_execution(
            ConversationService(), "launch_application", object(), {"target": "Fusion 360"}
        )
        assert out.status == VerificationStatus.VERIFIED
        assert out.evidence["running"] is True

    asyncio.run(scenario())


def test_launch_with_checker_process_absent_is_unknown_not_failed():
    async def scenario():
        V.set_process_checker(lambda target: False)
        out = await V.verify_execution(
            ConversationService(), "launch_application", object(), {"target": "Ghost"}
        )
        # Absent != failed: the app may still be starting. Never a false "verified".
        assert out.status == VerificationStatus.UNKNOWN

    asyncio.run(scenario())


def test_launch_checker_error_is_unknown():
    async def scenario():
        def _boom(_target):
            raise RuntimeError("scan failed")

        V.set_process_checker(_boom)
        out = await V.verify_execution(
            ConversationService(), "launch_application", object(), {"target": "X"}
        )
        assert out.status == VerificationStatus.UNKNOWN

    asyncio.run(scenario())


# ── 7D: URL / location opens are not verifiable ──────────────────────────────

def test_open_url_verification_not_supported():
    async def scenario():
        out = await V.verify_execution(
            ConversationService(), "open_url", object(), {"url": "https://example.com"}
        )
        assert out.status == VerificationStatus.NOT_SUPPORTED
        assert out.attempted is False

    asyncio.run(scenario())


def test_read_only_capability_not_required():
    async def scenario():
        out = await V.verify_execution(
            ConversationService(), "list_applications", object(), {}
        )
        assert out.status == VerificationStatus.NOT_REQUIRED

    asyncio.run(scenario())


# ── 7L: response language reflects verification confidence ───────────────────

def test_response_language_unknown_adds_caution():
    class _R:
        def __init__(self):
            self.answer = "Opened Fusion."
            self.payload = {}
            self.confidence = 0.95

    resp = _R()
    ver = VerificationOutcome(
        capability="launch_application", policy=VERIFICATION_REQUIRED,
        status=VerificationStatus.UNKNOWN, attempted=True,
    )
    out = V.apply_verification_language(resp, ver)
    assert "couldn't verify" in out.answer.lower()
    assert out.confidence <= 0.6
    assert out.payload["verification_status"] == "unknown"


def test_response_language_verified_is_not_cautioned():
    class _R:
        def __init__(self):
            self.answer = "Opened Fusion."
            self.payload = {}
            self.confidence = 0.95

    resp = _R()
    ver = VerificationOutcome(
        capability="launch_application", policy=VERIFICATION_REQUIRED,
        status=VerificationStatus.VERIFIED, attempted=True,
    )
    out = V.apply_verification_language(resp, ver)
    assert "couldn't verify" not in out.answer.lower()
    assert out.payload["verification_status"] == "verified"


# ── end-to-end: a launch through _run_tool reflects verification ─────────────

def test_end_to_end_launch_reports_unverified(monkeypatch):
    async def scenario():
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": f"Opened {target}"},
        )
        resp = await service._run_tool(
            "launch_application", {"target": "Fusion 360", "modifier": ""}
        )
        assert resp is not None
        assert resp.payload.get("verification_status") == "unknown"
        assert "couldn't verify" in resp.answer.lower()

    asyncio.run(scenario())


def test_end_to_end_launch_verified_when_checker_confirms(monkeypatch):
    async def scenario():
        service = ConversationService()
        monkeypatch.setattr(
            "backend.app.tools.desktop_tool.open_target",
            lambda target, modifier="": {"ok": True, "summary": f"Opened {target}"},
        )
        V.set_process_checker(lambda target: True)
        resp = await service._run_tool(
            "launch_application", {"target": "Fusion 360", "modifier": ""}
        )
        assert resp.payload.get("verification_status") == "verified"
        assert "couldn't verify" not in resp.answer.lower()

    asyncio.run(scenario())


# ── 7G: missing HTTP `ok` is not treated as success ──────────────────────────

def test_missing_ok_capability_result_is_failure(monkeypatch):
    async def scenario():
        service = ConversationService()

        # No registered match -> skip the confirmation gate and execute directly.
        class _Registry:
            def find_capability(self, *_a, **_k):
                return []

        monkeypatch.setattr(
            "backend.app.services.service_registry.ServiceRegistry",
            lambda: _Registry(),
        )

        class _Executor:
            async def execute(self, *_a, **_k):
                # Result omits an explicit boolean 'ok' entirely.
                return {"summary": "did something, maybe"}

        monkeypatch.setattr(
            "backend.app.services.capability_executor.CapabilityExecutor",
            lambda: _Executor(),
        )

        resp = await service._run_tool(
            "execute_registered_service_capability",
            {"capability": "system.restart", "node": "", "args": {}},
        )
        # Missing ok must become a truthful failure, never optimistic success.
        assert resp is not None
        assert resp.payload.get("execution_failed") is True or "failed" in resp.title.lower()

    asyncio.run(scenario())
