"""Tests for the skill system."""
import pytest
from pathlib import Path
from silvia.skills.loader import SkillLoader, SkillSpec


@pytest.fixture
def loader():
    return SkillLoader()


@pytest.fixture
def example_skill_dir():
    return Path(__file__).parent.parent / "skills" / "examples" / "git-helper"


def test_load_builtin_skill(loader, example_skill_dir):
    spec = loader.load_from_path(example_skill_dir)
    assert spec is not None
    assert spec.name == "git-helper"
    assert "git" in spec.description.lower()
    assert spec.version == "1.0.0"


def test_skill_has_body(loader, example_skill_dir):
    spec = loader.load_from_path(example_skill_dir)
    assert spec._body
    assert len(spec._body) > 50


def test_skill_full_instructions(loader, example_skill_dir):
    spec = loader.load_from_path(example_skill_dir)
    instructions = spec.full_instructions()
    assert "git" in instructions.lower()


def test_skill_compatibility_check(loader, example_skill_dir):
    spec = loader.load_from_path(example_skill_dir)
    # git-helper requires execute_command and read_file (both registered)
    issues = spec.compatibility_issues()
    assert isinstance(issues, list)


def test_load_from_frontmatter_only(tmp_path, loader):
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: test-skill\ndescription: A test skill\nversion: 2.0.0\n---\n# Instructions\nDo the thing.\n",
        encoding="utf-8",
    )
    spec = loader.load_from_path(tmp_path)
    assert spec.name == "test-skill"
    assert spec.version == "2.0.0"
    assert "Do the thing" in spec._body


def test_load_no_frontmatter(tmp_path, loader):
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text("# My Skill\nThis is my skill.", encoding="utf-8")
    spec = loader.load_from_path(tmp_path)
    assert spec is not None
    assert spec.name == tmp_path.name  # falls back to directory name


def test_load_missing_skill_md_returns_none(tmp_path, loader):
    empty_dir = tmp_path / "empty_skill"
    empty_dir.mkdir()
    spec = loader.load_from_path(empty_dir)
    assert spec is None


def test_registry_loads_defaults():
    from silvia.skills.registry import SkillRegistry
    reg = SkillRegistry()
    reg.load_defaults()
    skills = reg.list_skills()
    names = [s.name for s in skills]
    assert "git-helper" in names


def test_registry_search():
    from silvia.skills.registry import SkillRegistry
    reg = SkillRegistry()
    reg.load_defaults()
    results = reg.search("git")
    assert len(results) > 0
    assert results[0].name == "git-helper"


def test_registry_search_no_match():
    from silvia.skills.registry import SkillRegistry
    reg = SkillRegistry()
    reg.load_defaults()
    results = reg.search("zzzznonexistent999")
    assert results == []


def test_scan_directory():
    from pathlib import Path
    loader = SkillLoader()
    builtin = Path(__file__).parent.parent / "skills" / "examples"
    specs = loader.scan_directory(builtin)
    assert len(specs) >= 1
    assert any(s.name == "git-helper" for s in specs)
