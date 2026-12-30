"""Interactive chat session — the main REPL loop."""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Optional

from silvia.inference.base import ChatMessage
from silvia.inference.model_manager import get_model_manager
from silvia.inference.model_registry import ModelRole
from silvia.orchestration.harness import Harness
from silvia.orchestration.task import Task
from silvia.routing.router import RouteCategory, get_router

log = logging.getLogger(__name__)


class ChatSession:
    def __init__(self):
        self._mm = get_model_manager()
        self._harness = Harness(model_manager=self._mm)
        self._router = get_router()
        self._history: list[ChatMessage] = []
        self._system_prompt = self._build_system_prompt()

    def _build_system_prompt(self) -> str:
        return (
            "You are SILVIA, a local-first personal engineering agent. "
            "You have access to tools for reading and writing files, executing commands, "
            "searching repositories, and browsing the web. "
            "You are running on the user's machine — be direct, accurate, and practical. "
            "Never invent facts. If you cannot do something, say so clearly. "
            "Use tools when needed to answer accurately rather than guessing."
        )

    async def run(self) -> None:
        from silvia.cli import display as d

        d.banner()

        # Check model availability once at startup
        d.status("Checking inference backends...")
        availability = await self._mm.check_all()
        online = [role for role, ok in availability.items() if ok]
        if not online:
            d.warn("No inference backends are reachable. Start a model server first.")
            d.info("  Ornith (PolyStrata): run scripts/start_polystrata.bat")
            d.info("  Worker (llama.cpp): run scripts/start_worker.bat")
            d.info("  Then restart SILVIA.")
            d.info("Continuing in offline mode (tool execution only).")
        else:
            d.status(f"Online: {', '.join(r.value for r in online)}")

        print()

        while True:
            try:
                user_input = await self._get_input()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.")
                break

            if not user_input.strip():
                continue

            # Built-in commands
            if user_input.strip().lower() in ("exit", "quit", "/exit", "/quit"):
                print("Goodbye.")
                break
            if user_input.strip().lower() == "/help":
                self._print_help()
                continue
            if user_input.strip().lower() == "/clear":
                self._history.clear()
                d.info("Conversation cleared.")
                continue
            if user_input.strip().lower() == "/status":
                await self._show_status()
                continue

            await self._process(user_input.strip())

        await self._mm.close_all()

    async def _get_input(self) -> str:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, lambda: input("You: ").strip())

    async def _process(self, text: str) -> None:
        from silvia.cli import display as d

        # Route the request
        try:
            route = await self._router.route_with_llm(text)
        except Exception:
            route = self._router.route(text)

        # Handle direct responses without model
        if route.category == RouteCategory.DIRECT:
            self._history.append(ChatMessage.user(text))
            response = self._direct_response(text)
            d.response_start()
            d.response_chunk(response)
            d.response_end()
            self._history.append(ChatMessage.assistant(response))
            return

        # Determine model tier
        if route.category == RouteCategory.ORCHESTRATOR and self._mm.is_available(ModelRole.ORCHESTRATOR):
            model_role = ModelRole.ORCHESTRATOR
            model_name = "Ornith"
        elif self._mm.is_available(ModelRole.WORKER):
            model_role = ModelRole.WORKER
            model_name = "Worker"
        else:
            d.error("No model available. Start a model server.")
            return

        d.route_info(route.category.value, model_name)

        # Build messages with history
        messages = [ChatMessage.system(self._system_prompt)] + self._history + [ChatMessage.user(text)]

        task = Task(objective=text)
        response_parts: list[str] = []

        d.response_start()

        stream_ok = False
        try:
            async for chunk in self._harness.stream_run(
                task, messages, model_role=model_role
            ):
                d.response_chunk(chunk)
                response_parts.append(chunk)
            stream_ok = True
        except Exception as e:
            d.response_end()
            log.warning("Streaming failed (%s), falling back to non-streaming", e)
            # Non-streaming fallback — fresh task so the harness doesn't see a
            # double-start, but reuse the same message history.
            from silvia.orchestration.task import Task as _Task
            fallback_task = _Task(objective=text)
            try:
                result = await self._harness.run(fallback_task, messages, model_role=model_role)
                d.response_start()
                d.response_chunk(result)
                response_parts = [result]
                stream_ok = True
            except Exception as e2:
                d.error(f"Model error: {e2}")
                return

        d.response_end()

        full_response = "".join(response_parts)
        self._history.append(ChatMessage.user(text))
        self._history.append(ChatMessage.assistant(full_response))

        # Compact history if it gets too long
        if len(self._history) > 40:
            self._history = self._history[-20:]

    def _direct_response(self, text: str) -> str:
        t = text.lower()
        if any(w in t for w in ("hi", "hello", "hey", "howdy", "greetings")):
            return "Hello! How can I help you today?"
        if "good morning" in t:
            return "Good morning! Ready to help."
        if "good afternoon" in t:
            return "Good afternoon! What can I do for you?"
        if "good evening" in t:
            return "Good evening! How can I help?"
        if "thank" in t:
            return "You're welcome!"
        if "bye" in t:
            return "Goodbye!"
        return "I'm here — what do you need?"

    def _print_help(self) -> None:
        from silvia.cli import display as d
        d.section("SILVIA Commands")
        print("  /help    — this help message")
        print("  /clear   — clear conversation history")
        print("  /status  — show model and tool status")
        print("  /exit    — quit SILVIA")
        print()
        print("  Run 'silvia doctor' for full system diagnostics.")
        print()

    async def _show_status(self) -> None:
        from silvia.cli import display as d
        availability = await self._mm.check_all()
        d.section("Status")
        for role, ok in availability.items():
            icon = "OK" if ok else "--"
            spec = self._mm.registry().get(role)
            print(f"  [{icon}] {role.value}: {spec.display_name}")
        print()
