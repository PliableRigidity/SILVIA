"""Phase 7 — postcondition verification.

Execution success ("the spawn/open call was accepted") is not the same as the
desired real-world state ("the application is observed running"). This module adds
explicit verification policies and an active verifier for the migrated capability
families, plus response-language helpers so SILVIA never overstates certainty.

Verification is deliberately conservative:

* A capability only claims the level it can actually confirm.
* When a check is not practical on this machine, the policy/result is
  ``not_supported`` — never silently treated as verified.
* A spawn that cannot be confirmed as a running process is ``unknown`` (the app
  may still be starting), never a false "verified running".
"""
from __future__ import annotations

import time
from typing import Any

from backend.app.orchestration.capability_registry import Capability, get_capability_registry
from backend.app.orchestration.task_models import (
    VERIFICATION_NOT_REQUIRED,
    VERIFICATION_NOT_SUPPORTED,
    VERIFICATION_OPTIONAL,
    VERIFICATION_REQUIRED,
    VerificationOutcome,
    VerificationStatus,
)


def classify_requirement(capability: Capability) -> str:
    """Derive the declared verification policy from descriptive metadata.

    Every capability resolves to exactly one of the four policy values.
    """
    policy = (capability.verifier_policy or "").lower()
    # Read-only inspection: the returned data is itself the result; there is no
    # separate real-world postcondition to confirm.
    if policy.startswith("read_only") or "read_only" in policy:
        return VERIFICATION_NOT_REQUIRED
    # Browser / explorer spawns and location opens cannot be meaningfully confirmed
    # through the OS APIs currently available.
    if "browser_spawn" in policy or "explorer_spawn" in policy or "not_content_verified" in policy:
        return VERIFICATION_NOT_SUPPORTED
    # Application launch / close have an observable process postcondition.
    if "process_or_window" in policy or "process_to_exit" in policy or "lifecycle" in policy:
        return VERIFICATION_REQUIRED
    if "spawn_only" in policy:
        # e.g. SSH terminal: only the terminal/ssh process launch is verifiable,
        # not authentication — treat as optional best-effort.
        return VERIFICATION_OPTIONAL
    if "transport" in policy or "not_independently_verified" in policy:
        return VERIFICATION_OPTIONAL
    return VERIFICATION_NOT_REQUIRED


# A process-presence checker: callable(target: str) -> bool | None (None = unknown).
# None means no synchronous checker is configured. It is intentionally OFF by
# default: a live, machine-wide process scan on every launch is slow and
# machine-dependent, and the desktop tool only tracks PIDs asynchronously. When no
# checker is configured we report UNKNOWN truthfully ("spawn accepted, running not
# confirmed") rather than overstate success or pay per-launch scan latency.
_PROCESS_CHECKER = None


def set_process_checker(fn) -> None:
    """Install a synchronous process-presence checker (opt-in / tests)."""
    global _PROCESS_CHECKER
    _PROCESS_CHECKER = fn


def reset_process_checker() -> None:
    global _PROCESS_CHECKER
    _PROCESS_CHECKER = None


def _verify_launch(target: str) -> VerificationOutcome:
    """Verify an application launch against a configured process checker."""
    started = time.perf_counter()
    if _PROCESS_CHECKER is None:
        return VerificationOutcome(
            policy=VERIFICATION_REQUIRED,
            status=VerificationStatus.UNKNOWN,
            attempted=True,
            detail="Spawn accepted; running process not confirmed synchronously.",
            duration_ms=(time.perf_counter() - started) * 1000,
        )
    try:
        running = _PROCESS_CHECKER(target)
    except Exception as exc:  # pragma: no cover - checker dependent
        return VerificationOutcome(
            policy=VERIFICATION_REQUIRED, status=VerificationStatus.UNKNOWN,
            attempted=True,
            detail=f"Process check raised: {type(exc).__name__}: {exc}",
            duration_ms=(time.perf_counter() - started) * 1000,
        )
    duration = (time.perf_counter() - started) * 1000
    if running is True:
        return VerificationOutcome(
            policy=VERIFICATION_REQUIRED, status=VerificationStatus.VERIFIED,
            attempted=True, evidence={"target": target, "running": True},
            detail=f"Process matching '{target}' observed running.", duration_ms=duration,
        )
    # Not observed running (False) or indeterminate (None): the spawn may still be
    # starting, so report UNKNOWN rather than fabricating success or failure.
    return VerificationOutcome(
        policy=VERIFICATION_REQUIRED, status=VerificationStatus.UNKNOWN,
        attempted=True, evidence={"target": target, "running": running},
        detail=f"Could not confirm a running process for '{target}'.", duration_ms=duration,
    )


async def verify_execution(
    runtime: Any, capability_name: str, response: Any, arguments: dict | None = None
) -> VerificationOutcome:
    """Compute the verification outcome for a completed registry execution.

    Active checks run only for ``verification_required`` capabilities; other
    policies record their declared status without a check.
    """
    registry = get_capability_registry()
    capability = registry.resolve(capability_name)
    if capability is None:
        return VerificationOutcome(
            capability=capability_name,
            policy=VERIFICATION_NOT_REQUIRED,
            status=VerificationStatus.NOT_REQUIRED,
        )
    policy = registry.verification_requirement(capability_name) or VERIFICATION_NOT_REQUIRED
    canonical = capability.name

    if policy == VERIFICATION_NOT_SUPPORTED:
        return VerificationOutcome(
            capability=canonical, policy=policy,
            status=VerificationStatus.NOT_SUPPORTED, attempted=False,
            detail="This action cannot be verified through available APIs.",
        )
    if policy == VERIFICATION_NOT_REQUIRED:
        return VerificationOutcome(
            capability=canonical, policy=policy,
            status=VerificationStatus.NOT_REQUIRED, attempted=False,
        )
    if policy == VERIFICATION_OPTIONAL:
        # Best-effort: we do not block or weaken the response; declare unknown.
        return VerificationOutcome(
            capability=canonical, policy=policy,
            status=VerificationStatus.UNKNOWN, attempted=False,
            detail="Verification is optional for this capability and was not performed.",
        )

    # verification_required
    if canonical in ("launch_application", "launch_registered_application"):
        target = ""
        if arguments:
            target = str(arguments.get("target") or arguments.get("name") or "")
        outcome = _verify_launch(target)
        outcome.capability = canonical
        return outcome
    if canonical == "close_application":
        # The legacy lifecycle tool rechecks process exit; trust its ok signal.
        ok = getattr(runtime, "_last_tool_ok", None)
        if ok is True:
            return VerificationOutcome(
                capability=canonical, policy=policy,
                status=VerificationStatus.VERIFIED, attempted=True,
                detail="Close lifecycle recheck reported the process exited.",
            )
        return VerificationOutcome(
            capability=canonical, policy=policy,
            status=VerificationStatus.UNKNOWN, attempted=True,
            detail="Could not confirm the application exited.",
        )
    # Required but no verifier implemented yet — be honest.
    return VerificationOutcome(
        capability=canonical, policy=policy,
        status=VerificationStatus.UNKNOWN, attempted=False,
        detail="Verification is required but not yet implemented for this capability.",
    )


def apply_verification_language(response: Any, verification: VerificationOutcome) -> Any:
    """Phase 7L: make the response reflect verification confidence, not overstate it."""
    if response is None:
        return response
    if verification.status == VerificationStatus.UNKNOWN and verification.attempted:
        note = " I couldn't verify that it's actually running, though."
        if note.strip() not in (response.answer or ""):
            response.answer = (response.answer or "").rstrip() + note
        response.payload = dict(response.payload)
        response.payload["verification_status"] = verification.status.value
        if hasattr(response, "confidence") and response.confidence is not None:
            response.confidence = min(response.confidence, 0.6)
    elif verification.status == VerificationStatus.NOT_SUPPORTED:
        response.payload = dict(response.payload)
        response.payload["verification_status"] = verification.status.value
    elif verification.status == VerificationStatus.VERIFIED:
        response.payload = dict(response.payload)
        response.payload["verification_status"] = verification.status.value
    return response
