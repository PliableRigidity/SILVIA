"""Filesystem tools — read, write, edit, search files."""
from __future__ import annotations

import difflib
import fnmatch
import os
import re
from pathlib import Path
from typing import Optional

from silvia.permissions import get_permission_engine


async def read_file(path: str, offset: int = 0, limit: int = 2000) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if not p.is_file():
        raise ValueError(f"Not a file: {path}")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    if offset:
        lines = lines[offset:]
    if limit:
        lines = lines[:limit]
    result = "\n".join(f"{i+offset+1}\t{l}" for i, l in enumerate(lines))
    if total > offset + limit:
        result += f"\n... ({total - offset - limit} more lines)"
    return result


async def list_directory(path: str = ".", max_items: int = 200) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Directory not found: {path}")
    if not p.is_dir():
        raise ValueError(f"Not a directory: {path}")
    items = []
    for entry in sorted(p.iterdir()):
        if entry.is_dir():
            items.append(f"[dir]  {entry.name}/")
        else:
            size = entry.stat().st_size
            items.append(f"[file] {entry.name} ({size:,} bytes)")
        if len(items) >= max_items:
            items.append(f"... ({sum(1 for _ in p.iterdir()) - max_items} more items)")
            break
    return "\n".join(items) if items else "(empty directory)"


async def glob_files(pattern: str, base_path: str = ".") -> str:
    perm = get_permission_engine()
    perm.check_read(base_path)
    base = Path(base_path).resolve()
    matches = []
    import re as _re
    clean_pattern = _re.sub(r"^\*{1,2}/", "", pattern)
    for m in sorted(base.rglob(clean_pattern)):
        try:
            perm.check_read(m)
            rel = m.relative_to(base)
            matches.append(str(rel))
        except Exception:
            pass
        if len(matches) >= 1000:
            matches.append("... (truncated)")
            break
    return "\n".join(matches) if matches else "(no matches)"


async def grep(pattern: str, path: str = ".", file_glob: str = "*", context_lines: int = 0) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    base = Path(path).resolve()
    rx = re.compile(pattern, re.IGNORECASE)
    results: list[str] = []

    if base.is_file():
        targets = [base]
    else:
        targets = [
            f for f in base.rglob("*")
            if f.is_file() and fnmatch.fnmatch(f.name, file_glob)
        ]

    for target in targets[:500]:
        try:
            perm.check_read(target)
            text = target.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            for i, line in enumerate(lines):
                if rx.search(line):
                    rel = target.relative_to(base) if not base.is_file() else target.name
                    if context_lines:
                        start = max(0, i - context_lines)
                        end = min(len(lines), i + context_lines + 1)
                        for j in range(start, end):
                            prefix = ">" if j == i else " "
                            results.append(f"{rel}:{j+1}{prefix} {lines[j]}")
                        results.append("---")
                    else:
                        results.append(f"{rel}:{i+1}: {line}")
        except Exception:
            pass
        if len(results) > 2000:
            results.append("... (truncated)")
            break

    return "\n".join(results) if results else "(no matches)"


async def write_file(path: str, content: str) -> str:
    perm = get_permission_engine()
    perm.check_write(path)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Written {len(content)} chars to {path}"


async def edit_file(path: str, old_string: str, new_string: str) -> str:
    perm = get_permission_engine()
    perm.check_read(path)
    perm.check_write(path)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    original = p.read_text(encoding="utf-8")
    count = original.count(old_string)
    if count == 0:
        raise ValueError(f"old_string not found in {path}")
    if count > 1:
        raise ValueError(
            f"old_string matches {count} locations in {path}. Provide more context to make it unique."
        )
    updated = original.replace(old_string, new_string, 1)
    p.write_text(updated, encoding="utf-8")
    diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True),
        updated.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=3,
    ))
    return f"Edit applied to {path}.\n{diff[:2000]}"


async def apply_patch(path: str, patch: str) -> str:
    """Apply a unified diff patch to a file."""
    perm = get_permission_engine()
    perm.check_write(path)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    original = p.read_text(encoding="utf-8").splitlines(keepends=True)
    import io
    result = list(difflib.restore(patch.splitlines(keepends=True), 2))
    if not result:
        raise ValueError("Failed to apply patch — empty result")
    p.write_text("".join(result), encoding="utf-8")
    return f"Patch applied to {path}"


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="read_file",
        description="Read a file's contents. Use offset/limit to read large files in chunks.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or relative file path"},
                "offset": {"type": "integer", "default": 0, "description": "Line to start from (0-indexed)"},
                "limit": {"type": "integer", "default": 2000, "description": "Max lines to return"},
            },
            "required": ["path"],
        },
        handler=read_file,
        category="filesystem",
        tags=["read", "file", "fs"],
    ))
    registry.register(ToolDefinition(
        name="list_directory",
        description="List contents of a directory showing files and subdirectories.",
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
        description="Find files matching a glob pattern (e.g. '**/*.py').",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern like '**/*.py'"},
                "base_path": {"type": "string", "default": ".", "description": "Root directory"},
            },
            "required": ["pattern"],
        },
        handler=glob_files,
        category="filesystem",
        tags=["search", "find", "glob"],
    ))
    registry.register(ToolDefinition(
        name="grep",
        description="Search file contents with a regex pattern. Returns matching lines with file:line.",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression"},
                "path": {"type": "string", "default": ".", "description": "File or directory to search"},
                "file_glob": {"type": "string", "default": "*", "description": "Filter files by name pattern"},
                "context_lines": {"type": "integer", "default": 0, "description": "Lines of context around match"},
            },
            "required": ["pattern"],
        },
        handler=grep,
        category="filesystem",
        tags=["search", "grep", "find"],
    ))
    registry.register(ToolDefinition(
        name="write_file",
        description="Create a new file or completely replace an existing file's contents.",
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
        description="Precisely replace a unique string in a file. Fails if old_string appears more than once.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File to edit"},
                "old_string": {"type": "string", "description": "Exact text to find (must be unique in file)"},
                "new_string": {"type": "string", "description": "Replacement text"},
            },
            "required": ["path", "old_string", "new_string"],
        },
        handler=edit_file,
        requires_permission=True,
        category="filesystem",
        tags=["edit", "replace", "modify"],
    ))
