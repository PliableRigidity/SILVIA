"""Tests for the skill system."""
import pytest
from pathlib import Path
from silvia.skills.loader import SkillLoader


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


# ── Installing skills (silvia skills import) ─────────────────────────────────

def _skill(folder: Path, name: str, body: str = "Steps.") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: demo {name}\n---\n{body}\n", encoding="utf-8")
    return folder


@pytest.fixture
def skills_dir(tmp_path, monkeypatch):
    from silvia import config as cfg
    d = tmp_path / "installed"
    monkeypatch.setattr(cfg, "SKILLS_DIR", d)
    return d


def test_import_from_path_persists_across_registries(tmp_path, skills_dir):
    from silvia.skills.registry import SkillRegistry
    src = _skill(tmp_path / "src" / "demo", "demo-skill")
    (src / "notes.txt").write_text("asset", encoding="utf-8")
    SkillRegistry().import_from_path(str(src))
    assert (skills_dir / "demo-skill" / "SKILL.md").is_file()
    assert (skills_dir / "demo-skill" / "notes.txt").is_file()   # the folder is copied whole
    fresh = SkillRegistry()                                      # a later `silvia` process
    fresh.load_defaults()
    assert fresh.get("demo-skill") is not None


def test_import_of_a_file_copies_only_that_file(tmp_path, skills_dir):
    from silvia.skills.registry import SkillRegistry
    src = _skill(tmp_path / "big", "solo")
    (src / "unrelated.bin").write_bytes(b"x" * 10)
    SkillRegistry().import_from_path(str(src / "SKILL.md"))
    assert sorted(p.name for p in (skills_dir / "solo").iterdir()) == ["SKILL.md"]


def test_import_refuses_to_replace_without_force(tmp_path, skills_dir):
    from silvia.skills.loader import SkillInstallError
    from silvia.skills.registry import SkillRegistry
    reg = SkillRegistry()
    reg.import_from_path(str(_skill(tmp_path / "a", "same", "first")))
    with pytest.raises(SkillInstallError, match="already installed"):
        reg.import_from_path(str(_skill(tmp_path / "b", "same", "second")))
    assert "first" in (skills_dir / "same" / "SKILL.md").read_text(encoding="utf-8")
    reg.import_from_path(str(tmp_path / "b"), force=True)
    assert "second" in (skills_dir / "same" / "SKILL.md").read_text(encoding="utf-8")
    assert not any(p.name.startswith(".") for p in skills_dir.iterdir())  # no staging left


@pytest.mark.parametrize("bad", ["../escape", "a/b", "..", ".hidden", "x" * 80])
def test_import_rejects_names_that_are_not_plain_folder_names(tmp_path, skills_dir, bad):
    from silvia.skills.loader import SkillInstallError
    from silvia.skills.registry import SkillRegistry
    src = tmp_path / "src"
    src.mkdir()
    (src / "SKILL.md").write_text(f"---\nname: '{bad}'\ndescription: d\n---\nx\n", encoding="utf-8")
    with pytest.raises(SkillInstallError, match="invalid skill name"):
        SkillRegistry().import_from_path(str(src))
    assert not (tmp_path / "escape").exists()


def test_import_errors_are_clear(tmp_path, skills_dir):
    from silvia.skills.loader import SkillInstallError
    from silvia.skills.registry import SkillRegistry
    reg = SkillRegistry()
    with pytest.raises(SkillInstallError, match="does not exist"):
        reg.import_from_path(str(tmp_path / "nope"))
    (tmp_path / "empty").mkdir()
    with pytest.raises(SkillInstallError, match="no SKILL.md"):
        reg.import_from_path(str(tmp_path / "empty"))
    # a folder that contains the skills directory would copy into itself
    _skill(tmp_path, "outer")
    with pytest.raises(SkillInstallError, match="contains the skills directory"):
        reg.import_from_path(str(tmp_path))


def test_reimporting_an_installed_skill_in_place_is_a_no_op(tmp_path, skills_dir):
    from silvia.skills.registry import SkillRegistry
    _skill(skills_dir / "here", "here")
    spec = SkillRegistry().import_from_path(str(skills_dir / "here"))
    assert spec.name == "here"


def test_scan_skips_interrupted_install_folders(tmp_path):
    _skill(tmp_path / ".half.installing", "half")
    _skill(tmp_path / "whole", "whole")
    assert [s.name for s in SkillLoader().scan_directory(tmp_path)] == ["whole"]


def test_cli_import_exits_1_on_failure(tmp_path, skills_dir, capsys):
    import asyncio
    import argparse
    from silvia.cli.main import _cmd_skills
    import silvia.skills.registry as regmod
    regmod._instance = None
    try:
        with pytest.raises(SystemExit) as e:
            asyncio.run(_cmd_skills(argparse.Namespace(
                skills_command="import", source=str(tmp_path / "missing"), force=False)))
        assert e.value.code == 1
    finally:
        regmod._instance = None
