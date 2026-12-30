"""Tests for the tool registry and filesystem tools."""
import asyncio
import pytest
from pathlib import Path
from silvia.tools.registry import ToolRegistry, ToolDefinition, get_tool_registry


@pytest.fixture
def registry():
    r = ToolRegistry()
    r.register_builtins()
    return r


# ── Registry ───────────────────────────────────────────────────────────────────

def test_all_builtin_tools_registered(registry):
    expected = {
        "read_file", "list_directory", "glob", "grep", "write_file", "edit_file",
        "execute_command", "process_status", "stop_process",
        "web_fetch", "web_search",
        "ask_user", "tool_search", "find_skill", "load_skill",
    }
    registered = {t.name for t in registry.list_tools()}
    assert expected.issubset(registered)


def test_tool_has_valid_schema(registry):
    for tool in registry.list_tools():
        schema = tool.to_openai_schema()
        assert schema["type"] == "function"
        assert "function" in schema
        assert "name" in schema["function"]
        assert "description" in schema["function"]
        assert "parameters" in schema["function"]


def test_tool_search_finds_relevant(registry):
    results = registry.search("file")
    names = [t.name for t in results]
    assert "read_file" in names or "write_file" in names or "edit_file" in names


def test_tool_search_no_results(registry):
    results = registry.search("zzzznonexistent")
    assert results == []


def test_schemas_for_subset(registry):
    schemas = registry.schemas_for(["read_file", "glob"])
    assert len(schemas) == 2
    names = {s["function"]["name"] for s in schemas}
    assert names == {"read_file", "glob"}


# ── Filesystem tools ───────────────────────────────────────────────────────────

@pytest.fixture
def tmp_workspace(tmp_path):
    """Set up a temp workspace with read/write permission."""
    import silvia.config as cfg
    old_read = cfg.FS_READ_ROOTS
    old_write = cfg.FS_WRITE_ROOTS
    cfg.FS_READ_ROOTS = [tmp_path]
    cfg.FS_WRITE_ROOTS = [tmp_path]
    # Reset the permission engine instance so it picks up new roots
    import silvia.permissions.engine as perm_mod
    perm_mod._instance = None
    yield tmp_path
    cfg.FS_READ_ROOTS = old_read
    cfg.FS_WRITE_ROOTS = old_write
    perm_mod._instance = None


def test_write_and_read_file(tmp_workspace):
    from silvia.tools.fs import write_file, read_file
    path = str(tmp_workspace / "test.txt")
    asyncio.run(write_file(path, "hello\nworld\n"))
    content = asyncio.run(read_file(path))
    assert "hello" in content
    assert "world" in content


def test_read_file_with_offset(tmp_workspace):
    from silvia.tools.fs import write_file, read_file
    path = str(tmp_workspace / "lines.txt")
    asyncio.run(write_file(path, "\n".join(str(i) for i in range(50))))
    content = asyncio.run(read_file(path, offset=10, limit=5))
    assert "11\t10" in content or "11" in content  # 0-indexed lines


def test_read_file_not_found(tmp_workspace):
    from silvia.tools.fs import read_file
    with pytest.raises(FileNotFoundError):
        asyncio.run(read_file(str(tmp_workspace / "nope.txt")))


def test_list_directory(tmp_workspace):
    from silvia.tools.fs import list_directory
    (tmp_workspace / "a.txt").write_text("x")
    (tmp_workspace / "subdir").mkdir()
    result = asyncio.run(list_directory(str(tmp_workspace)))
    assert "a.txt" in result
    assert "subdir" in result


def test_glob_finds_files(tmp_workspace):
    from silvia.tools.fs import write_file, glob_files
    asyncio.run(write_file(str(tmp_workspace / "foo.py"), "# python"))
    asyncio.run(write_file(str(tmp_workspace / "bar.py"), "# python"))
    asyncio.run(write_file(str(tmp_workspace / "baz.txt"), "text"))
    result = asyncio.run(glob_files("*.py", str(tmp_workspace)))
    assert "foo.py" in result
    assert "bar.py" in result
    assert "baz.txt" not in result


def test_grep_finds_pattern(tmp_workspace):
    from silvia.tools.fs import write_file, grep
    asyncio.run(write_file(str(tmp_workspace / "code.py"), "def hello():\n    pass\n"))
    result = asyncio.run(grep("def", str(tmp_workspace)))
    assert "def" in result


def test_edit_file_unique(tmp_workspace):
    from silvia.tools.fs import write_file, edit_file, read_file
    path = str(tmp_workspace / "edit_me.txt")
    asyncio.run(write_file(path, "foo bar baz"))
    result = asyncio.run(edit_file(path, "foo bar", "replaced"))
    assert "replaced" in result
    content = asyncio.run(read_file(path))
    assert "replaced" in content
    assert "foo bar" not in content


def test_edit_file_ambiguous_raises(tmp_workspace):
    from silvia.tools.fs import write_file, edit_file
    path = str(tmp_workspace / "dup.txt")
    asyncio.run(write_file(path, "foo\nfoo\n"))
    with pytest.raises(ValueError, match="matches 2"):
        asyncio.run(edit_file(path, "foo", "bar"))


def test_read_outside_roots_denied(tmp_workspace):
    from silvia.tools.fs import read_file
    from silvia.permissions.engine import PermissionError
    with pytest.raises(PermissionError):
        asyncio.run(read_file("C:\\Windows\\System32\\drivers\\etc\\hosts"))


# ── Tool execution via registry ────────────────────────────────────────────────

def test_registry_executes_read_file(tmp_workspace, registry):
    path = str(tmp_workspace / "reg_test.txt")
    (tmp_workspace / "reg_test.txt").write_text("content here")
    result = asyncio.run(registry.execute("read_file", {"path": path}))
    assert result.success
    assert "content here" in result.output


def test_registry_handles_unknown_tool(registry):
    result = asyncio.run(registry.execute("nonexistent_tool", {}))
    assert not result.success
    assert "Unknown tool" in result.error
