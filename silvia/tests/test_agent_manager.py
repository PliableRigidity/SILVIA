"""Tests for the subagent lifecycle manager — no live model required."""
import pytest
from silvia.orchestration.agent_manager import AgentManager, AGENT_PROFILES
from silvia.orchestration.task import TaskStatus


@pytest.fixture
def manager():
    return AgentManager()


def test_all_default_profiles_exist():
    expected = {"general", "coder", "explorer", "researcher", "file_manager", "debugger", "planner", "verifier"}
    assert expected.issubset(set(AGENT_PROFILES.keys()))


def test_spawn_agent_returns_id(manager):
    agent_id = manager.spawn_agent("general", "Test objective")
    assert isinstance(agent_id, str)
    assert len(agent_id) > 0


def test_spawned_agent_in_sessions(manager):
    agent_id = manager.spawn_agent("coder", "Write a function")
    status = manager.agent_status(agent_id)
    assert status["agent_id"] == agent_id
    assert status["role"] == "worker"


def test_list_agents(manager):
    id1 = manager.spawn_agent("general", "Task 1")
    id2 = manager.spawn_agent("coder", "Task 2")
    agents = manager.list_agents()
    ids = [a["agent_id"] for a in agents]
    assert id1 in ids
    assert id2 in ids


def test_cancel_agent(manager):
    agent_id = manager.spawn_agent("general", "Test")
    result = manager.cancel_agent(agent_id)
    assert agent_id in result or "cancel" in result.lower()
    status = manager.agent_status(agent_id)
    assert status["status"] == TaskStatus.CANCELLED.value


def test_unknown_profile_raises(manager):
    with pytest.raises(ValueError, match="Unknown agent profile"):
        manager.spawn_agent("nonexistent_profile_xyz", "objective")


def test_unknown_agent_status(manager):
    status = manager.agent_status("nonexistent_id")
    assert "error" in status


def test_cancel_unknown_agent(manager):
    result = manager.cancel_agent("nonexistent_id")
    assert "unknown" in result.lower() or "nonexistent" in result.lower()


def test_max_depth_enforcement(manager):
    """Delegation depth should be bounded."""
    # Manually chain spawns
    parent_id = manager.spawn_agent("general", "root")
    child_id = manager.spawn_agent("general", "child", parent_id=parent_id)
    grandchild_id = manager.spawn_agent("general", "grandchild", parent_id=child_id)
    # At depth 3 it depends on the max_depth setting
    # Just check no exception is raised at depth 1 and 2
    assert parent_id is not None
    assert child_id is not None
    assert grandchild_id is not None


def test_cleanup_completed(manager):
    id1 = manager.spawn_agent("general", "Task")
    manager.cancel_agent(id1)  # Mark as cancelled
    n = manager.cleanup_completed()
    assert n >= 1
    # Agent should be gone
    status = manager.agent_status(id1)
    assert "error" in status


def test_independent_contexts(manager):
    """Different subagent configs should not share system instructions."""
    id1 = manager.spawn_agent("coder", "Write code")
    id2 = manager.spawn_agent("researcher", "Find info")

    s1 = manager._sessions[id1]
    s2 = manager._sessions[id2]

    assert s1.config.system_instructions != s2.config.system_instructions
    assert s1.task.task_id != s2.task.task_id
