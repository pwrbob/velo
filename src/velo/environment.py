"""Machine-state capture for benchmark environment snapshots.

Records what affects timings on a shared workstation: CPU model and
counts, governor, turbo state, frequency bounds, load, memory, and GPU
inventory/clocks when ``nvidia-smi`` is available. Probes registered by
third-party plugins are merged into the snapshot.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CPU = Path("/sys/devices/system/cpu")
GPU_FIELDS = ["name", "memory.total", "driver_version", "compute_cap"]
GPU_CLOCK_FIELDS = ["clocks.sm", "clocks.max.sm", "temperature.gpu"]


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _nvidia_smi(fields: list[str]) -> list[dict[str, str]]:
    query = ",".join(fields)
    try:
        result = subprocess.run(
            ["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    devices: list[dict[str, str]] = []
    for line in result.stdout.strip().splitlines():
        values = [v.strip() for v in line.split(",")]
        if len(values) != len(fields):
            continue
        devices.append(dict(zip(fields, values, strict=True)))
    return devices


def gpu_inventory() -> list[dict[str, str]]:
    """GPU identity rows (nvidia-smi), empty without GPUs."""
    return _nvidia_smi(GPU_FIELDS)


def gpu_inventory_json() -> str:
    """The GPU inventory as a JSON string."""
    return json.dumps(gpu_inventory())


def gpu_state() -> list[dict[str, str]]:
    """Per-device clocks and temperature snapshot."""
    return _nvidia_smi(GPU_CLOCK_FIELDS)


def cpu_model() -> str:
    """The CPU model name from /proc/cpuinfo, or 'unknown'."""
    try:
        info = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    for line in info.splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def memory_bytes() -> int | None:
    """Total physical memory in bytes, when /proc/meminfo is readable."""
    try:
        info = Path("/proc/meminfo").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in info.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) * 1024
    return None


def host_identity() -> dict[str, Any]:
    """Identity of the current host for a hardware row."""
    return {
        "hostname": socket.gethostname(),
        "cpu_model": cpu_model(),
        "cpu_cores": os.cpu_count() or 1,
        "ram_bytes": memory_bytes(),
        "gpus_json": gpu_inventory_json(),
    }


def machine_state(probes: list[Any] | None = None) -> dict[str, Any]:
    """Capture the current machine state.

    Args:
        probes: Optional objects with a ``capture()`` method returning a
            mapping; each mapping is merged under its class name.

    Returns:
        A JSON-serializable dict. Missing values are None.
    """
    governor = _read(CPU / "cpu0" / "cpufreq" / "scaling_governor")
    turbo = _read(Path("/sys/devices/system/cpu/intel_pstate/no_turbo"))
    mhz_min = _read(CPU / "cpu0" / "cpufreq" / "scaling_min_freq")
    mhz_max = _read(CPU / "cpu0" / "cpufreq" / "scaling_max_freq")
    state: dict[str, Any] = {
        "governor": governor,
        "no_turbo": turbo,
        "mhz_min": (int(mhz_min) // 1000 if mhz_min else None),
        "mhz_max": (int(mhz_max) // 1000 if mhz_max else None),
        "nproc": os.cpu_count(),
        "loadavg": list(os.getloadavg()),
        "gpus": gpu_state(),
    }
    for probe in probes or []:
        name = type(probe).__name__
        try:
            state[name] = probe.capture()
        except Exception:  # noqa: BLE001 - a probe must not kill a run
            logger.warning("environment probe %s failed", name, exc_info=True)
    return state


def machine_state_json(probes: list[Any] | None = None, **extras: Any) -> str:
    """Return machine_state() as a JSON string with extra keys."""
    state = machine_state(probes)
    state.update(extras)
    return json.dumps(state)
