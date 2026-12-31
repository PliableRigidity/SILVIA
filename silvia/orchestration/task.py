"""Task models — structured task lifecycle tracking."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class TaskStatus(str, Enum):
    PENDING = "pending"
    ROUTING = "routing"
    PLANNING = "planning"
    RUNNING = "running"
    DELEGATED = "delegated"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentRole(str, Enum):
    ORCHESTRATOR = "orchestrator"
    WORKER = "worker"
    ROUTER = "router"
    CUSTOM = "custom"


@dataclass
class SubagentConfig:
    role: AgentRole
    objective: str
    system_instructions: str = ""
    tools_allowed: list[str] = field(default_factory=list)
    working_directory: str = "."
    max_tokens_budget: int = 50000
    max_tool_calls: int = 20
    timeout_seconds: int = 120
    output_format: str = "text"
    model_role: str = ""  # maps to ModelRole
    parent_id: Optional[str] = None


@dataclass
class ToolCallRecord:
    tool_name: str
    arguments: dict[str, Any]
    result: Any
    success: bool
    duration_ms: float
    error: Optional[str] = None
    # True when the call itself was malformed (unknown tool, bad arguments),
    # as opposed to a valid call whose execution failed.
    invalid: bool = False


@dataclass
class Task:
    task_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    objective: str = ""
    context: str = ""
    status: TaskStatus = TaskStatus.PENDING
    agent_role: AgentRole = AgentRole.WORKER
    parent_task_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    result: Optional[str] = None
    error: Optional[str] = None
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    model_calls: int = 0
    # Token accounting (as reported by the inference server).
    prompt_tokens: int = 0
    completion_tokens: int = 0
    peak_prompt_tokens: int = 0
    escalated: bool = False
    verification_passed: Optional[bool] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def start(self) -> None:
        self.started_at = time.time()
        self.status = TaskStatus.RUNNING

    def complete(self, result: str) -> None:
        self.result = result
        self.completed_at = time.time()
        self.status = TaskStatus.COMPLETED

    def fail(self, error: str) -> None:
        self.error = error
        self.completed_at = time.time()
        self.status = TaskStatus.FAILED

    @property
    def duration_seconds(self) -> float:
        if self.started_at and self.completed_at:
            return self.completed_at - self.started_at
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "objective": self.objective,
            "status": self.status.value,
            "agent_role": self.agent_role.value,
            "model_calls": self.model_calls,
            "tool_calls": len(self.tool_calls),
            "files_modified": self.files_modified,
            "escalated": self.escalated,
            "duration_seconds": round(self.duration_seconds, 2),
            "error": self.error,
        }
