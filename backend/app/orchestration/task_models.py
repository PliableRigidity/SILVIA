"""Typed contracts between request understanding, planning, and execution."""
from __future__ import annotations

from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class IntentName(str, Enum):
    DESKTOP_CONTROL = "desktop_control"
    WEB_RESEARCH = "web_research"
    INFRASTRUCTURE = "infrastructure"
    KNOWLEDGE = "knowledge"
    PRODUCTIVITY = "productivity"
    CONVERSATION = "conversation"
    DECISION = "decision"
    UNKNOWN = "unknown"


class EntityType(str, Enum):
    APPLICATION = "application"
    WEB_QUERY = "web_query"
    FILE = "file"
    PROJECT = "project"
    NODE = "node"
    SERVICE = "service"
    REFERENCE = "reference"
    UNKNOWN = "unknown"


class StepStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class TaskStatus(str, Enum):
    """Aggregate status for a whole multi-step task (Phase 8)."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL_FAILURE = "partial_failure"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class ResolvedIntent(BaseModel):
    name: IntentName
    confidence: float = Field(ge=0, le=1)
    source: str
    ambiguous: bool = False
    alternatives: list[IntentName] = Field(default_factory=list)


class EntityCandidate(BaseModel):
    canonical_id: str | None = None
    type: EntityType
    name: str
    confidence: float = Field(default=0.0, ge=0, le=1)
    source: str = "request_text"


class ResolvedEntity(BaseModel):
    type: EntityType
    name: str
    canonical_id: str | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    source: str = "request_text"
    aliases: list[str] = Field(default_factory=list)
    input_text: str | None = None
    ambiguity: bool = False
    candidates: list[EntityCandidate] = Field(default_factory=list)
    reference: str | None = None


class OutcomeStatus(str, Enum):
    """Explicit execution status. Never force an unknown truth into true/false."""

    NOT_ATTEMPTED = "not_attempted"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"
    BLOCKED = "blocked"
    REQUIRES_APPROVAL = "requires_approval"
    PARTIAL_FAILURE = "partial_failure"


class ExecutionOutcome(BaseModel):
    """Truth-preserving result of a single capability execution (Phase 6).

    An orchestration boundary must never return ``None`` to mean failure, no
    result, unknown, exception, or blocked. Those are represented explicitly here.
    """

    capability: str | None = None
    attempted: bool = False
    succeeded: bool | None = None
    status: OutcomeStatus = OutcomeStatus.NOT_ATTEMPTED
    error_code: str | None = None
    error_message: str | None = None
    raw_result: Any = None
    side_effects: list[dict[str, Any]] = Field(default_factory=list)
    verification_status: str = "not_run"
    verification_evidence: Any = None
    recoverable: bool = False
    retryable: bool = False

    # ── Explicit constructors so callers cannot accidentally use None ───────
    @classmethod
    def not_attempted(cls, capability: str | None = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=False, succeeded=None,
                   status=OutcomeStatus.NOT_ATTEMPTED, **kw)

    @classmethod
    def succeeded_outcome(cls, capability: str | None = None, raw_result: Any = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=True, succeeded=True,
                   status=OutcomeStatus.SUCCEEDED, raw_result=raw_result, **kw)

    @classmethod
    def failed(cls, capability: str | None = None, error_code: str | None = None,
               error_message: str | None = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=True, succeeded=False,
                   status=OutcomeStatus.FAILED, error_code=error_code,
                   error_message=error_message, **kw)

    @classmethod
    def unknown(cls, capability: str | None = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=True, succeeded=None,
                   status=OutcomeStatus.UNKNOWN, **kw)

    @classmethod
    def blocked(cls, capability: str | None = None, error_code: str | None = None,
                error_message: str | None = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=False, succeeded=False,
                   status=OutcomeStatus.BLOCKED, error_code=error_code,
                   error_message=error_message, **kw)

    @classmethod
    def requires_approval(cls, capability: str | None = None, **kw: Any) -> "ExecutionOutcome":
        return cls(capability=capability, attempted=False, succeeded=None,
                   status=OutcomeStatus.REQUIRES_APPROVAL, **kw)


class VerificationStatus(str, Enum):
    """Explicit postcondition verification result (Phase 7)."""

    VERIFIED = "verified"
    FAILED = "failed"
    NOT_SUPPORTED = "not_supported"
    NOT_REQUIRED = "not_required"
    UNKNOWN = "unknown"
    TIMED_OUT = "timed_out"


# Declared verification policy for a capability (Phase 7K).
VERIFICATION_REQUIRED = "verification_required"
VERIFICATION_OPTIONAL = "verification_optional"
VERIFICATION_NOT_REQUIRED = "verification_not_required"
VERIFICATION_NOT_SUPPORTED = "verification_not_supported"


class VerificationOutcome(BaseModel):
    """Result of checking whether the intended real-world state was achieved."""

    capability: str | None = None
    policy: str = VERIFICATION_NOT_REQUIRED
    status: VerificationStatus = VerificationStatus.NOT_REQUIRED
    attempted: bool = False
    evidence: Any = None
    detail: str | None = None
    duration_ms: float | None = None

    def trace_fields(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "verification_policy": self.policy,
            "verification_attempted": self.attempted,
            "verification_result": self.status.value,
            "verification_evidence": self.evidence,
            "verification_duration_ms": self.duration_ms,
        }


class StepCondition(BaseModel):
    """A deterministic guard evaluated before a step runs (Phase 8D).

    References a prior step's recorded state value and compares it. The step runs
    only when the condition holds; otherwise it is skipped (not failed).
    """

    when_step: str
    # Dotted path into the prior step's state dict (e.g. "running").
    field: str
    equals: Any = None
    not_equals: Any = None


class TaskStep(BaseModel):
    id: str
    action: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    entity_ids: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    condition: StepCondition | None = None
    status: StepStatus = StepStatus.PENDING
    outcome: ExecutionOutcome | None = None
    verification: VerificationOutcome | None = None
    failure_policy: str = "stop_dependents"
    retry_policy: str = "none"
    max_attempts: int = 1
    attempts: int = 0
    recoverable: bool = False


class TaskExecutionResult(BaseModel):
    """Structured result of executing a whole multi-step TaskPlan (Phase 8K)."""

    task_status: TaskStatus
    steps: list[dict[str, Any]] = Field(default_factory=list)
    successful_steps: list[str] = Field(default_factory=list)
    failed_steps: list[str] = Field(default_factory=list)
    blocked_steps: list[str] = Field(default_factory=list)
    skipped_steps: list[str] = Field(default_factory=list)
    verification_summary: dict[str, str] = Field(default_factory=dict)
    answer: str = ""


class TaskPlan(BaseModel):
    goal: str
    intent: ResolvedIntent
    entities: list[ResolvedEntity] = Field(default_factory=list)
    steps: list[TaskStep] = Field(default_factory=list)
    ambiguity: bool = False


class TaskRequest(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    trace_id: str | None = None
    session_id: str
    raw_text: str
    normalized_text: str
    pending_context: dict[str, Any] = Field(default_factory=dict)
    plan: TaskPlan

