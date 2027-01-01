"""CLI entry point and command groups (`silvia ...`)."""
from __future__ import annotations

import asyncio
import subprocess
import sys

import pytest

from silvia.cli.main import build_parser


@pytest.mark.parametrize("argv,command", [
    ([], None),
    (["chat"], "chat"),
    (["run", "list", "files"], "run"),
    (["server"], "server"),
    (["status"], "status"),
    (["doctor"], "doctor"),
    (["models", "serve", "--wait"], "models"),
    (["agents", "run", "explorer", "find x"], "agents"),
    (["tools", "list"], "tools"),
    (["skills", "list"], "skills"),
    (["benchmark", "run", "--label", "x"], "benchmark"),
    (["meta-harness", "status"], "meta-harness"),
    (["config", "paths"], "config"),
    (["--model", "orchestrator", "run", "hi"], "run"),
])
def test_every_documented_command_parses(argv, command):
    args = build_parser().parse_args(argv)
    assert args.command == command


def test_run_joins_task_words():
    args = build_parser().parse_args(["run", "what", "gpu", "--yes"])
    assert args.task == ["what", "gpu"] and args.yes


def _silvia(*argv, stdin=None):
    return subprocess.run([sys.executable, "-m", "silvia", *argv], capture_output=True,
                          text=True, input=stdin, timeout=60, encoding="utf-8", errors="replace")


def test_server_is_honest_about_not_existing():
    r = _silvia("server")
    assert r.returncode == 2 and "no persistent background service yet" in r.stdout


def test_config_paths_separates_code_and_data():
    r = _silvia("config", "paths")
    assert r.returncode == 0
    assert "code (package)" in r.stdout and "runtime data" in r.stdout


def test_version_matches_package():
    from silvia import __version__
    assert _silvia("--version").stdout.strip() == f"SILVIA {__version__}"


def test_unattended_run_declines_commands(monkeypatch):
    from silvia.cli.main import _make_approver

    class NoTty:
        def isatty(self):
            return False
    monkeypatch.setattr(sys, "stdin", NoTty())
    assert asyncio.run(_make_approver(False)("execute_command", {"command": "del x"})) is False
    assert asyncio.run(_make_approver(True)("execute_command", {"command": "echo"})) is True


def test_run_without_models_exits_3(monkeypatch):
    import silvia.inference.model_manager as mmod
    from silvia.cli import main as cli

    class Down:
        async def check_all(self):
            return {}

        async def close_all(self):
            pass
    monkeypatch.setattr(mmod, "get_model_manager", lambda: Down())
    args = build_parser().parse_args(["run", "hello"])
    assert asyncio.run(cli._cmd_run(args)) == 3


def test_cwd_outside_home_becomes_a_workspace_root(tmp_path):
    code = ("import silvia.config as c; import pathlib; "
            "print(pathlib.Path.cwd().resolve() in c.FS_READ_ROOTS)")
    import os
    env = {k: v for k, v in os.environ.items() if k not in ("FS_READ_ROOTS", "FS_WRITE_ROOTS")}
    from silvia import config
    env["PYTHONPATH"] = str(config.PACKAGE_DIR.parent)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True,
                       text=True, env=env, timeout=60)
    assert r.stdout.strip() == "True", r.stderr


def test_nul_stdin_is_not_interactive(monkeypatch):
    """Windows reports isatty() True for NUL; approvals must not wait on it."""
    import os
    from silvia.cli import main
    with open(os.devnull, "r") as devnull:
        monkeypatch.setattr(sys, "stdin", devnull)
        assert main.stdin_is_interactive() is False


def test_run_declines_without_terminal_and_keeps_stdout_clean(monkeypatch, capsys):
    import os
    from silvia.cli import main
    approve = main._make_approver(auto_yes=False)
    with open(os.devnull, "r") as devnull:
        monkeypatch.setattr(sys, "stdin", devnull)
        ok = asyncio.run(approve("execute_command", {"command": "pwd"}))
    out = capsys.readouterr()
    assert ok is False
    assert out.out == ""                         # nothing on stdout
    assert "declined: no terminal" in out.err


def test_narrow_console_output_uses_lookalikes_not_question_marks():
    import io
    from silvia.cli import main
    main._safe_console()                         # registers the handler
    buf = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="silvia_fallback")
    buf.write("63.7\u202fGiB \u2011 it doesn\u2019t \u2192 ok \u4e2d")
    buf.flush()
    assert buf.buffer.getvalue().decode("ascii") == "63.7 GiB - it doesn't -> ok ?"


# ── silvia models serve: the router shares the worker's llama service ─────────

def test_router_defaults_to_the_worker_service():
    import silvia.config as cfg
    import os
    if "LLAMACPP_ROUTER_URL" not in os.environ:
        assert cfg.LLAMACPP_ROUTER_URL == cfg.LLAMACPP_WORKER_URL


class _FakeProc:
    pass


def _serve(monkeypatch, argv):
    """Run _cmd_serve with process launching and model calls stubbed."""
    import os
    import silvia.cli.main as m
    import silvia.config as cfg
    from silvia.inference.model_registry import ModelRole
    if os.name != "nt":
        pytest.skip("serve launches Windows scripts")
    monkeypatch.setattr(cfg, "LLAMACPP_ROUTER_URL", cfg.LLAMACPP_WORKER_URL)
    launched, loaded = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: launched.append(cmd[-1]) or _FakeProc())

    class Client:
        async def chat(self, messages, **kw):
            loaded.append(kw)

    class MM:
        async def check_all(self):
            return {r: True for r in ModelRole}

        def client(self, role):
            assert role == ModelRole.ROUTER
            return Client()
    monkeypatch.setattr("silvia.inference.model_manager.get_model_manager", lambda: MM())
    monkeypatch.setattr(asyncio, "sleep", lambda s: _noop())      # no real polling delay
    asyncio.run(m._cmd_serve(build_parser().parse_args(argv)))
    return [p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in launched], loaded


async def _noop():
    return None


def test_serve_starts_two_servers_and_loads_the_router(monkeypatch, capsys):
    scripts, loaded = _serve(monkeypatch, ["models", "serve", "--wait"])
    assert scripts == ["start_polystrata.bat", "start_worker.bat"]   # never start_router.bat
    assert len(loaded) == 1                                           # one warm-up request
    out = capsys.readouterr().out
    assert "served by the worker's llama service" in out and "router model loaded" in out


def test_serve_skip_router_and_the_old_flag(monkeypatch, capsys):
    scripts, loaded = _serve(monkeypatch, ["models", "serve", "--wait", "--skip-router"])
    assert scripts == ["start_polystrata.bat", "start_worker.bat"] and loaded == []
    scripts, loaded = _serve(monkeypatch, ["serve", "--wait", "--with-router"])
    assert "no longer needed" in capsys.readouterr().out and len(loaded) == 1
