"""The conversation viewport of the full-screen interface.

Finished output (the startup block, messages, tool lines, replies, command
output) is appended here as Rich renderables. Each item is rendered once for
the current width and kept as prompt_toolkit lines; a resize re-renders them
at the new width. The view shows the newest lines and follows new output,
unless the user has scrolled up: then it stays where they are until they
scroll back to the bottom.
"""
from __future__ import annotations

from typing import Any, Callable

from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.formatted_text.utils import split_lines
from prompt_toolkit.layout.controls import UIContent, UIControl
from prompt_toolkit.mouse_events import MouseEventType

BLANK = ""   # an item that is one empty line


class Transcript(UIControl):
    WHEEL_LINES = 3

    def __init__(self, render_ansi: Callable[[Any, int], str]) -> None:
        self._render = render_ansi
        self.items: list[Any] = []
        self._lines: list[list[tuple[str, str]]] = []
        self._width = 0
        self._rendered = 0     # items already in _lines
        self.offset = 0        # lines scrolled up from the bottom; 0 = follow new output
        self.height = 0        # rows shown at the last render
        self.total = 0         # lines at the last render

    # ── Content ───────────────────────────────────────────────────────────────

    def append(self, item: Any) -> None:
        self.items.append(item)

    def clear(self) -> None:
        """Empty the view (a new or resumed session starts a fresh screen)."""
        self.items, self._lines, self._rendered, self.offset = [], [], 0, 0

    def lines(self, width: int) -> list[list[tuple[str, str]]]:
        if width != self._width:
            self._width, self._lines, self._rendered = width, [], 0
        for item in self.items[self._rendered:]:
            text = "" if item is BLANK else self._render(item, width)
            self._lines.extend(split_lines(to_formatted_text(ANSI(text))))
        self._rendered = len(self.items)
        return self._lines

    # ── Scrolling ─────────────────────────────────────────────────────────────

    def _max_offset(self) -> int:
        return max(0, self.total - self.height)

    def scroll(self, lines: int) -> None:
        """Positive scrolls up (towards older output)."""
        self.offset = max(0, min(self.offset + lines, self._max_offset()))

    def page(self, pages: int) -> None:
        self.scroll(pages * max(1, self.height - 2))

    def to_top(self) -> None:
        self.offset = self._max_offset()

    def to_bottom(self) -> None:
        self.offset = 0

    @property
    def hidden_above(self) -> int:
        return max(0, self.total - self.offset - self.height)

    # ── UIControl ─────────────────────────────────────────────────────────────

    def is_focusable(self) -> bool:
        return False

    def create_content(self, width: int, height: int) -> UIContent:
        resized = width != self._width
        lines = self.lines(width)
        total = len(lines)
        if self.offset and not resized and total > self.total:
            self.offset += total - self.total    # keep the same lines in view
        self.total, self.height = total, height
        self.offset = max(0, min(self.offset, self._max_offset()))
        end = total - self.offset
        view = lines[max(0, end - height):end]
        return UIContent(get_line=lambda i: view[i], line_count=len(view), show_cursor=False)

    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.SCROLL_UP:
            self.scroll(self.WHEEL_LINES)
            return None
        if mouse_event.event_type == MouseEventType.SCROLL_DOWN:
            self.scroll(-self.WHEEL_LINES)
            return None
        return NotImplemented
