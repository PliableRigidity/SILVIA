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

    def load_from_git(self, repo_url: str, subdirectory: str = "") -> Optional[SkillSpec]:
        """Clone a skill from a git repository into the skills directory."""
        from silvia import config as cfg
        cfg.SKILLS_DIR.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory() as tmp:
            try:
                subprocess.run(
                    ["git", "clone", "--depth=1", repo_url, tmp],
                    capture_output=True, check=True, timeout=60,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                log.error("Failed to clone %s: %s", repo_url, e)
                return None

            src = Path(tmp) / subdirectory if subdirectory else Path(tmp)
            skill_md = src / "SKILL.md"
            if not skill_md.exists():
                log.error("No SKILL.md in %s", src)
                return None

            spec = self._parse(skill_md)
            if spec is None:
                return None

            # Copy to skills directory
            dest = cfg.SKILLS_DIR / spec.name
            if dest.exists():
                import shutil
                shutil.rmtree(dest)
            import shutil
            shutil.copytree(str(src), str(dest), ignore=shutil.ignore_patterns(".git"))
            spec.source_path = dest / "SKILL.md"
            log.info("Installed skill '%s' from %s", spec.name, repo_url)
            return spec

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

            name = frontmatter.get("name") or skill_md.parent.name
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
            if item.is_dir():
                spec = self.load_from_path(item)
                if spec:
                    skills.append(spec)
            elif item.name == "SKILL.md":
                spec = self.load_from_file(item)
                if spec:
                    skills.append(spec)
        return skills
