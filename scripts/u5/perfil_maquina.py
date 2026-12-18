#!/usr/bin/env python3
"""Perfil reproducible de la máquina para HARDWARE_PLAN.md y el video U5.

No modifica nada. Sirve para mostrar CPU, GPU, memoria, disco y los
dispositivos que OpenVINO expone realmente.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def run(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def sysctl(nombre: str) -> str:
    return run(["sysctl", "-n", nombre])


def sin_identificadores(valor):
    """El perfil se publica: fuera seriales, UUID y UDID del equipo."""
    if isinstance(valor, dict):
        limpio = {}
        for k, v in valor.items():
            if any(x in k.lower() for x in ("serial", "uuid", "udid", "activation_lock")):
                continue
            limpio[k] = sin_identificadores(v)
        return limpio
    if isinstance(valor, list):
        return [sin_identificadores(x) for x in valor]
    return valor


def main() -> int:
    os.environ.setdefault("OPENVINO_TELEMETRY_OPTOUT", "1")
    mem_bytes = int(sysctl("hw.memsize") or 0)
    perf = run(["sysctl", "-n", "hw.nperflevels"])
    perf_levels = {}
    if perf and perf.isdigit():
        for i in range(int(perf)):
            perf_levels[f"nivel_{i}_cpus"] = sysctl(f"hw.perflevel{i}.physicalcpu")
            perf_levels[f"nivel_{i}_nombre"] = sysctl(f"hw.perflevel{i}.name")
    gpu_json = {}
    raw = run(["system_profiler", "SPDisplaysDataType", "-json"])
    try:
        gpu_json = json.loads(raw)
    except Exception:
        pass
    hardware_json = {}
    raw_hw = run(["system_profiler", "SPHardwareDataType", "-json"])
    try:
        hardware_json = json.loads(raw_hw)
    except Exception:
        pass
    ane = ""
    ioreg = run(["ioreg", "-l"])
    coincidencia = re.search(r'"#ane-num-clusters"\s*=\s*(\d+)', ioreg)
    if coincidencia:
        ane = f"{coincidencia.group(1)} cluster(s) ANE detectado(s) en ioreg"

    try:
        import openvino as ov

        core = ov.Core()
        disponibles = list(core.available_devices)
        version_ov = ov.get_version()
        nombres = {}
        for d in disponibles:
            try:
                nombres[d] = core.get_property(d, "FULL_DEVICE_NAME")
            except Exception:
                nombres[d] = "?"
    except Exception as exc:  # entorno sin OpenVINO
        version_ov = f"no disponible: {type(exc).__name__}"
        disponibles = []
        nombres = {}

    try:
        from importlib.metadata import version

        version_genai = version("openvino-genai")
    except Exception:
        version_genai = "no disponible"

    libre = shutil.disk_usage(Path.cwd()).free
    perfil = {
        "fecha_utc": datetime.now(timezone.utc).isoformat(),
        "os": platform.platform(),
        "macos": platform.mac_ver()[0],
        "python": platform.python_version(),
        "cpu_modelo": sysctl("machdep.cpu.brand_string"),
        "cpu_total": sysctl("hw.ncpu"),
        "cpu_niveles": perf_levels,
        "gpu": gpu_json,
        "neural_engine": ane or "no detectado por ioreg",
        "ram_gib": round(mem_bytes / 2**30, 2),
        "disco_libre_gb": round(libre / 1e9, 2),
        "hardware": hardware_json,
        "openvino_version": version_ov,
        "openvino_genai_version": version_genai,
        "openvino_dispositivos": disponibles,
        "openvino_nombres": nombres,
    }
    perfil = sin_identificadores(perfil)
    print(json.dumps(perfil, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
