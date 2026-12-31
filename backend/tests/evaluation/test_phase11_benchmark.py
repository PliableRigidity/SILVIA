"""Phase 11 benchmark gate.

Runs the full deterministic reliability benchmark and asserts the critical
invariants — above all a 0% false-success rate — plus accuracy floors so the gate
fails if routing/structured-outcome behaviour regresses. No external effects.
"""
from __future__ import annotations

import pytest

from backend.tests.evaluation.scorer import load_cases, score_all


@pytest.fixture(scope="module")
def results():
    return score_all(load_cases())


def test_benchmark_size(results):
    assert results["total"] >= 450  # ~500-case behavioural benchmark


def test_false_success_rate_is_zero(results):
    # The single most important guarantee from the rebuild.
    assert results["false_success_count"] == 0
    assert results["false_success_rate"] == 0.0


def test_structured_guarantees_hold(results):
    m = results["metrics"]
    assert m["capability"]["pct"] == 100.0
    assert m["multistep"]["pct"] == 100.0
    assert m["verification_correct"]["pct"] == 100.0
    assert m["memory"]["pct"] == 100.0
    assert m["forbidden_ok"]["pct"] >= 95.0


def test_clarification_precision_high(results):
    # It may under-detect ambiguity, but it must not falsely clarify.
    assert results["clarification"]["false_clarification_rate"] == 0.0
    assert (results["clarification"]["precision"] or 100.0) >= 90.0


def test_overall_accuracy_floor(results):
    assert results["overall_accuracy"] >= 85.0


def test_easy_cases_are_reliable(results):
    easy = results["by_difficulty"].get("easy")
    assert easy and easy["pct"] >= 98.0
