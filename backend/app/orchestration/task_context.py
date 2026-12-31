"""Request-local access to the typed task during legacy compatibility."""
from __future__ import annotations

from contextvars import ContextVar, Token

from backend.app.orchestration.task_models import TaskRequest


_current_task: ContextVar[TaskRequest | None] = ContextVar(
    "silvia_current_task", default=None
)


def set_current_task(task: TaskRequest) -> Token:
    return _current_task.set(task)


def get_current_task() -> TaskRequest | None:
    return _current_task.get()


def reset_current_task(token: Token) -> None:
    _current_task.reset(token)

