"""Phase 4F bounded legacy-surface inventory contracts."""
from __future__ import annotations

import re
from pathlib import Path

from backend.app.orchestration.capability_registry import CapabilityRegistry
from backend.app.orchestration.capabilities import (
    desktop,
    infrastructure,
    local_read,
    productivity,
    remote_services,
)


ROOT = Path(__file__).resolve().parents[2]
CONVERSATION = ROOT / "backend/app/services/conversation_service.py"
INVENTORY = ROOT / "OPEN_SILVIA_CAPABILITY_MIGRATION_INVENTORY.md"


def _legacy_names() -> list[str]:
    source = CONVERSATION.read_text(encoding="utf-8")
    return re.findall(r'^\s+if name == "([^"]+)"', source, flags=re.MULTILINE)


def _inventory_names() -> list[str]:
    source = INVENTORY.read_text(encoding="utf-8")
    return re.findall(r"^\| ([a-zA-Z0-9_]+) \| conversation_service\.py:_run_tool:\d+ \|", source, flags=re.MULTILINE)


def _production_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    for family in (desktop, local_read, infrastructure, remote_services, productivity):
        for spec in family.specs():
            registry.register(spec)
    return registry


def test_every_remaining_legacy_branch_is_inventoried_once():
    legacy = _legacy_names()
    inventory = _inventory_names()
    assert len(legacy) == 133
    assert len(inventory) == 133
    assert len(set(inventory)) == 133
    assert set(inventory) == set(legacy)


def test_phase4_surface_arithmetic_is_bounded():
    registry = _production_registry()
    assert len(registry.names()) == 34
    assert len(_legacy_names()) + len(registry.names()) == 167
    assert len(registry.planner_tools()) == 34
    assert len(registry.hermes_tools()) == 25


def test_all_deferred_entries_have_explicit_contract_classification():
    source = INVENTORY.read_text(encoding="utf-8")
    rows = [line for line in source.splitlines() if re.match(r"^\| [a-zA-Z0-9_]+ \| conversation_service", line)]
    allowed = (
        "NEEDS PHASE 6 STRUCTURED OUTCOME FIRST",
        "NEEDS PHASE 7 VERIFICATION DESIGN",
        "HIGH-RISK / SAFETY REVIEW",
        "DEAD / DUPLICATE / UNUSED",
        "UNKNOWN CONTRACT",
    )
    assert all(any(label in row for label in allowed) for row in rows)
    assert "Remaining **SAFE TO MIGRATE NOW** entries: **0**" in source
