"""
SILVIA CLI — main entry point.

Usage:
  python -m silvia                     # Interactive chat
  python -m silvia chat                # Interactive chat (explicit)
  python -m silvia serve               # Start all 3 model servers
  python -m silvia serve --wait        # Start servers then poll until all online
  python -m silvia doctor              # Health check
  python -m silvia models list         # List configured models
  python -m silvia models status       # Check model availability
  python -m silvia tools list          # List available tools
  python -m silvia skills list         # List installed skills
  python -m silvia skills import <src> # Import a skill
  python -m silvia benchmark run       # Run benchmark suite
  python -m silvia benchmark compare   # Compare benchmark results
  python -m silvia meta-harness run    # Run meta-harness optimization
  python -m silvia meta-harness status # Show experiment history
  python -m silvia meta-harness promote <id>   # Promote accepted experiment
  python -m silvia meta-harness rollback <id>  # Rollback an experiment
"""
from __future__ import annotations

import argparse
import asyncio
import sys


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="silvia",
        description="SILVIA — local-first personal engineering agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--version", action="version", version="SILVIA 4.0.0-next")
    p.add_argument("--profile", default=None, help="Execution profile override")
    p.add_argument("--model", default=None, help="Model role override (worker|orchestrator)")

    subs = p.add_subparsers(dest="command")

    # chat
    chat_p = subs.add_parser("chat", help="Interactive chat session")
    chat_p.add_argument("--no-stream", action="store_true", help="Disable streaming output")

    # serve
    serve_p = subs.add_parser(
        "serve",
        help="Start model servers (Ornith + worker). Router skipped by default — "
             "llama.exe only supports one active service at a time.",
    )
    serve_p.add_argument(
        "--wait", action="store_true",
        help="After launching, poll until servers are online (or timeout)",
    )
    serve_p.add_argument(
        "--timeout", type=int, default=120,
        help="Max seconds to wait for servers when --wait is used (default: 120)",
    )
    serve_p.add_argument(
        "--skip-ornith", action="store_true", help="Skip PolyStrata/Ornith (port 8080)",
    )
    serve_p.add_argument(
        "--skip-worker", action="store_true", help="Skip LFM2.5-8B worker (port 8081)",
    )
    serve_p.add_argument(
        "--with-router", action="store_true",
        help="Also start LFM2.5-350M router (port 8082). WARNING: stops the worker first "
             "— llama.exe can only run one llama service at a time.",
    )

    # doctor
    subs.add_parser("doctor", help="Health check — verify models, tools and services")

    # models
    models_p = subs.add_parser("models", help="Model management")
    models_sub = models_p.add_subparsers(dest="models_command")
    models_sub.add_parser("list", help="List configured models")
    models_sub.add_parser("status", help="Check model availability")

    # tools
    tools_p = subs.add_parser("tools", help="Tool management")
    tools_sub = tools_p.add_subparsers(dest="tools_command")
    t_list = tools_sub.add_parser("list", help="List available tools")
    t_list.add_argument("--category", default=None, help="Filter by category")

    # skills
    skills_p = subs.add_parser("skills", help="Skill management")
    skills_sub = skills_p.add_subparsers(dest="skills_command")
    skills_sub.add_parser("list", help="List installed skills")
    skills_import = skills_sub.add_parser("import", help="Import a skill from path or git URL")
    skills_import.add_argument("source", help="Local path or git URL")

    # benchmark
    bench_p = subs.add_parser("benchmark", help="Benchmark suite")
    bench_sub = bench_p.add_subparsers(dest="bench_command")
    b_run = bench_sub.add_parser("run", help="Run benchmark suite")
    b_run.add_argument("--categories", nargs="+", default=None)
    b_run.add_argument("--tasks", nargs="+", default=None)
    bench_sub.add_parser("compare", help="Compare benchmark results")

    # meta-harness
    meta_p = subs.add_parser("meta-harness", help="Meta-harness optimization")
    meta_sub = meta_p.add_subparsers(dest="meta_command")
    m_run = meta_sub.add_parser("run", help="Run optimization loop")
    m_run.add_argument("--iterations", type=int, default=None)
    meta_sub.add_parser("status", help="Show experiment history")
    m_promote = meta_sub.add_parser("promote", help="Promote accepted experiment")
    m_promote.add_argument("experiment_id")
    m_rollback = meta_sub.add_parser("rollback", help="Rollback an experiment")
    m_rollback.add_argument("experiment_id")

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    # Apply global overrides
    if args.profile:
        import silvia.config as cfg
        cfg.EXECUTION_PROFILE = args.profile

    command = args.command or "chat"

    try:
        if command == "chat":
            asyncio.run(_cmd_chat(args))
        elif command == "serve":
            asyncio.run(_cmd_serve(args))
        elif command == "doctor":
            asyncio.run(_cmd_doctor())
        elif command == "models":
            asyncio.run(_cmd_models(args))
        elif command == "tools":
            _cmd_tools(args)
        elif command == "skills":
            asyncio.run(_cmd_skills(args))
        elif command == "benchmark":
            asyncio.run(_cmd_benchmark(args))
        elif command == "meta-harness":
            asyncio.run(_cmd_meta_harness(args))
        else:
            asyncio.run(_cmd_chat(args))
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(0)


# ── Commands ───────────────────────────────────────────────────────────────────

async def _cmd_chat(args) -> None:
    from silvia.cli.session import ChatSession
    session = ChatSession()
    await session.run()


async def _cmd_serve(args) -> None:
    import subprocess
    import time
    from pathlib import Path
    from silvia.cli import display as d

    scripts_dir = Path(__file__).parent.parent.parent / "scripts"

    with_router = getattr(args, "with_router", False)

    # llama.exe (Windows App) supports only ONE active service at a time.
    # Worker and router share that slot — router is opt-in only.
    if with_router and not getattr(args, "skip_worker", False):
        d.warn("--with-router will stop the worker service. Only the router will be active.")

    servers = []
    if not getattr(args, "skip_ornith", False):
        servers.append(("Ornith 1.5 35B  (PolyStrata)", "start_polystrata.bat", 8080))
    if not getattr(args, "skip_worker", False):
        servers.append(("LFM2.5-8B       (worker)    ", "start_worker.bat",     8081))
    if with_router:
        servers.append(("LFM2.5-350M     (router CPU)", "start_router.bat",     8082))

    if not servers:
        d.warn("All servers skipped — nothing to start.")
        return

    d.section("Starting SILVIA Model Servers")
    if not with_router:
        d.info("Router skipped (rule-based routing active). Pass --with-router to enable it.")

    procs = []
    for label, bat, port in servers:
        bat_path = scripts_dir / bat
        if not bat_path.exists():
            d.error(f"Script not found: {bat_path}")
            continue
        d.status(f"[port {port}]  {label}")
        try:
            proc = subprocess.Popen(
                ["cmd", "/k", str(bat_path)],
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            procs.append((label, port, proc))
        except Exception as e:
            d.error(f"Failed to launch {bat}: {e}")

    if not procs:
        return

    print()
    d.info(f"{len(procs)} server window(s) opened.")

    if not getattr(args, "wait", False):
        d.info("Run 'python -m silvia doctor' to check when they're ready.")
        d.info("(Pass --wait to poll automatically.)")
        return

    # ── Poll until all online or timeout ──────────────────────────────────────
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole

    timeout = getattr(args, "timeout", 120)
    poll_interval = 5
    deadline = time.monotonic() + timeout

    target_roles = set()
    if not getattr(args, "skip_ornith", False):
        target_roles.add(ModelRole.ORCHESTRATOR)
    if not getattr(args, "skip_worker", False):
        target_roles.add(ModelRole.WORKER)
    if with_router:
        target_roles.add(ModelRole.ROUTER)

    print()
    d.info(f"Waiting up to {timeout}s for servers to become ready...")
    mm = get_model_manager()

    while time.monotonic() < deadline:
        await asyncio.sleep(poll_interval)
        availability = await mm.check_all()
        online = {r for r in target_roles if availability.get(r, False)}
        waiting = target_roles - online

        status_parts = []
        for role in target_roles:
            ok = role in online
            status_parts.append(f"{'OK' if ok else '--'} {role.value}")
        d.status("  ".join(status_parts))

        if not waiting:
            print()
            d.info("All servers online.")
            return

    # Timeout
    print()
    availability = await mm.check_all()
    still_down = [r.value for r in target_roles if not availability.get(r, False)]
    d.warn(f"Timed out after {timeout}s. Still offline: {', '.join(still_down)}")
    d.info("Servers may still be loading (first run downloads models). Check the windows.")


async def _cmd_doctor() -> None:
    from silvia.cli import display as d
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole
    from silvia.tools.registry import get_tool_registry

    d.section("SILVIA Doctor")

    mm = get_model_manager()
    availability = await mm.check_all()

    d.section("Models")
    reg = mm.registry()
    rows = []
    for role in ModelRole:
        spec = reg.get(role)
        ok = availability.get(role, False)
        status = "OK online" if ok else "XX offline"
        rows.append([role.value, spec.display_name, spec.base_url, status])
    d.table(["Role", "Model", "Endpoint", "Status"], rows)

    d.section("Tools")
    tool_reg = get_tool_registry()
    tools = tool_reg.list_tools()
    d.info(f"{len(tools)} tools registered")
    cats = {}
    for t in tools:
        cats.setdefault(t.category, 0)
        cats[t.category] += 1
    for cat, count in sorted(cats.items()):
        d.info(f"  {cat}: {count}")

    d.section("Skills")
    from silvia.skills.registry import get_skill_registry
    skill_reg = get_skill_registry()
    skills = skill_reg.list_skills()
    d.info(f"{len(skills)} skills installed")

    d.section("Configuration")
    import silvia.config as cfg
    d.info(f"Profile: {cfg.EXECUTION_PROFILE}")
    d.info(f"PolyStrata: {cfg.POLYSTRATA_BASE_URL}")
    d.info(f"Worker: {cfg.LLAMACPP_WORKER_URL}")
    d.info(f"Router: {cfg.LLAMACPP_ROUTER_URL}")

    online = sum(1 for v in availability.values() if v)
    print()
    if online == 0:
        d.error("No inference backends reachable. Start the model servers first.")
        d.info("See: scripts/start_worker.bat and scripts/start_polystrata.bat")
    elif online == 3:
        d.info("All systems operational.")
    else:
        d.warn(f"{online}/3 models available. Some features may be limited.")


async def _cmd_models(args) -> None:
    from silvia.cli import display as d
    from silvia.inference.model_manager import get_model_manager
    from silvia.inference.model_registry import ModelRole

    sub = getattr(args, "models_command", "list")
    mm = get_model_manager()

    if sub == "status":
        d.section("Model Status")
        availability = await mm.check_all()
        reg = mm.registry()
        for role in ModelRole:
            spec = reg.get(role)
            ok = availability.get(role, False)
            icon = "OK" if ok else "XX"
            print(f"  {icon} {role.value:15} {spec.display_name}")
    else:
        d.section("Configured Models")
        reg = mm.registry()
        rows = []
        for spec in reg.all():
            rows.append([
                spec.role.value, spec.display_name, spec.backend.value,
                spec.base_url, str(spec.context_length),
            ])
        d.table(["Role", "Name", "Backend", "URL", "Context"], rows)


def _cmd_tools(args) -> None:
    from silvia.cli import display as d
    from silvia.tools.registry import get_tool_registry

    sub = getattr(args, "tools_command", "list")
    if sub == "list":
        reg = get_tool_registry()
        cat_filter = getattr(args, "category", None)
        tools = reg.list_tools(category=cat_filter)
        d.section(f"Tools ({len(tools)})")
        rows = [[t.name, t.category, t.description[:60]] for t in sorted(tools, key=lambda t: t.name)]
        d.table(["Name", "Category", "Description"], rows)


async def _cmd_skills(args) -> None:
    from silvia.cli import display as d
    from silvia.skills.registry import get_skill_registry

    sub = getattr(args, "skills_command", "list")
    reg = get_skill_registry()

    if sub == "list":
        skills = reg.list_skills()
        d.section(f"Installed Skills ({len(skills)})")
        if not skills:
            d.info("No skills installed. Use 'silvia skills import <path>' to add one.")
            return
        rows = [[s.name, s.version, s.description[:60]] for s in skills]
        d.table(["Name", "Version", "Description"], rows)

    elif sub == "import":
        source = args.source
        d.info(f"Importing skill from: {source}")
        try:
            if source.startswith("http") or source.startswith("git@"):
                spec = reg.import_from_git(source)
            else:
                spec = reg.import_from_path(source)
            d.info(f"Imported: {spec.name} v{spec.version}")
            issues = spec.compatibility_issues()
            if issues:
                for issue in issues:
                    d.warn(issue)
        except Exception as e:
            d.error(f"Import failed: {e}")


async def _cmd_benchmark(args) -> None:
    from silvia.cli import display as d
    from silvia.benchmark.runner import BenchmarkRunner
    from silvia import config as cfg

    sub = getattr(args, "bench_command", "run")

    if sub == "run":
        d.section("Benchmark")
        d.info("Checking model availability...")
        from silvia.inference.model_manager import get_model_manager
        mm = get_model_manager()
        await mm.check_all()

        runner = BenchmarkRunner()
        cats = getattr(args, "categories", None)
        task_ids = getattr(args, "tasks", None)

        async def progress(msg: str):
            d.status(msg)

        result = await runner.run(task_ids=task_ids, categories=cats, progress_callback=progress)

        print()
        d.section("Results")
        print(f"  Pass rate: {result.passed}/{result.total} ({result.success_rate:.1%})")
        print(f"  Avg time:  {result.avg_duration:.1f}s")
        print()
        for cat, info in result.by_category().items():
            icon = "OK" if info["rate"] >= 0.8 else "XX"
            print(f"  {icon} {cat}: {info['passed']}/{info['total']}")
        print()
        saved = cfg.BENCHMARK_RESULTS_DIR / f"bench_{result.run_id}.json"
        d.info(f"Results saved to {saved}")

    elif sub == "compare":
        d.section("Benchmark Comparison")
        import json as _json
        from silvia import config as cfg
        results_dir = cfg.BENCHMARK_RESULTS_DIR
        if not results_dir.exists():
            d.info("No benchmark results found. Run 'silvia benchmark run' first.")
            return
        files = sorted(results_dir.glob("bench_*.json"))[-5:]
        for f in files:
            data = _json.loads(f.read_text())
            rate = data.get("success_rate", 0)
            icon = "OK" if rate >= 0.8 else "·"
            print(f"  {icon} {f.stem}: {rate:.1%} ({data.get('passed',0)}/{data.get('total',0)})")


async def _cmd_meta_harness(args) -> None:
    from silvia.cli import display as d
    from silvia.meta_harness.experiment import MetaHarness, ExperimentStatus
    from silvia.inference.model_manager import get_model_manager

    sub = getattr(args, "meta_command", "status")
    mh = MetaHarness()

    if sub == "run":
        d.section("Meta-Harness Optimization")
        d.info("Checking model availability...")
        mm = get_model_manager()
        await mm.check_all()

        iterations = getattr(args, "iterations", None)

        async def progress(msg: str):
            d.status(msg)

        experiments = await mh.run(max_iterations=iterations, progress_callback=progress)

        print()
        d.section("Experiment Results")
        for exp in experiments:
            icon = "OK" if exp.status == ExperimentStatus.ACCEPTED else "XX"
            print(f"  {icon} [{exp.experiment_id}] {exp.name}: "
                  f"{exp.baseline_score:.3f} → {exp.candidate_score:.3f} "
                  f"({exp.improvement:+.3f}) — {exp.notes[:60]}")

    elif sub == "status":
        d.section("Meta-Harness History")
        history = mh.history()
        if not history:
            d.info("No experiments run yet. Use 'silvia meta-harness run' to start.")
            return
        for h in history[-10:]:
            icon = "OK" if h["status"] == "accepted" else ("XX" if h["status"] == "rejected" else "·")
            print(f"  {icon} [{h['experiment_id']}] {h['name']}: "
                  f"score {h['baseline_score']:.3f}→{h['candidate_score']:.3f} "
                  f"({h['improvement']:+.3f})")

    elif sub == "promote":
        exp_id = args.experiment_id
        result = mh.promote(exp_id)
        d.info(result)

    elif sub == "rollback":
        exp_id = args.experiment_id
        result = mh.rollback(exp_id)
        d.info(result)
