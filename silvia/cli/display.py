"""Terminal display helpers — simple ANSI formatting for a clean CLI."""
from __future__ import annotations

import sys

# Use ASCII separators when the terminal can't handle box-drawing chars
_SEP = "-"
try:
    _SEP.encode(sys.stdout.encoding or "ascii")
    _SEP = _SEP
except (UnicodeEncodeError, LookupError):
    pass

# ANSI codes
RESET   = "\033[0m"
BOLD    = "\033[1m"
DIM     = "\033[2m"
RED     = "\033[31m"
GREEN   = "\033[32m"
YELLOW  = "\033[33m"
BLUE    = "\033[34m"
CYAN    = "\033[36m"
WHITE   = "\033[37m"
GRAY    = "\033[90m"


def _ansi(code: str, text: str) -> str:
    # Plain text when piped, or when NO_COLOR / TERM=dumb asks for it (some SSH
    # clients and log capture); colours otherwise.
    import os
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return text
    return f"{code}{text}{RESET}"


def banner() -> None:
    print(_ansi(CYAN + BOLD, "SILVIA") + _ansi(DIM, " — local-first personal engineering agent"))
    print(_ansi(GRAY, "Type 'exit' or Ctrl+C to quit. Type '/help' for commands."))
    print()


def status(text: str) -> None:
    print(_ansi(GRAY, f"  · {text}"), flush=True)


def route_info(route: str, model: str) -> None:
    color = {
        "DIRECT": GRAY, "WORKER": BLUE, "ORCHESTRATOR": CYAN, "UNCERTAIN": YELLOW,
    }.get(route, WHITE)
    print(_ansi(color, f"  [{route}] {model}"), flush=True)


def tool_call(name: str, args_preview: str = "") -> None:
    print(_ansi(GRAY, f"  -> {name}({args_preview})"), flush=True)


def tool_result(name: str, result_preview: str, success: bool = True) -> None:
    color = GREEN if success else RED
    print(_ansi(color, f"  <- {name}: {result_preview[:80]}"), flush=True)


def error(text: str) -> None:
    print(_ansi(RED, f"  Error: {text}"), file=sys.stderr, flush=True)


def warn(text: str) -> None:
    print(_ansi(YELLOW, f"  Warning: {text}"), flush=True)


def info(text: str) -> None:
    print(_ansi(GRAY, f"  {text}"), flush=True)


def response_start() -> None:
    print(_ansi(CYAN, "SILVIA: "), end="", flush=True)


def response_chunk(text: str) -> None:
    print(text, end="", flush=True)


def response_end() -> None:
    print()
    print()


def section(title: str) -> None:
    print()
    print(_ansi(BOLD, title))
    print(_ansi(GRAY, _SEP * len(title)))


def table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(h), max((len(r[i]) for r in rows if i < len(r)), default=0)) for i, h in enumerate(headers)]
    header_line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    print(_ansi(BOLD, header_line))
    print(_ansi(GRAY, "  ".join(_SEP * w for w in widths)))
    for row in rows:
        print("  ".join((row[i] if i < len(row) else "").ljust(w) for i, w in enumerate(widths)))
