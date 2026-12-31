"""Filesystem tools — read, write, edit, search files."""
from __future__ import annotations

import difflib
import fnmatch
import os
import re
from pathlib import Path
from typing import Optional

from silvia.permissions import get_permission_engine


# Directories never worth searching: VCS metadata, dependencies, caches.
IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "dist", "build",
    ".next", ".cache", ".idea", ".vs",
}
MAX_LINE_CHARS = 2000      # a single very long line (minified JS, data) is cut here
READ_DEFAULT_LIMIT = 2000  # lines per read_file call


def _is_ignored(path: Path, base: Path) -> bool:
    try:
        parts = path.relative_to(base).parts
    except ValueError:
        parts = path.parts
    return any(part in IGNORED_DIRS for part in parts[:-1])


def _read_text_keep_newlines(p: Path) -> str:
    """Read text without translating CRLF, so edits can write it back unchanged."""
    with open(p, "r", encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def _write_text_exact(p: Path, text: str) -> None:
    """Write text byte-for-byte (no os.linesep translation on Windows)."""
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _looks_binary(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return b"\0" in f.read(8192)
    except OSError:
        return False


def _fix_missing_dirs(p: Path) -> Path | None:
    """Repair typos in directory names: 'silibra/benchmark/x.py' -> 'silvia/benchmark/x.py'.

    Walks down from the deepest existing ancestor, replacing each missing
    component by its single close match. None if any step is ambiguous.
    """
    parts = p.parts
    i = len(parts)
    while i > 0 and not Path(*parts[:i]).is_dir():
        i -= 1
    cur = Path(*parts[:i]) if i else Path(".")
    for part in parts[i:-1]:
        try:
            dirs = [e.name for e in cur.iterdir() if e.is_dir()]
        except OSError:
            return None
        exact = [d for d in dirs if d.lower() == part.lower()]
        close = exact or difflib.get_close_matches(part, dirs, n=2, cutoff=0.6)
        if len(close) != 1:
            return None
        cur = cur / close[0]
    return cur / parts[-1] if parts else None


def _suggest_paths(path: str) -> list[str]:
    """Close matches for a path that doesn't exist (typos, wrong extension, wrong case)."""
    p = Path(path)
    parent = p.parent if str(p.parent) not in ("", ".") else Path(".")
    if not parent.is_dir():
        fixed = _fix_missing_dirs(p)
        if fixed is None or fixed == p:
            return []
        if fixed.exists():
            return [str(fixed)]
        return _suggest_paths(str(fixed)) if fixed.parent.is_dir() else []
    try:
        names = [e.name for e in parent.iterdir()]
    except OSError:
        return []
    want = p.name.lower()
    stem = p.stem.lower()
    picks = [n for n in names if n.lower() == want]                        # case only
    picks += [n for n in names if Path(n).stem.lower() == stem]            # other extension
    picks += difflib.get_close_matches(p.name, names, n=3, cutoff=0.7)     # typos
    out: list[str] = []
    for n in picks:
        cand = str(parent / n) if str(parent) != "." else n
        if cand not in out and n != p.name:
            out.append(cand)
    return out[:3]


async def read_file(path: str, offset: int = 1, limit: int = READ_DEFAULT_LIMIT) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    p = Path(path)
    if not p.exists():
        hint = _suggest_paths(path)
        msg = f"File not found: {path}"
        if hint:
            msg += ". Did you mean: " + ", ".join(hint) + "?"
        raise FileNotFoundError(msg)
    if p.is_dir():
        raise IsADirectoryError(f"{path} is a directory; use list_directory to see its contents")
    if _looks_binary(p):
        raise ValueError(f"Cannot read binary file: {path}")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    start = max(1, int(offset or 1))       # 1-based, like the line numbers shown
    limit = max(1, int(limit or READ_DEFAULT_LIMIT))
    if total and start > total:
        raise ValueError(f"offset {start} is past the end of {path} ({total} lines)")
    chunk = lines[start - 1:start - 1 + limit]
    out = []
    for i, line in enumerate(chunk, start):
        if len(line) > MAX_LINE_CHARS:
            line = line[:MAX_LINE_CHARS] + f"... (line cut, {len(line)} chars)"
        out.append(f"{i}\t{line}")
    end = start + len(chunk) - 1
    result = "\n".join(out) if out else "(empty file)"
    if end < total:
        result += f"\n... (showing lines {start}-{end} of {total}; continue with offset={end + 1})"
    elif out:
        result += f"\n(end of file: {total} lines)"
    return result


async def list_directory(path: str = ".", max_items: int = 200) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    p = Path(path)
    if not p.exists():
        hint = _suggest_paths(path)
        raise FileNotFoundError(f"Directory not found: {path}"
                                + (f". Did you mean: {', '.join(hint)}?" if hint else ""))
    if not p.is_dir():
        raise NotADirectoryError(f"{path} is a file, not a directory; use read_file to read it")
    entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    items = []
    for entry in entries[:max_items]:
        if entry.is_dir():
            items.append(f"[dir]  {entry.name}/")
        else:
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            items.append(f"[file] {entry.name} ({size:,} bytes)")
    if len(entries) > max_items:
        items.append(f"... ({len(entries) - max_items} more items; raise max_items to see them)")
    return f"{p.resolve()}:\n" + ("\n".join(items) if items else "(empty directory)")


async def glob_files(pattern: str, base_path: str = ".", limit: int = 200) -> str:
    perm = get_permission_engine()
    perm.check_read(base_path)
    base = Path(base_path).resolve()
    if not base.is_dir():
        hint = _suggest_paths(base_path)
        raise FileNotFoundError(f"base_path is not a directory: {base_path}"
                                + (f". Did you mean: {', '.join(hint)}?" if hint else ""))
    clean_pattern = re.sub(r"^\*{1,2}/", "", pattern.replace("\\", "/"))
    matches: list[str] = []
    more = 0
    for m in sorted(base.rglob(clean_pattern)):
        if _is_ignored(m, base):
            continue
        try:
            perm.check_read(m)
        except Exception:
            continue
        if len(matches) < limit:
            matches.append(str(m.relative_to(base)))
        else:
            more += 1
    if not matches:
        return f"(no files match {pattern!r} under {base})"
    out = "\n".join(matches)
    if more:
        out += f"\n... ({more} more matches not shown; use a more specific pattern or base_path)"
    return out


async def grep(
    pattern: str, path: str = ".", file_glob: str = "*", context_lines: int = 0,
    ignore_case: bool = True, max_results: int = 200,
) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    base = Path(path).resolve()
    try:
        rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as e:
        raise ValueError(f"Invalid regex {pattern!r}: {e}. Escape special characters such as ( [ . *") from e
    results: list[str] = []
    hits = 0
    truncated = False

    if base.is_file():
        targets = [base]
    else:
        targets = (
            f for f in base.rglob("*")
            if f.is_file() and fnmatch.fnmatch(f.name, file_glob) and not _is_ignored(f, base)
        )

    for target in targets:
        if truncated:
            break
        try:
            perm.check_read(target)
            if target.stat().st_size > 5_000_000 or _looks_binary(target):
                continue
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue
        rel = target.name if base.is_file() else target.relative_to(base)
        for i, line in enumerate(lines):
            if not rx.search(line):
                continue
            hits += 1
            if hits > max_results:
                truncated = True
                break
            if context_lines:
                lo, hi = max(0, i - context_lines), min(len(lines), i + context_lines + 1)
                for j in range(lo, hi):
                    mark = ">" if j == i else " "
                    results.append(f"{rel}:{j+1}{mark} {lines[j][:MAX_LINE_CHARS]}")
                results.append("---")
            else:
                results.append(f"{rel}:{i+1}: {line[:MAX_LINE_CHARS]}")

    if not results:
        return f"(no matches for {pattern!r} under {base})"
    out = "\n".join(results)
    if truncated:
        out += (f"\n... (stopped after {max_results} matches; narrow the pattern, path or "
                "file_glob to see the rest)")
    return out


async def write_file(path: str, content: str) -> str:
    perm = get_permission_engine()
    perm.check_write(path)
    p = Path(path)
    existed = p.exists()
    if existed and p.is_dir():
        raise IsADirectoryError(f"{path} is a directory")
    # Keep an existing file's line-ending style; new files get LF.
    if existed and "\r\n" in _read_text_keep_newlines(p):
        content = content.replace("\r\n", "\n").replace("\n", "\r\n")
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_text_exact(p, content)
    n_lines = content.count("\n") + (0 if content.endswith("\n") or not content else 1)
    # The absolute path, so the model (and the next turn) can say where it is.
    return f"{'Overwrote' if existed else 'Created'} {p.resolve()} ({n_lines} lines, {len(content)} chars)"


# ── edit_file: exact replacement with forgiving matching ─────────────────────
# Matching tiers adapted from OpenCode's edit tool (MIT, (c) 2025 opencode,
# packages/core/src/tool/plugin/edit.ts @ 489521e): exact; then typographic
# characters normalised; then line-by-line ignoring trailing whitespace.

_TYPO = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " ",
})


def _find_spans(text: str, needle: str) -> list[tuple[int, int]]:
    spans, i = [], text.find(needle)
    while i != -1 and needle:
        spans.append((i, i + len(needle)))
        i = text.find(needle, i + len(needle))
    return spans


def _match_spans(text: str, old: str) -> tuple[list[tuple[int, int]], str]:
    """Locate old in text. Returns (spans in text, tier name)."""
    spans = _find_spans(text, old)
    if spans:
        return spans, "exact"
    # Tier 2: curly quotes / dashes / odd spaces. translate() keeps length, so
    # offsets in the normalised text are valid in the original.
    spans = _find_spans(text.translate(_TYPO), old.translate(_TYPO))
    if spans:
        return spans, "normalized-characters"
    # Tier 3: line by line, ignoring trailing whitespace (typography normalised too).
    old_lines = [l.rstrip().translate(_TYPO) for l in old.split("\n")]
    while old_lines and old_lines[-1] == "":
        old_lines.pop()
    if not old_lines:
        return [], ""
    lines = text.split("\n")
    starts, pos = [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    stripped = [l.rstrip().translate(_TYPO) for l in lines]
    n = len(old_lines)
    found = []
    for i in range(len(lines) - n + 1):
        if stripped[i:i + n] == old_lines:
            end = starts[i + n - 1] + len(lines[i + n - 1].rstrip("\r"))
            found.append((starts[i], end))
    return found, ("trailing-whitespace" if found else "")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _closest_lines(text: str, old: str, width: int = 6) -> str:
    """The region of the file that most resembles old, numbered like read_file."""
    lines = text.split("\n")
    first = next((l.strip() for l in old.split("\n") if l.strip()), "")
    if not first:
        return ""
    scores = [difflib.SequenceMatcher(None, first, l.strip()).ratio() for l in lines]
    if not scores or max(scores) < 0.5:
        return ""
    best = scores.index(max(scores))
    lo, hi = max(0, best - 1), min(len(lines), best + width)
    return "\n".join(f"{i+1}\t{lines[i].rstrip(chr(13))}" for i in range(lo, hi))


async def edit_file(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    perm.check_write(path)
    p = Path(path)
    if not p.exists():
        hint = _suggest_paths(path)
        raise FileNotFoundError(f"File not found: {path}"
                                + (f". Did you mean: {', '.join(hint)}?" if hint else "")
                                + " To create a new file use write_file.")
    if old_string == "":
        raise ValueError("old_string is empty. To create or fully replace a file use write_file.")
    if old_string == new_string:
        raise ValueError("old_string and new_string are identical; nothing to change.")

    raw = _read_text_keep_newlines(p)
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    old = old_string.replace("\r\n", "\n")
    new = new_string.replace("\r\n", "\n")

    spans, tier = _match_spans(text, old)
    if not spans:
        msg = (f"old_string not found in {path}. It must match the file exactly, including "
               "whitespace and indentation (do not include the line numbers shown by read_file).")
        if new and new in text:
            msg += " new_string is already in the file, so this edit may already be applied."
        else:
            near = _closest_lines(text, old)
            if near:
                msg += f"\nClosest lines in the file:\n{near}"
        raise ValueError(msg)
    if len(spans) > 1 and not replace_all:
        where = ", ".join(str(_line_of(text, a)) for a, _ in spans[:5])
        raise ValueError(
            f"old_string matches {len(spans)} locations in {path} (lines {where}). "
            "Include more surrounding lines to make it unique, or set replace_all=true."
        )

    targets = spans if replace_all else spans[:1]
    updated = text
    for a, b in reversed(targets):
        updated = updated[:a] + new + updated[b:]
    _write_text_exact(p, updated.replace("\n", "\r\n") if crlf else updated)

    diff = "".join(difflib.unified_diff(
        text.splitlines(keepends=True), updated.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}", n=2,
    ))
    note = "" if tier == "exact" else f" (matched after {tier} normalisation)"
    count = f"{len(targets)} replacements" if len(targets) > 1 else "1 replacement"
    return f"Edited {p.resolve()}: {count}{note}.\n{diff[:2000]}"


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="read_file",
        description=(
            "Read a text file. Each line is shown as '<line number><TAB><text>'; the "
            "numbers are not part of the file. Reads up to 2000 lines; for longer files "
            "continue with the offset given at the end of the output. Use list_directory "
            "for folders."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path, absolute or relative to the working directory"},
                "offset": {"type": "integer", "default": 1, "description": "Line number to start at (1 = first line)"},
                "limit": {"type": "integer", "default": 2000, "description": "Maximum number of lines to return"},
            },
            "required": ["path"],
        },
        handler=read_file,
        category="filesystem",
        tags=["read", "file", "fs"],
    ))
    registry.register(ToolDefinition(
        name="list_directory",
        description="List the files and subfolders of a folder (folders first). Use this to explore; use glob to find files by name pattern.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": ".", "description": "Directory path"},
                "max_items": {"type": "integer", "default": 200},
            },
            "required": [],
        },
        handler=list_directory,
        category="filesystem",
        tags=["directory", "ls", "list"],
    ))
    registry.register(ToolDefinition(
        name="glob",
        description=(
            "Find files by name pattern, searching subfolders recursively (e.g. '*.py', "
            "'test_*.py', 'config.*'). To find which file implements a component (\"the "
            "agent harness\"), try its name first ('*harness*'), then read the match to "
            "confirm. Skips .git, node_modules, virtualenvs and caches."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern like '*.py' or 'src/**/*.ts'"},
                "base_path": {"type": "string", "default": ".", "description": "Folder to search under"},
                "limit": {"type": "integer", "default": 200, "description": "Maximum paths to return"},
            },
            "required": ["pattern"],
        },
        handler=glob_files,
        category="filesystem",
        tags=["search", "find", "glob"],
    ))
    registry.register(ToolDefinition(
        name="grep",
        description=(
            "Search inside files for a regular expression; returns 'path:line: text' for "
            "each match. Use it to find where something is defined or used (e.g. "
            "'class Parser', 'def main'). Skips .git, node_modules, virtualenvs and "
            "binary files. Case-insensitive unless ignore_case is false."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression (escape ( [ . * to match them literally)"},
                "path": {"type": "string", "default": ".", "description": "File or folder to search"},
                "file_glob": {"type": "string", "default": "*", "description": "Only search files whose name matches, e.g. '*.py'"},
                "context_lines": {"type": "integer", "default": 0, "description": "Lines of context around each match"},
                "ignore_case": {"type": "boolean", "default": True},
                "max_results": {"type": "integer", "default": 200},
            },
            "required": ["pattern"],
        },
        handler=grep,
        category="filesystem",
        tags=["search", "grep", "find"],
    ))
    registry.register(ToolDefinition(
        name="write_file",
        description=(
            "Create a file, or replace a whole file's contents. Creates missing folders. "
            "To change part of an existing file use edit_file instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to create or overwrite"},
                "content": {"type": "string", "description": "Full file contents"},
            },
            "required": ["path", "content"],
        },
        handler=write_file,
        requires_permission=True,
        category="filesystem",
        tags=["write", "create", "file"],
    ))
    registry.register(ToolDefinition(
        name="edit_file",
        description=(
            "Replace text in an existing file. old_string must match the file exactly "
            "(read the file first; never include read_file's line numbers) and must be "
            "unique: include enough surrounding lines to identify the right spot, or set "
            "replace_all to change every occurrence. On failure the error shows the "
            "closest lines, so fix old_string and call again."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File to edit"},
                "old_string": {"type": "string", "description": "Exact existing text to replace"},
                "new_string": {"type": "string", "description": "Text to put in its place"},
                "replace_all": {"type": "boolean", "default": False, "description": "Replace every occurrence"},
            },
            "required": ["path", "old_string", "new_string"],
        },
        handler=edit_file,
        requires_permission=True,
        category="filesystem",
        tags=["edit", "replace", "modify"],
    ))
