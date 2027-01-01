"""The model's context, rebuilt from a stored session.

The store keeps the whole conversation. The model only ever gets a part of
it: the same history the live session would have had (tool exchanges with
their results shortened, /clear and /compact applied where they happened),
trimmed to a token budget so a long session never overflows the window.
Nothing here runs a tool: stored tool calls and results are context only.
"""
from __future__ import annotations

from typing import Any, Iterable

from silvia.inference.base import ChatMessage, ChatRole, ToolCall

INTERRUPTED_NOTE = "(Interrupted by the user before finishing.)"
EXITED_NOTE = "(Interrupted: SILVIA exited before this request finished. It was not run again.)"


# ── ChatMessage <-> JSON ──────────────────────────────────────────────────────

def message_to_dict(m: ChatMessage) -> dict[str, Any]:
    d: dict[str, Any] = {"role": m.role.value, "content": m.content or ""}
    if m.tool_calls:
        d["tool_calls"] = [{"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                           for tc in m.tool_calls]
    if m.tool_call_id:
        d["tool_call_id"] = m.tool_call_id
    if m.name:
        d["name"] = m.name
    return d


def message_from_dict(d: dict[str, Any]) -> ChatMessage:
    return ChatMessage(
        role=ChatRole(d["role"]), content=d.get("content") or "",
        tool_calls=[ToolCall(id=t["id"], name=t["name"], arguments=t.get("arguments") or {})
                    for t in d.get("tool_calls") or []],
        tool_call_id=d.get("tool_call_id"), name=d.get("name"))


# ── History operations (shared with the live Conversation) ────────────────────

def _user_indexes(history: list[ChatMessage]) -> list[int]:
    return [i for i, m in enumerate(history) if m.role == ChatRole.USER]


def compact_messages(history: list[ChatMessage], keep_turns: int = 4, clip: int = 200) -> list[ChatMessage]:
    """Keep the last ``keep_turns`` user turns; clip older tool results."""
    users = _user_indexes(history)
    if len(users) > keep_turns:
        history = history[users[-keep_turns]:] if keep_turns > 0 else []
    out = []
    for m in history:
        if m.tool_call_id and len(m.content or "") > clip:
            m = ChatMessage.tool_result(m.tool_call_id, m.content[:clip] + " [... compacted]", m.name or "")
        out.append(m)
    return out


def trim_messages(history: list[ChatMessage], max_messages: int) -> list[ChatMessage]:
    """Drop the oldest turns, cutting only at a user message so a tool call is
    never separated from its result (the server rejects that)."""
    if len(history) <= max_messages:
        return history
    start = len(history) - max_messages // 2
    for i in range(start, len(history)):
        if history[i].role == ChatRole.USER:
            return history[i:]
    return history[-1:]


def fit_budget(history: list[ChatMessage], budget_tokens: int) -> list[ChatMessage]:
    """Drop whole turns from the start until the history fits the budget; if
    the newest turn alone is still too big, clip its tool output."""
    from silvia.orchestration.harness import estimate_tokens
    while estimate_tokens(history) > budget_tokens:
        users = _user_indexes(history)
        if len(users) <= 1:
            return compact_messages(history, keep_turns=1, clip=200)
        history = history[users[1]:]
    return history


# ── Rebuilding from entries ───────────────────────────────────────────────────

def build_history(entries: Iterable, *, tool_chars: int = 600, max_messages: int = 60,
                  budget_tokens: int | None = None) -> list[ChatMessage]:
    """What the model knew at the end of the stored conversation.

    A finished turn contributes its request, its tool exchange and its reply;
    an interrupted one its request and a note saying it was interrupted (as
    the live session does); a failed one nothing (the live session didn't
    remember it either).
    """
    history: list[ChatMessage] = []
    turn: dict[str, Any] | None = None

    def close(status: str, reason: str = "") -> None:
        nonlocal history, turn
        if turn is None:
            return
        if status == "ok" and turn["reply"] is not None:
            history.append(ChatMessage.user(turn["user"]))
            for d in turn["messages"]:
                m = message_from_dict(d)
                if m.tool_call_id and len(m.content) > tool_chars:
                    m = ChatMessage.tool_result(m.tool_call_id, m.content[:tool_chars] + " [... shortened]",
                                                m.name or "")
                history.append(m)
            history.append(ChatMessage.assistant(turn["reply"]))
        elif status == "interrupted":
            history.append(ChatMessage.user(turn["user"]))
            history.append(ChatMessage.assistant(EXITED_NOTE if reason == "exited" else INTERRUPTED_NOTE))
        turn = None
        history = trim_messages(history, max_messages)

    for e in entries:
        if e.kind == "user":
            close("interrupted", "exited")      # a turn that never ended
            turn = {"user": e.text, "messages": [], "reply": None}
        elif e.kind == "message" and turn is not None:
            turn["messages"].append(e.data)
        elif e.kind == "assistant" and turn is not None:
            turn["reply"] = e.text
        elif e.kind == "turn_end":
            close(e.data.get("status", "ok"), e.data.get("reason", ""))
        elif e.kind == "marker":
            action = e.data.get("action")
            if action == "clear":
                history = []
            elif action == "compact":
                history = compact_messages(history, int(e.data.get("keep_turns", 4)),
                                           int(e.data.get("clip", 200)))
    close("interrupted", "exited")
    if budget_tokens:
        history = fit_budget(history, budget_tokens)
    return history
