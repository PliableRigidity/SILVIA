"""SKILL.md parsing and skill loading."""
from __future__ import annotations

import hashlib
import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

log = logging.getLogger(__name__)

# A skill's name is also its folder name under the skills directory.
SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class SkillInstallError(ValueError):
    """A skill could not be installed; the message says why."""


@dataclass
class SkillSpec:
    name: str
    description: str
    version: str = "0.1.0"
    author: str = ""
    tags: list[str] = field(default_factory=list)
    tools_required: list[str] = field(default_factory=list)
    tools_mapped: dict[str, str] = field(default_factory=dict)
    source_path: Path = field(default_factory=Path)
    enabled: bool = True
    checksum: str = ""
    _body: str = ""

    def full_instructions(self) -> str:
        return self._body

    def compatibility_issues(self) -> list[str]:
        """Check if required tools are available."""
        from silvia.tools.registry import get_tool_registry
        reg = get_tool_registry()
        issues = []
        for tool in self.tools_required:
            mapped = self.tools_mapped.get(tool, tool)
            if reg.get(mapped) is None:
                issues.append(f"Required tool '{tool}' (mapped to '{mapped}') is not available")
        return issues


class SkillLoader:
    """Loads skills from SKILL.md files."""

    FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)

    def load_from_path(self, skill_dir: Path) -> Optional[SkillSpec]:
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            log.warning("No SKILL.md in %s", skill_dir)
            return None
        return self._parse(skill_md)

    def load_from_file(self, skill_md: Path) -> Optional[SkillSpec]:
        return self._parse(skill_md)

    def load_from_git(self, repo_url: str, subdirectory: str = "", *, force: bool = False) -> SkillSpec:
        """Clone a skill from a git repository and install it into the skills directory."""
        with tempfile.TemporaryDirectory() as tmp:
            try:
                subprocess.run(
                    ["git", "clone", "--depth=1", repo_url, tmp],
                    capture_output=True, check=True, timeout=60,
                )
            except subprocess.CalledProcessError as e:
                detail = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()
                raise SkillInstallError(f"git clone failed: {detail[-1] if detail else e}") from e
            except subprocess.TimeoutExpired as e:
                raise SkillInstallError("git clone timed out after 60s") from e
            src = Path(tmp) / subdirectory if subdirectory else Path(tmp)
            spec = self.install(src, force=force)
            log.info("Installed skill '%s' from %s", spec.name, repo_url)
            return spec

    def install(self, source: Path, *, force: bool = False) -> SkillSpec:
        """Copy a skill into the user skills directory so it survives restarts.

        `source` is a skill folder (copied whole, minus .git) or a skill's
        Markdown file (copied alone, as SKILL.md). The skill's name becomes the folder name, so it must be
        a plain name: a front-matter name like '../x' would write outside the
        skills directory. An installed skill of the same name is replaced only
        with force=True.
        """
        import shutil
        from silvia import config as cfg
        source = Path(source).expanduser()
        single_file = source.is_file()
        if source.is_dir():
            skill_md = source / "SKILL.md"
        elif single_file:
            skill_md, source = source, source.parent
        else:
            raise SkillInstallError(f"{source} does not exist")
        if not skill_md.is_file():
            raise SkillInstallError(f"no SKILL.md in {source}")
        spec = self._parse(skill_md)
        if spec is None:
            raise SkillInstallError(f"could not parse {skill_md}")
        if not SKILL_NAME_RE.match(spec.name):
            raise SkillInstallError(
                f"invalid skill name {spec.name!r}: use letters, digits, '.', '_' or '-' "
                "(it becomes the folder name)")
        base = cfg.SKILLS_DIR.resolve()
        dest = base / spec.name
        if source.resolve() == dest:  # already installed in place
            return spec
        if not single_file and (source.resolve() == base or source.resolve() in base.parents):
            raise SkillInstallError(
                f"{source} contains the skills directory itself; import the skill's own folder")
        if dest.exists() and not force:
            raise SkillInstallError(
                f"a skill named '{spec.name}' is already installed at {dest} (use --force to replace it)")
        base.mkdir(parents=True, exist_ok=True)
        staging = base / f".{spec.name}.installing"
        if staging.exists():
            shutil.rmtree(staging)
        if single_file:  # only the file: its folder may hold unrelated things
            staging.mkdir()
            shutil.copy2(skill_md, staging / "SKILL.md")
        else:
            shutil.copytree(source, staging, ignore=shutil.ignore_patterns(".git"))
        if dest.exists():
            shutil.rmtree(dest)
        staging.rename(dest)
        installed = self._parse(dest / "SKILL.md")
        if installed is None:  # pragma: no cover - the same file parsed a moment ago
            raise SkillInstallError(f"installed {dest} but could not re-read it")
        return installed

    def _parse(self, skill_md: Path) -> Optional[SkillSpec]:
        try:
            raw = skill_md.read_text(encoding="utf-8")
            checksum = hashlib.sha256(raw.encode()).hexdigest()[:16]

            m = self.FRONTMATTER_RE.match(raw)
            if m:
                try:
                    frontmatter = yaml.safe_load(m.group(1)) or {}
                except yaml.YAMLError as e:
                    log.error("YAML parse error in %s: %s", skill_md, e)
                    frontmatter = {}
                body = m.group(2).strip()
            else:
                frontmatter = {}
                body = raw.strip()

            name = str(frontmatter.get("name") or skill_md.parent.name)
            desc = frontmatter.get("description", "")
            version = str(frontmatter.get("version", "0.1.0"))
            author = frontmatter.get("author", "")
            tags = frontmatter.get("tags") or []
            tools_req = frontmatter.get("tools", {}).get("required", []) or []
            tools_map = frontmatter.get("tools", {}).get("mapped", {}) or {}

            spec = SkillSpec(
                name=name,
                description=desc,
                version=version,
                author=author,
                tags=tags if isinstance(tags, list) else [tags],
                tools_required=tools_req,
                tools_mapped=tools_map,
                source_path=skill_md,
                checksum=checksum,
            )
            spec._body = body
            return spec
        except Exception as e:
            log.error("Failed to load skill from %s: %s", skill_md, e)
            return None

    def scan_directory(self, base: Path) -> list[SkillSpec]:
        """Scan a directory for skills (each subdirectory with SKILL.md is a skill)."""
        skills = []
        if not base.exists():
            return skills
        for item in base.iterdir():
            if item.name.startswith("."):  # .git, or an interrupted install's staging folder
                continue
            if item.is_dir():
                spec = self.load_from_path(item)
                if spec:
                    skills.append(spec)
            elif item.name == "SKILL.md":
                spec = self.load_from_file(item)
                if spec:
                    skills.append(spec)
        return skills
