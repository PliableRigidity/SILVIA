"""system_info: a deterministic, read-only snapshot of this computer.

Why a tool and not a prompt hint: the 8B worker must compose PowerShell to
answer "how much RAM / which GPU". With identical prompts it got the command
right in one benchmark run and wrong (misplaced parentheses, then six
flailing commands) in the next, because llama.cpp's greedy output still varies
with server cache state. Numbers read here never depend on the model.
"""
from __future__ import annotations

import asyncio
import os
import platform
import shutil


def _gib(n: float) -> str:
    return f"{n / 2**30:.1f} GiB"


async def _windows_names() -> tuple[str, list[str]]:
    """CPU model name and all display adapters, in one PowerShell call."""
    if os.name != "nt":
        return "", []
    try:
        p = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-Command",
            "(Get-CimInstance Win32_Processor).Name; '---'; (Get-CimInstance Win32_VideoController).Name",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        data, _ = await asyncio.wait_for(p.communicate(), timeout=20)
    except (OSError, asyncio.TimeoutError):
        return "", []
    text = data.decode(errors="replace")
    cpu_part, _, gpu_part = text.partition("---")
    cpu = next((l.strip() for l in cpu_part.splitlines() if l.strip()), "")
    return cpu, [l.strip() for l in gpu_part.splitlines() if l.strip()]


async def _gpus(adapters: list[str]) -> tuple[list[str], float]:
    """NVIDIA via nvidia-smi (accurate VRAM), plus any other adapters.
    Also returns the largest NVIDIA VRAM in GiB (0 if none)."""
    out: list[str] = []
    vram_gib = 0.0
    if shutil.which("nvidia-smi"):
        try:
            p = await asyncio.create_subprocess_exec(
                "nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            data, _ = await asyncio.wait_for(p.communicate(), timeout=10)
            for line in data.decode(errors="replace").splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 3:
                    out.append(f"{parts[0]} ({parts[1]} VRAM, driver {parts[2]})")
                    try:  # "16376 MiB"
                        vram_gib = max(vram_gib, float(parts[1].split()[0]) / 1024)
                    except (ValueError, IndexError):
                        pass
        except (OSError, asyncio.TimeoutError):
            pass
    for name in adapters:
        if not any(name in g for g in out):
            out.append(name)
    return out, vram_gib


# GGUF weights take ~0.6 GiB per billion parameters at 4-bit (Q4_K_M) and
# ~1.1 GiB at 8-bit, plus room for the context. The 8B worker, given only the
# specs, answered "what models can I run?" with "I don't have that
# information"; a stated rule of thumb gives it something factual to reason from.
def _model_sizing(vram_gib: float, ram_gib: float) -> str:
    parts = []
    if vram_gib >= 3:
        q4 = int((vram_gib - 2) / 0.6)
        q8 = int((vram_gib - 2) / 1.1)
        parts.append(f"fits fully in GPU memory (fast): models up to about {q4}B "
                     f"parameters at 4-bit, or {q8}B at 8-bit")
    total = int((vram_gib + ram_gib * 0.75 - 4) / 0.6)
    if total > 0:
        where = "GPU + RAM" if vram_gib >= 3 else "CPU and RAM"
        parts.append(f"split across {where} (slower): models up to about {total}B "
                     "parameters at 4-bit; mixture-of-experts models (e.g. 30B-A3B) "
                     "still run quickly this way")
    if not parts:
        return ""
    return ("Local AI models (estimate for llama.cpp GGUF files, ~0.6 GiB per billion "
            "parameters at 4-bit): " + ". ".join(parts) + ".")


def _silvia_models() -> str:
    try:
        from silvia.inference.model_registry import ModelRegistry
        specs = ModelRegistry().all()
    except Exception:
        return ""
    names = [f"{s.display_name or s.id} ({s.role.value})" for s in specs]
    return "Models SILVIA is set up to run here: " + "; ".join(names) if names else ""


async def system_info() -> str:
    import psutil

    vm = psutil.virtual_memory()
    cpu_name, adapters = await _windows_names()
    cpu = cpu_name or platform.processor() or platform.machine()
    try:
        freq = psutil.cpu_freq()
        # On Windows this is the rated base clock, not the turbo maximum
        # (an i9-13900HX reports 2.2 GHz; it boosts to 5.4).
        label = "base clock" if os.name == "nt" else "max"
        speed = f", {freq.max / 1000:.1f} GHz {label}" if freq and freq.max else ""
    except Exception:
        speed = ""
    lines = [
        f"OS: {platform.system()} {platform.release()} (version {platform.version()}), {platform.machine()}",
        f"Computer name: {platform.node()}",
        f"CPU: {cpu}; {psutil.cpu_count(logical=False)} cores / "
        f"{psutil.cpu_count(logical=True)} threads{speed}",
        f"RAM: {_gib(vm.total)} total ({vm.total:,} bytes), {_gib(vm.available)} available",
    ]
    gpus, vram_gib = await _gpus(adapters)
    lines.append("GPU: " + ("; ".join(gpus) if gpus else "none detected"))
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        disks.append(f"{part.mountpoint} {_gib(u.total)} total, {_gib(u.free)} free")
    lines.append("Disks: " + ("; ".join(disks) if disks else "unknown"))
    lines.append(f"Python: {platform.python_version()}")
    for extra in (_model_sizing(vram_gib, vm.total / 2**30), _silvia_models()):
        if extra:
            lines.append(extra)
    return "\n".join(lines)


def register_all(registry) -> None:
    from .registry import ToolDefinition
    registry.register(ToolDefinition(
        name="system_info",
        description=(
            "Get this computer's hardware and OS: CPU, total and available RAM, GPUs "
            "with VRAM, disks, OS version, and which sizes of local AI model fit. Use "
            "it first for any question about the machine's specs or what it can run; "
            "use execute_command only for details it doesn't cover."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        handler=system_info,
        timeout_seconds=40,
        category="system",
        tags=["system", "hardware", "specs", "ram", "memory", "gpu", "cpu", "disk"],
    ))
