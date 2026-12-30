"""Tests for the permission enforcement system."""
import pytest
from pathlib import Path
from silvia.permissions.engine import PermissionEngine, PermissionError


@pytest.fixture
def perm(tmp_path):
    return PermissionEngine(read_roots=[tmp_path], write_roots=[tmp_path], auto_approve=True)


def test_read_allowed_in_root(perm, tmp_path):
    perm.check_read(tmp_path / "file.txt")  # Should not raise


def test_read_denied_outside_root(perm, tmp_path):
    with pytest.raises(PermissionError):
        perm.check_read(Path("C:/Windows/System32/config/SAM"))


def test_write_allowed_in_root(perm, tmp_path):
    perm.check_write(tmp_path / "output.txt")


def test_write_denied_outside_root(perm, tmp_path):
    with pytest.raises(PermissionError):
        perm.check_write(Path("C:/Windows/evil.txt"))


def test_write_blocked_for_credentials(perm, tmp_path):
    with pytest.raises(PermissionError):
        perm.check_write(tmp_path / ".env")


def test_dangerous_command_blocked(perm):
    with pytest.raises(PermissionError):
        perm.check_command("rm -rf /")


def test_dangerous_del_blocked(perm):
    with pytest.raises(PermissionError):
        perm.check_command("del /s /f /q C:\\")


def test_safe_command_allowed(perm):
    perm.check_command("python --version")
    perm.check_command("git status")
    perm.check_command("echo hello")


def test_path_traversal_blocked(perm, tmp_path):
    with pytest.raises(PermissionError):
        perm.check_path_traversal(tmp_path, "../../../Windows/System32")


def test_path_traversal_allowed(perm, tmp_path):
    result = perm.check_path_traversal(tmp_path, "subdir/file.txt")
    assert str(tmp_path) in str(result)


def test_audit_log_records_operations(perm, tmp_path):
    perm.record("test_tool", "test action", "ok", True)
    log = perm.audit_log()
    assert len(log) == 1
    assert log[0]["tool"] == "test_tool"
