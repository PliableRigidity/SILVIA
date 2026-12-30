"""Skill registry — discovery, registration, and relevance-based selection."""
from __future__ import annotations

import logging
from typing import Optional

from .loader import SkillLoader, SkillSpec

log = logging.getLogger(__name__)

_instance: Optional["SkillRegistry"] = None


def get_skill_registry() -> "SkillRegistry":
    global _instance
    if _instance is None:
        _instance = SkillRegistry()
        _instance.load_defaults()
    return _instance


class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, SkillSpec] = {}
        self._loader = SkillLoader()

    def load_defaults(self) -> None:
        from silvia import config as cfg
        # Load built-in example skills
        for spec in self._loader.scan_directory(cfg.BUILTIN_SKILLS_DIR):
            self.register(spec)
        # Load user-installed skills
        for spec in self._loader.scan_directory(cfg.SKILLS_DIR):
            self.register(spec)

    def register(self, spec: SkillSpec) -> None:
        issues = spec.compatibility_issues()
        if issues:
            log.warning("Skill '%s' has compatibility issues: %s", spec.name, issues)
        self._skills[spec.name] = spec
        log.debug("Registered skill: %s v%s", spec.name, spec.version)

    def get(self, name: str) -> Optional[SkillSpec]:
        return self._skills.get(name)

    def list_skills(self) -> list[SkillSpec]:
        return [s for s in self._skills.values() if s.enabled]

    def search(self, query: str, limit: int = 10) -> list[SkillSpec]:
        q = query.lower()
        scored: list[tuple[int, SkillSpec]] = []
        for s in self._skills.values():
            if not s.enabled:
                continue
            score = 0
            if q in s.name.lower():
                score += 3
            if q in s.description.lower():
                score += 2
            if any(q in t for t in s.tags):
                score += 1
            if score > 0:
                scored.append((score, s))
        scored.sort(key=lambda x: -x[0])
        return [s for _, s in scored[:limit]]

    def import_from_path(self, path: str) -> SkillSpec:
        from pathlib import Path
        p = Path(path)
        spec = self._loader.load_from_path(p) if p.is_dir() else self._loader.load_from_file(p)
        if spec is None:
            raise ValueError(f"Could not load skill from {path}")
        self.register(spec)
        return spec

    def import_from_git(self, repo_url: str, subdirectory: str = "") -> SkillSpec:
        spec = self._loader.load_from_git(repo_url, subdirectory)
        if spec is None:
            raise ValueError(f"Could not load skill from {repo_url}")
        self.register(spec)
        return spec

    def disable(self, name: str) -> None:
        if name in self._skills:
            self._skills[name].enabled = False
