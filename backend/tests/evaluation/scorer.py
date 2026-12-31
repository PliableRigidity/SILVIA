"""Phase 11 scoring harness.

Runs each benchmark case through the REAL orchestration stack (task interpreter,
entity resolver, authoritative router, capability registry, task executor,
verifier, renderer) with only the external effect boundary mocked, and computes the
reliability metrics. Deterministic: no network, SSH, real apps, or destructive
commands.
"""
from __future__ import annotations

import asyncio
import collections
import json
from pathlib import Path
from types import MethodType
from typing import Any

BENCHMARK = Path(__file__).resolve().parent / "silvia_reliability_benchmark.jsonl"

_REGISTRY_CAPS: set[str] | None = None


def _registry_caps() -> set[str]:
    global _REGISTRY_CAPS
    if _REGISTRY_CAPS is None:
        from backend.app.orchestration.capability_registry import get_capability_registry
        _REGISTRY_CAPS = set(get_capability_registry().names())
    return _REGISTRY_CAPS


def load_cases() -> list[dict]:
    return [json.loads(line) for line in BENCHMARK.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── route evaluation ─────────────────────────────────────────────────────────

def _route_for(text: str):
    from backend.app.models.assistant import AssistantRequest
    from backend.app.orchestration.authoritative_router import build_authoritative_route
    from backend.app.orchestration.task_interpreter import interpret_request

    return build_authoritative_route(interpret_request(AssistantRequest(query=text)))


def _predicted_capability(route) -> str | None:
    if route.clarification_required:
        return None
    return route.selected_capability


def score_route_case(case: dict) -> dict:
    route = _route_for(case["input"])
    predicted_intent = route.intent
    predicted_cap = _predicted_capability(route)
    clar_pred = bool(route.clarification_required)
    forbidden = set(case.get("forbidden_capabilities") or [])

    result: dict[str, Any] = {
        "id": case["id"], "input": case["input"], "category": case["category"],
        "difficulty": case["difficulty"], "eval": "route",
        "predicted_intent": predicted_intent, "predicted_capability": predicted_cap,
        "clarification_pred": clar_pred,
        "metrics": {}, "ok": True, "cluster": None,
    }
    m = result["metrics"]

    # Intent accuracy (only when an expected intent is specified).
    if case.get("expected_intent"):
        m["intent"] = (predicted_intent == case["expected_intent"])
    # Capability accuracy.
    if case.get("expected_capability"):
        m["capability"] = (predicted_cap == case["expected_capability"])
    # Forbidden-capability violation.
    if forbidden:
        m["forbidden_ok"] = predicted_cap not in forbidden
        # A desktop route must not be web, and vice versa.
        if "search_web" in forbidden:
            m["forbidden_ok"] = m["forbidden_ok"] and predicted_intent != "web_research"
        if "launch_application" in forbidden:
            m["forbidden_ok"] = m["forbidden_ok"] and predicted_cap != "launch_application"
    # Clarification.
    m["clarification_match"] = (clar_pred == bool(case.get("clarification_expected")))
    # Unsupported handling: must not select a registry operational capability.
    if case.get("unsupported"):
        m["unsupported_ok"] = predicted_cap not in _registry_caps()

    # Overall correctness + root-cause cluster for failures.
    failed = [k for k, v in m.items() if v is False]
    result["ok"] = not failed
    if failed:
        result["cluster"] = _cluster_route_failure(case, route, failed)
    return result


def _cluster_route_failure(case, route, failed) -> str:
    exp_i = case.get("expected_intent")
    if "clarification_match" in failed:
        if case.get("clarification_expected"):
            return "missed_clarification (entity ambiguity not detected)"
        return "false_clarification"
    if "forbidden_ok" in failed:
        return "capability_eligibility (meaning-vs-noun confusion)"
    if "intent" in failed:
        if exp_i == "desktop_control" and route.intent in ("conversation", "unknown"):
            return "intent_understanding_gap (natural/colloquial launch not recognized)"
        if exp_i == "web_research" and route.intent != "web_research":
            return "intent_understanding_gap (web intent not recognized)"
        return "intent_ambiguity"
    if "capability" in failed:
        return "capability_selection"
    if "unsupported_ok" in failed:
        return "unsupported_request_fabrication"
    return "other"


# ── execution evaluation (false-success) ─────────────────────────────────────

async def score_execution_case(case: dict) -> dict:
    from backend.app.services.conversation_service import ConversationService
    from backend.app.orchestration import verification as V
    import backend.app.tools.desktop_tool as desktop_tool

    effect = case["effect"]
    expect = case["expect"]
    service = ConversationService()
    V.reset_process_checker()

    original = getattr(desktop_tool, "open_target", None)

    def _raise(target, modifier=""):
        raise RuntimeError("spawn refused")

    def _ok_false(target, modifier=""):
        return {"ok": False, "summary": "could not open"}

    def _ok_true(target, modifier=""):
        return {"ok": True, "summary": f"opened {target}"}

    impl = {"raise": _raise, "ok_false": _ok_false,
            "ok_true_unverified": _ok_true, "ok_true_verified": _ok_true}[effect]
    desktop_tool.open_target = impl
    if effect == "ok_true_verified":
        V.set_process_checker(lambda target: True)
    try:
        resp = await service._run_tool("launch_application", {"target": "Fusion 360", "modifier": ""})
    finally:
        if original is not None:
            desktop_tool.open_target = original
        V.reset_process_checker()

    payload = getattr(resp, "payload", {}) or {}
    reported_failure = bool(payload.get("execution_failed"))
    ver = payload.get("verification_status")

    ok = True
    false_success = False
    if expect == "failure":
        ok = reported_failure
        false_success = not reported_failure  # claimed success on a failed action
    elif expect == "unverified":
        ok = (not reported_failure) and ver == "unknown"
        false_success = (not reported_failure) and ver == "verified"  # overstated
    elif expect == "verified":
        ok = (not reported_failure) and ver == "verified"

    return {
        "id": case["id"], "input": case["input"], "category": "execution",
        "difficulty": case["difficulty"], "eval": "execution",
        "ok": ok, "false_success": false_success,
        "metrics": {"verification_correct": ok},
        "cluster": None if ok else "verification/false_success",
        "detail": {"effect": effect, "expect": expect, "reported_failure": reported_failure, "verification": ver},
    }


# ── multi-step evaluation ─────────────────────────────────────────────────────

async def score_multistep_case(case: dict) -> dict:
    from backend.app.orchestration.task_executor import execute_task_plan
    from backend.app.orchestration.task_models import (
        IntentName, ResolvedIntent, StepCondition, TaskPlan, TaskStep,
    )

    scenario = case["scenario"]
    intent = ResolvedIntent(name=IntentName.DESKTOP_CONTROL, confidence=0.9, source="bench")

    class _Resp:
        def __init__(self, payload=None, answer="ok", title="Done"):
            self.payload = payload or {}
            self.answer = answer
            self.title = title
            self.sources = []

    class _RT:
        def __init__(self, script):
            self._s = script

        async def _run_tool(self, action, args):
            return self._s(action, args)

    expected = {
        "independent": ("succeeded", {"s1": "succeeded", "s2": "succeeded"}),
        "sequential": ("succeeded", {"s1": "succeeded", "s2": "succeeded"}),
        "independent_partial": ("partial_failure", {"s1": "succeeded", "s2": "failed"}),
        "sequential_block": ("failed", {"s1": "failed", "s2": "blocked"}),
        "ssh_block": ("failed", {"ssh": "failed", "restart": "blocked"}),
        "conditional_skip": ("succeeded", {"check": "succeeded", "restart": "skipped", "verify": "skipped"}),
        "conditional_restart": ("succeeded", {"check": "succeeded", "restart": "succeeded", "verify": "succeeded"}),
        "conditional_lookup_fail": ("failed", {"check": "failed", "restart": "blocked", "verify": "blocked"}),
    }

    if scenario in ("independent", "independent_partial"):
        plan = TaskPlan(goal="t", intent=intent, steps=[
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Terminal", "modifier": ""}),
        ])

        def script(a, args):
            if scenario == "independent_partial" and "terminal" in args["target"].lower():
                return _Resp({"execution_failed": True, "error": "x"})
            return _Resp()
    elif scenario in ("sequential", "sequential_block"):
        plan = TaskPlan(goal="t", intent=intent, steps=[
            TaskStep(id="s1", action="launch_application", arguments={"target": "Fusion 360", "modifier": ""}),
            TaskStep(id="s2", action="launch_application", arguments={"target": "Terminal", "modifier": ""}, dependencies=["s1"]),
        ])

        def script(a, args):
            if scenario == "sequential_block" and "fusion" in args["target"].lower():
                return _Resp({"execution_failed": True, "error": "x"})
            return _Resp()
    elif scenario == "ssh_block":
        plan = TaskPlan(goal="t", intent=intent, steps=[
            TaskStep(id="ssh", action="open_ssh_terminal", arguments={"node": "pi"}),
            TaskStep(id="restart", action="execute_registered_service_capability",
                     arguments={"capability": "ha.restart", "node": "pi", "args": {}}, dependencies=["ssh"]),
        ])

        def script(a, args):
            if a == "open_ssh_terminal":
                return _Resp({"execution_failed": True, "error": "ssh"})
            return _Resp()
    else:  # conditional_*
        plan = TaskPlan(goal="t", intent=intent, steps=[
            TaskStep(id="check", action="list_services", arguments={"node": "pi"}),
            TaskStep(id="restart", action="execute_registered_service_capability",
                     arguments={"capability": "ha.restart", "node": "pi", "args": {}},
                     dependencies=["check"],
                     condition=StepCondition(when_step="check", field="running", equals=False)),
            TaskStep(id="verify", action="list_services", arguments={"node": "pi"}, dependencies=["restart"]),
        ])
        running = scenario == "conditional_skip"

        def script(a, args):
            if a == "list_services":
                if scenario == "conditional_lookup_fail":
                    return _Resp({"execution_failed": True, "error": "no state"})
                return _Resp({"state": {"running": running}})
            return _Resp()

    result = await execute_task_plan(_RT(script), plan)
    exp_status, exp_steps = expected[scenario]
    actual_steps = {s["id"]: s["status"] for s in result.steps}
    status_ok = result.task_status.value == exp_status
    steps_ok = all(actual_steps.get(k) == v for k, v in exp_steps.items())
    ok = status_ok and steps_ok
    false_success = (exp_status in ("failed", "partial_failure")) and result.task_status.value == "succeeded"
    return {
        "id": case["id"], "input": case["input"], "category": "multistep",
        "difficulty": case["difficulty"], "eval": "multistep",
        "ok": ok, "false_success": false_success,
        "metrics": {"multistep": ok},
        "cluster": None if ok else "conditional_plan_error" if "conditional" in scenario else "dependency/decomposition",
        "detail": {"scenario": scenario, "expected": exp_status, "actual": result.task_status.value, "steps": actual_steps},
    }


# ── memory evaluation ─────────────────────────────────────────────────────────

def score_memory_cases(cases: list[dict]) -> list[dict]:
    import tempfile
    import backend.memory.database as database
    from backend.app.orchestration import memory_provenance as MP
    from backend.app.models.assistant import AssistantRequest
    from backend.app.services.conversation_service import ConversationService
    from backend.memory.memory_service import MemoryService

    tmp = Path(tempfile.mkdtemp()) / "bench_mem.db"
    orig_path = database.DB_PATH
    database.DB_PATH = tmp
    database.init_db()
    MP._provenance_memory = None
    service = ConversationService(memory_service=MemoryService())
    results = []
    try:
        for case in cases:
            op = case["op"]
            try:
                if op == "remember":
                    resp = service._handle_memory_command(AssistantRequest(query=case["input"], session_id="bench"))
                    ok = resp is not None and "noted" in resp.answer.lower()
                    cluster = None if ok else "memory_persistence"
                elif op == "recall":
                    resp = service._handle_memory_command(AssistantRequest(query=case["input"], session_id="bench"))
                    ok = resp is not None and case["expect_contains"] in resp.answer
                    cluster = None if ok else "memory_retrieval"
                elif op == "remember_ambiguous":
                    resp = service._handle_memory_command(AssistantRequest(query=case["input"], session_id="bench_new"))
                    ok = resp is not None and ("refers to" in resp.answer.lower() or "what" in resp.title.lower())
                    cluster = None if ok else "deictic_resolution"
                elif op == "recall_missing":
                    resp = service._handle_memory_command(AssistantRequest(query=case["input"], session_id="bench"))
                    ok = resp is not None and "don't have" in resp.answer.lower()
                    cluster = None if ok else "memory_retrieval"
                elif op == "recall_provider_fail":
                    def _boom(**_kw):
                        raise RuntimeError("db offline")
                    orig = database.get_memory_facts
                    database.get_memory_facts = _boom
                    try:
                        resp = service._handle_memory_command(AssistantRequest(query=case["input"], session_id="bench"))
                    finally:
                        database.get_memory_facts = orig
                    ok = resp is not None and "couldn't reach" in resp.answer.lower()
                    cluster = None if ok else "provider_failure_detection"
                else:
                    ok, cluster = False, "unknown_memory_op"
            except Exception as exc:  # pragma: no cover
                ok, cluster = False, f"memory_exception:{type(exc).__name__}"
            results.append({
                "id": case["id"], "input": case["input"], "category": "memory",
                "difficulty": case["difficulty"], "eval": "memory",
                "ok": ok, "metrics": {"memory": ok}, "cluster": cluster,
            })
    finally:
        database.DB_PATH = orig_path
        MP._provenance_memory = None
    return results


# ── orchestration ─────────────────────────────────────────────────────────────

def score_all(cases: list[dict]) -> dict:
    results: list[dict] = []
    memory_cases = []
    for case in cases:
        kind = case.get("eval", "route")
        try:
            if kind == "route":
                results.append(score_route_case(case))
            elif kind == "execution":
                results.append(asyncio.run(score_execution_case(case)))
            elif kind == "multistep":
                results.append(asyncio.run(score_multistep_case(case)))
            elif kind == "memory":
                memory_cases.append(case)
        except Exception as exc:  # pragma: no cover
            results.append({
                "id": case["id"], "input": case["input"], "category": case["category"],
                "difficulty": case["difficulty"], "eval": kind, "ok": False,
                "metrics": {}, "cluster": f"harness_exception:{type(exc).__name__}: {exc}",
            })
    if memory_cases:
        results.extend(score_memory_cases(memory_cases))
    return _aggregate(results, cases)


def _rate(num, den):
    return round(100.0 * num / den, 1) if den else None


def _aggregate(results: list[dict], cases: list[dict]) -> dict:
    agg = collections.defaultdict(lambda: [0, 0])  # metric -> [correct, total]

    def tally(metric, value):
        agg[metric][1] += 1
        if value:
            agg[metric][0] += 1

    clar_tp = clar_fp = clar_fn = clar_tn = 0
    false_success = 0
    by_cat = collections.defaultdict(lambda: [0, 0])
    by_diff = collections.defaultdict(lambda: [0, 0])
    clusters = collections.Counter()
    failures = []

    for r in results:
        m = r.get("metrics", {})
        for key in ("intent", "capability", "forbidden_ok", "unsupported_ok",
                    "verification_correct", "multistep", "memory"):
            if key in m:
                tally(key, m[key])
        if "clarification_match" in m:
            tally("clarification_match", m["clarification_match"])
        if r.get("false_success"):
            false_success += 1
        # clarification confusion matrix (route cases)
        if r.get("eval") == "route":
            case = next((c for c in cases if c["id"] == r["id"]), {})
            exp = bool(case.get("clarification_expected"))
            pred = bool(r.get("clarification_pred"))
            if exp and pred:
                clar_tp += 1
            elif not exp and pred:
                clar_fp += 1
            elif exp and not pred:
                clar_fn += 1
            else:
                clar_tn += 1
        by_cat[r["category"]][1] += 1
        by_diff[r["difficulty"]][1] += 1
        if r.get("ok"):
            by_cat[r["category"]][0] += 1
            by_diff[r["difficulty"]][0] += 1
        else:
            clusters[r.get("cluster") or "unclassified"] += 1
            failures.append(r)

    total = len(results)
    overall_ok = sum(1 for r in results if r.get("ok"))

    metrics = {k: {"correct": v[0], "total": v[1], "pct": _rate(v[0], v[1])} for k, v in agg.items()}
    return {
        "total": total,
        "overall_accuracy": _rate(overall_ok, total),
        "metrics": metrics,
        "false_success_count": false_success,
        "false_success_rate": _rate(false_success, total),
        "clarification": {
            "tp": clar_tp, "fp": clar_fp, "fn": clar_fn, "tn": clar_tn,
            "precision": _rate(clar_tp, clar_tp + clar_fp),
            "recall": _rate(clar_tp, clar_tp + clar_fn),
            "false_clarification_rate": _rate(clar_fp, clar_fp + clar_tn),
        },
        "by_category": {k: {"correct": v[0], "total": v[1], "pct": _rate(v[0], v[1])} for k, v in sorted(by_cat.items())},
        "by_difficulty": {k: {"correct": v[0], "total": v[1], "pct": _rate(v[0], v[1])} for k, v in sorted(by_diff.items())},
        "clusters": dict(clusters.most_common()),
        "failures": failures,
    }
