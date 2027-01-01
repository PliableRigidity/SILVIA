"""
Meta-harness experiment manager.

The meta-harness improves SILVIA's harness configuration through controlled
experimentation. It never modifies the production harness directly — changes
are tested in isolation and only promoted with explicit approval.

Optimization targets (Phase 1): system prompts, tool descriptions, routing policies.
Phase 2 (future): harness code changes in isolated worktrees.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

log = logging.getLogger(__name__)


class ExperimentStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    EVALUATING = "evaluating"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FAILED = "failed"


def _valid_change(change: object) -> bool:
    """Only changes the benchmark can apply: a real profile for EXECUTION_PROFILE."""
    from silvia import config as cfg
    return (isinstance(change, dict) and set(change) == {"EXECUTION_PROFILE"}
            and change["EXECUTION_PROFILE"] in cfg.EXECUTION_PROFILES
            and change["EXECUTION_PROFILE"] != cfg.EXECUTION_PROFILE)


@dataclass
class CandidateChange:
    """A proposed configuration change to the harness."""
    target: str         # e.g. "system_prompt", "tool_description", "routing_policy"
    description: str
    change: dict[str, Any]  # The actual change (key/value config overrides)
    rationale: str = ""


@dataclass
class Experiment:
    experiment_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""
    status: ExperimentStatus = ExperimentStatus.PENDING
    candidate: Optional[CandidateChange] = None
    baseline_score: float = 0.0
    candidate_score: float = 0.0
    baseline_results: dict = field(default_factory=dict)
    candidate_results: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    notes: str = ""

    @property
    def improvement(self) -> float:
        return self.candidate_score - self.baseline_score

    def to_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "name": self.name,
            "status": self.status.value,
            "candidate": {
                "target": self.candidate.target,
                "description": self.candidate.description,
                "rationale": self.candidate.rationale,
            } if self.candidate else None,
            "baseline_score": round(self.baseline_score, 4),
            "candidate_score": round(self.candidate_score, 4),
            "improvement": round(self.improvement, 4),
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "notes": self.notes,
        }


class MetaHarness:
    """
    Runs the meta-optimization loop:

    1. Run baseline benchmark
    2. Propose a candidate config change (via model or heuristic)
    3. Apply change in an isolated test environment
    4. Run benchmark again
    5. Accept or reject based on objective metrics
    6. Record result; repeat within budget
    """

    def __init__(self):
        from silvia import config as cfg
        self._history_dir = cfg.META_HARNESS_DIR
        self._history_dir.mkdir(parents=True, exist_ok=True)
        self._experiments: list[Experiment] = []
        self._load_history()

    # ── Main loop ──────────────────────────────────────────────────────────────

    async def run(
        self,
        max_iterations: int | None = None,
        categories: list[str] | None = None,
        progress_callback=None,
    ) -> list[Experiment]:
        from silvia import config as cfg
        max_iters = max_iterations or cfg.META_MAX_ITERATIONS
        completed: list[Experiment] = []

        for i in range(max_iters):
            if progress_callback:
                await progress_callback(f"Meta-harness iteration {i+1}/{max_iters}")

            exp = await self._run_iteration(categories=categories)
            completed.append(exp)
            self._save_experiment(exp)

            if progress_callback:
                status = "ACCEPTED" if exp.status == ExperimentStatus.ACCEPTED else "REJECTED"
                await progress_callback(
                    f"  [{status}] {exp.name}: "
                    f"baseline={exp.baseline_score:.3f} → candidate={exp.candidate_score:.3f} "
                    f"(Δ={exp.improvement:+.3f})"
                )

        return completed

    async def _run_iteration(self, categories: list[str] | None = None) -> Experiment:
        exp = Experiment(name=f"meta-exp-{len(self._experiments)+1}")
        self._experiments.append(exp)
        exp.status = ExperimentStatus.RUNNING

        try:
            # Step 1: Run baseline
            exp.status = ExperimentStatus.RUNNING
            baseline = await self._run_benchmark(categories=categories, config_override=None)
            exp.baseline_results = baseline
            exp.baseline_score = baseline.get("success_rate", 0.0)

            # Step 2: Propose a candidate change
            candidate = await self._propose_candidate(baseline)
            exp.candidate = candidate

            # Step 3: Apply candidate in isolation and re-run benchmark
            exp.status = ExperimentStatus.EVALUATING
            candidate_result = await self._run_benchmark(
                categories=categories,
                config_override=candidate.change if candidate else None,
            )
            exp.candidate_results = candidate_result
            exp.candidate_score = candidate_result.get("success_rate", 0.0)

            # Step 4: Accept or reject
            if exp.improvement > 0.02:  # 2% improvement threshold
                exp.status = ExperimentStatus.ACCEPTED
                exp.notes = f"Accepted: +{exp.improvement:.1%} improvement"
            else:
                exp.status = ExperimentStatus.REJECTED
                exp.notes = f"Rejected: improvement {exp.improvement:.1%} below threshold"

        except Exception as e:
            exp.status = ExperimentStatus.FAILED
            exp.notes = f"Failed: {e}"
            log.exception("Meta-harness iteration failed")

        exp.completed_at = time.time()
        return exp

    async def _run_benchmark(
        self,
        categories: list[str] | None = None,
        config_override: dict | None = None,
    ) -> dict:
        """Run the benchmark, optionally with a temporary config override."""
        from silvia.benchmark.runner import BenchmarkRunner

        # Apply config overrides temporarily
        old_values: dict[str, Any] = {}
        if config_override:
            import silvia.config as cfg
            for key, value in config_override.items():
                if hasattr(cfg, key):
                    old_values[key] = getattr(cfg, key)
                    setattr(cfg, key, value)

        try:
            runner = BenchmarkRunner()
            # Only run routing/instruction tasks (don't need live models for meta-harness smoke test)
            safe_categories = categories or ["routing", "instruction_following", "permissions"]
            result = await runner.run(categories=safe_categories)
            return result.to_dict()
        finally:
            # Restore config
            if config_override:
                import silvia.config as cfg
                for key, value in old_values.items():
                    setattr(cfg, key, value)

    async def _propose_candidate(self, baseline_results: dict) -> CandidateChange:
        """Propose a candidate improvement. Uses model if available, else heuristic."""
        from silvia.inference.model_manager import get_model_manager
        from silvia.inference.model_registry import ModelRole

        mm = get_model_manager()

        # Try model-based proposal
        for role in [ModelRole.ORCHESTRATOR, ModelRole.WORKER]:
            if mm.is_available(role):
                try:
                    return await self._propose_with_model(baseline_results, mm.client(role))
                except Exception as e:
                    log.warning("Model-based proposal failed: %s", e)

        # Heuristic fallback
        return self._heuristic_proposal(baseline_results)

    async def _propose_with_model(self, baseline_results: dict, client) -> CandidateChange:
        from silvia import config as cfg
        from silvia.inference.base import ChatMessage

        failed_cats = [
            f"{cat}: {info['passed']}/{info['total']}"
            for cat, info in baseline_results.get("by_category", {}).items()
            if info["rate"] < 0.8
        ]

        prompt = (
            "You are helping improve an AI agent's configuration. "
            "Here are benchmark results showing areas of weakness:\n"
            f"Overall pass rate: {baseline_results.get('success_rate', 0):.1%}\n"
            f"Weak categories: {failed_cats}\n\n"
            "Suggest ONE specific, concrete, testable improvement to the SILVIA agent's configuration. "
            "Focus on routing policy adjustments (e.g., adjusting which patterns route to orchestrator vs worker). "
            "Respond in JSON format:\n"
            '{"target": "routing_policy|system_prompt|tool_description", '
            '"description": "one-line description", '
            '"rationale": "why this will help", '
            '"change": {"CONFIG_KEY": "new_value"}}\n'
            "Only suggest changes to EXECUTION_PROFILE, with one of these values: "
            + ", ".join(p for p in cfg.EXECUTION_PROFILES if p != cfg.EXECUTION_PROFILE)
        )

        result = await client.chat(
            [ChatMessage.user(prompt)],
            temperature=0.3,
            max_tokens=300,
        )

        try:
            # Extract JSON from response
            import re
            m = re.search(r'\{.*\}', result.content, re.DOTALL)
            if m:
                data = json.loads(m.group())
                change = data.get("change", {})
                if _valid_change(change):
                    return CandidateChange(
                        target=data.get("target", "routing_policy"),
                        description=data.get("description", "Model-proposed change"),
                        rationale=data.get("rationale", ""),
                        change=change,
                    )
                log.warning("Ignoring model proposal that is not a valid change: %s", change)
        except Exception:
            pass

        return self._heuristic_proposal({})

    def _heuristic_proposal(self, baseline_results: dict) -> CandidateChange:
        """Deterministic fallback when no model can propose: try the next profile.

        The profiles cycle in cfg.EXECUTION_PROFILES order, so successive
        iterations compare each real alternative to the current one.
        """
        from silvia import config as cfg
        profiles = list(cfg.EXECUTION_PROFILES)
        current = cfg.EXECUTION_PROFILE if cfg.EXECUTION_PROFILE in profiles else profiles[0]
        tried = sum(1 for e in self._experiments if e.candidate is not None)
        others = [p for p in profiles if p != current]
        nxt = others[tried % len(others)]
        return CandidateChange(
            target="routing_policy",
            description=f"Test the {nxt} execution profile",
            rationale=f"Compare {nxt} routing with the current {current} profile",
            change={"EXECUTION_PROFILE": nxt},
        )

    # ── History ────────────────────────────────────────────────────────────────

    def history(self) -> list[dict]:
        return [e.to_dict() for e in self._experiments]

    def latest(self) -> Optional[Experiment]:
        return self._experiments[-1] if self._experiments else None

    def accepted_experiments(self) -> list[Experiment]:
        return [e for e in self._experiments if e.status == ExperimentStatus.ACCEPTED]

    def promote(self, experiment_id: str) -> str:
        """Promote an accepted candidate change to the production config."""
        exp = next((e for e in self._experiments if e.experiment_id == experiment_id), None)
        if exp is None:
            return f"Experiment {experiment_id} not found"
        if exp.status != ExperimentStatus.ACCEPTED:
            return f"Experiment {experiment_id} is not in ACCEPTED state (status: {exp.status.value})"
        if not exp.candidate or not exp.candidate.change:
            return "No config change to promote"

        import silvia.config as cfg
        promoted = []
        for key, value in exp.candidate.change.items():
            if hasattr(cfg, key):
                old = getattr(cfg, key)
                setattr(cfg, key, value)
                promoted.append(f"{key}: {old!r} → {value!r}")
        self._save_experiment(exp)
        return f"Promoted {len(promoted)} change(s): " + "; ".join(promoted)

    def rollback(self, experiment_id: str) -> str:
        """Rollback: reject a previously accepted experiment."""
        exp = next((e for e in self._experiments if e.experiment_id == experiment_id), None)
        if exp is None:
            return f"Experiment {experiment_id} not found"
        exp.status = ExperimentStatus.REJECTED
        exp.notes += " [manually rolled back]"
        self._save_experiment(exp)
        return f"Rolled back experiment {experiment_id}"

    def _save_experiment(self, exp: Experiment) -> None:
        path = self._history_dir / f"exp_{exp.experiment_id}.json"
        path.write_text(json.dumps(exp.to_dict(), indent=2), encoding="utf-8")

    def _load_history(self) -> None:
        for path in sorted(self._history_dir.glob("exp_*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                exp = Experiment(
                    experiment_id=data["experiment_id"],
                    name=data.get("name", ""),
                    status=ExperimentStatus(data.get("status", "failed")),
                    baseline_score=data.get("baseline_score", 0.0),
                    candidate_score=data.get("candidate_score", 0.0),
                    created_at=data.get("created_at", 0.0),
                    completed_at=data.get("completed_at"),
                    notes=data.get("notes", ""),
                )
                self._experiments.append(exp)
            except Exception as e:
                log.warning("Could not load experiment %s: %s", path, e)
