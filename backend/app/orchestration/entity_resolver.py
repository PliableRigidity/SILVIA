"""Authoritative entity-resolution facade over SILVIA's existing registries."""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from backend.app.orchestration.task_models import (
    EntityCandidate,
    EntityType,
    ResolvedEntity,
)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


class EntityResolver:
    """Resolve names once while leaving storage ownership with domain registries."""

    def __init__(
        self,
        *,
        app_loader: Callable[[], list[dict[str, Any]]] | None = None,
        project_loader: Callable[[], dict[str, dict[str, Any]]] | None = None,
        node_loader: Callable[[], list[Any]] | None = None,
        service_loader: Callable[[], list[Any]] | None = None,
        cache_ttl_seconds: float = 60.0,
    ) -> None:
        self._app_loader = app_loader or self._load_apps
        self._project_loader = project_loader or self._load_projects
        self._node_loader = node_loader or self._load_nodes
        self._service_loader = service_loader or self._load_services
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache: dict[str, tuple[float, Any]] = {}

    def _cached(self, key: str, loader: Callable[[], Any]) -> Any:
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached and now - cached[0] <= self._cache_ttl_seconds:
            return cached[1]
        value = loader()
        self._cache[key] = (now, value)
        return value

    @staticmethod
    def _load_apps() -> list[dict[str, Any]]:
        from backend.app.services.desktop_service import DesktopService
        return DesktopService().list_apps()

    @staticmethod
    def _load_projects() -> dict[str, dict[str, Any]]:
        from backend.app.services.project_registry import PROJECT_REGISTRY
        return PROJECT_REGISTRY

    @staticmethod
    def _load_nodes() -> list[Any]:
        from backend.app.services.node_service import NodeService
        return NodeService().list_nodes()

    @staticmethod
    def _load_services() -> list[Any]:
        from backend.app.services.service_registry import ServiceRegistry
        return ServiceRegistry().list_services()

    @staticmethod
    def _unknown(name: str, expected_type: EntityType | None) -> ResolvedEntity:
        return ResolvedEntity(
            type=expected_type or EntityType.UNKNOWN,
            name=name,
            input_text=name,
            confidence=0.0,
            source="unresolved",
            ambiguity=True,
        )

    def resolve(
        self,
        name: str,
        expected_type: EntityType | None = None,
        *,
        session_context: dict[str, Any] | None = None,
    ) -> ResolvedEntity:
        text = name.strip()
        lowered = text.lower()

        if lowered in {"it", "this", "that", "that project", "this project", "that app"}:
            last = (session_context or {}).get("last_entity")
            if isinstance(last, dict) and last.get("name"):
                entity_type = EntityType(last.get("type", "unknown"))
                return ResolvedEntity(
                    type=entity_type,
                    name=last["name"],
                    canonical_id=last.get("canonical_id"),
                    confidence=float(last.get("confidence", 0.85)),
                    source="session_context",
                    input_text=text,
                    reference="last_entity",
                )
            return ResolvedEntity(
                type=EntityType.REFERENCE,
                name=text,
                confidence=0.2,
                source="deictic_reference",
                input_text=text,
                ambiguity=True,
                reference="last_entity",
            )

        resolvers = {
            EntityType.APPLICATION: self._resolve_app,
            EntityType.PROJECT: self._resolve_project,
            EntityType.NODE: self._resolve_node,
            EntityType.SERVICE: self._resolve_service,
        }
        if expected_type in resolvers:
            return resolvers[expected_type](text)

        matches = [
            resolver(text)
            for resolver in resolvers.values()
        ]
        matches = [match for match in matches if match.canonical_id or match.candidates]
        certain = [match for match in matches if not match.ambiguity and match.canonical_id]
        if len(certain) == 1:
            return certain[0]
        candidates: list[EntityCandidate] = []
        for match in matches:
            if match.canonical_id:
                candidates.append(
                    EntityCandidate(
                        canonical_id=match.canonical_id,
                        type=match.type,
                        name=match.name,
                        confidence=match.confidence,
                        source=match.source,
                    )
                )
            candidates.extend(match.candidates)
        if candidates:
            return ResolvedEntity(
                type=EntityType.UNKNOWN,
                name=text,
                input_text=text,
                confidence=max(candidate.confidence for candidate in candidates),
                source="multi_registry",
                ambiguity=True,
                candidates=candidates,
            )
        return self._unknown(text, expected_type)

    def _resolve_app(self, name: str) -> ResolvedEntity:
        needle = name.lower()
        canonical_apps = {
            "fusion": ("app:autodesk_fusion_360", "Fusion 360", ["Fusion", "Autodesk Fusion"]),
            "fusion 360": ("app:autodesk_fusion_360", "Fusion 360", ["Fusion", "Autodesk Fusion"]),
            "autodesk fusion": ("app:autodesk_fusion_360", "Fusion 360", ["Fusion", "Fusion 360"]),
            "terminal": ("app:windows_terminal", "Windows Terminal", ["Terminal", "wt"]),
            "windows terminal": ("app:windows_terminal", "Windows Terminal", ["Terminal", "wt"]),
        }
        if needle in canonical_apps:
            canonical_id, display_name, aliases = canonical_apps[needle]
            return ResolvedEntity(
                type=EntityType.APPLICATION,
                name=display_name,
                canonical_id=canonical_id,
                confidence=0.99,
                source="desktop_alias_registry",
                aliases=aliases,
                input_text=name,
            )
        candidates: list[EntityCandidate] = []
        for app in self._cached("apps", self._app_loader):
            aliases = [str(alias) for alias in app.get("aliases", [])]
            names = {app.get("name", "").lower(), *(alias.lower() for alias in aliases)}
            if needle in names:
                candidates.append(
                    EntityCandidate(
                        canonical_id=f"app:{app.get('id') or _slug(app['name'])}",
                        type=EntityType.APPLICATION,
                        name=app["name"],
                        confidence=float(app.get("confidence", 0.95)),
                        source="desktop_registry",
                    )
                )
        return self._from_candidates(name, EntityType.APPLICATION, candidates, "desktop_registry")

    def _resolve_project(self, name: str) -> ResolvedEntity:
        needle = name.lower()
        candidates = []
        projects = dict(self._cached("projects", self._project_loader))
        # Known repo aliases not yet represented in the legacy project registry.
        projects.setdefault("ddm-mcts", {
            "display_name": "ddm-mcts",
            "aliases": ["ddm-mcts", "ddm mcts"],
        })
        for key, project in projects.items():
            aliases = [str(alias) for alias in project.get("aliases", [])]
            names = {key.lower(), project.get("display_name", "").lower(), *(a.lower() for a in aliases)}
            if needle in names:
                candidates.append(
                    EntityCandidate(
                        canonical_id=f"project:{key}",
                        type=EntityType.PROJECT,
                        name=project.get("display_name", key),
                        confidence=0.98 if key.lower() == needle else 0.94,
                        source="project_registry" if key != "ddm-mcts" else "common_alias",
                    )
                )
        return self._from_candidates(name, EntityType.PROJECT, candidates, "project_registry")

    def _resolve_node(self, name: str) -> ResolvedEntity:
        needle = name.lower()
        nodes = self._cached("nodes", self._node_loader)
        exact = []
        for node in nodes:
            aliases = [str(alias) for alias in getattr(node, "aliases", [])]
            names = {str(node.id).lower(), node.name.lower(), *(alias.lower() for alias in aliases)}
            if needle in names:
                exact.append(node)
        generic_types = {
            "pi": {"raspberry-pi"},
            "raspberry pi": {"raspberry-pi"},
            "server": {"server", "vps"},
            "mini pc": {"workstation", "server"},
        }
        selected = exact or [node for node in nodes if node.type in generic_types.get(needle, set())]
        candidates = [
            EntityCandidate(
                canonical_id=f"node:{node.id}",
                type=EntityType.NODE,
                name=node.name,
                confidence=0.98 if node in exact else 0.55,
                source="node_registry",
            )
            for node in selected
        ]
        return self._from_candidates(name, EntityType.NODE, candidates, "node_registry")

    def _resolve_service(self, name: str) -> ResolvedEntity:
        needle = name.lower()
        candidates = []
        for service in self._cached("services", self._service_loader):
            service_name = getattr(service, "name", "")
            metadata = getattr(service, "metadata", {}) or {}
            aliases = [str(alias) for alias in metadata.get("aliases", [])]
            if needle in {service_name.lower(), *(alias.lower() for alias in aliases)}:
                candidates.append(
                    EntityCandidate(
                        canonical_id=f"service:{getattr(service, 'id', _slug(service_name))}",
                        type=EntityType.SERVICE,
                        name=service_name,
                        confidence=0.96,
                        source="service_registry",
                    )
                )
        return self._from_candidates(name, EntityType.SERVICE, candidates, "service_registry")

    @staticmethod
    def _from_candidates(
        input_text: str,
        entity_type: EntityType,
        candidates: list[EntityCandidate],
        source: str,
    ) -> ResolvedEntity:
        ranked = sorted(candidates, key=lambda candidate: candidate.confidence, reverse=True)
        if len(ranked) == 1 or (
            len(ranked) > 1 and ranked[0].confidence - ranked[1].confidence >= 0.15
        ):
            candidate = ranked[0]
            return ResolvedEntity(
                type=entity_type,
                name=candidate.name,
                canonical_id=candidate.canonical_id,
                confidence=candidate.confidence,
                source=candidate.source,
                input_text=input_text,
            )
        return ResolvedEntity(
            type=entity_type,
            name=input_text,
            confidence=max((candidate.confidence for candidate in ranked), default=0.0),
            source=source if candidates else "unresolved",
            input_text=input_text,
            ambiguity=True,
            candidates=ranked,
        )


_resolver: EntityResolver | None = None


def get_entity_resolver() -> EntityResolver:
    global _resolver
    if _resolver is None:
        _resolver = EntityResolver()
    return _resolver

