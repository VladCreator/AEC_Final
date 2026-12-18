#!/usr/bin/env python3
"""Genera un SBOM CycloneDX 1.5 desde el entorno Python actual (pip inspect)."""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def purl(nombre: str, version: str) -> str:
    return f"pkg:pypi/{nombre.lower().replace('_', '-')}@{version}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="sbom.cdx.json")
    parser.add_argument("--modelo", default="models/qwen3-4b-instruct-2507-int4-ov")
    args = parser.parse_args()
    crudo = subprocess.check_output([sys.executable, "-m", "pip", "inspect", "--local"], text=True)
    datos = json.loads(crudo)
    componentes = []
    for item in datos.get("installed", []):
        meta = item.get("metadata", {})
        nombre = str(meta.get("name", "")).strip()
        version = str(meta.get("version", "")).strip()
        if not nombre or not version:
            continue
        if nombre.lower() == "aec-local-u5":
            continue
        licencia = meta.get("license") or "NOASSERTION"
        if len(str(licencia)) > 120:
            licencia = "NOASSERTION"
        componentes.append(
            {
                "type": "library",
                "bom-ref": purl(nombre, version),
                "name": nombre,
                "version": version,
                "purl": purl(nombre, version),
                "licenses": [{"license": {"name": str(licencia)}}],
                "description": str(meta.get("summary", ""))[:300],
            }
        )

    modelo_dir = RAIZ / args.modelo
    modelo = {
        "type": "machine-learning-model",
        "bom-ref": "modelo/qwen3-4b-instruct-2507-int4-ov",
        "name": "Qwen3-4B-Instruct-2507 (OpenVINO IR INT4)",
        "version": "revision-cdbee75f17c01a7cc42f958dc650907174af0554-int4",
        "description": "Pesos convertidos localmente; no se distribuyen en el repositorio.",
        "licenses": [{"license": {"id": "Apache-2.0"}}],
        "properties": [
            {"name": "aec:modelo_id", "value": "Qwen/Qwen3-4B-Instruct-2507"},
            {"name": "aec:dispositivo", "value": "CPU"},
            {"name": "aec:formato", "value": "OpenVINO IR INT4"},
            {"name": "aec:hash_esperado", "value": "22d6fffb4bd998613697b5d8594ff59a2d96af516b3015d48a988c47ce7aa7b0"},
            {"name": "aec:ruta", "value": str(args.modelo)},
        ],
    }
    app = {
        "type": "application",
        "bom-ref": "aec-local-u5@0.1.0",
        "name": "aec-local-u5",
        "version": "0.1.0",
        "description": "AEC Local: agente evaluador de ciencias con OpenVINO en CPU, offline-capable",
        "licenses": [{"license": {"id": "MIT"}}],
        "purl": "pkg:pypi/aec-local-u5@0.1.0",
    }
    todos = [app, *componentes, modelo]
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools": [{"vendor": "AEC Local", "name": "generar_sbom.py", "version": "0.1.0"}],
            "component": app,
        },
        "components": [c for c in todos if c is not app],
        "dependencies": [
            {"ref": app["bom-ref"], "dependsOn": [c["bom-ref"] for c in componentes] + [modelo["bom-ref"]]}
        ],
    }
    Path(args.out).write_text(json.dumps(sbom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"SBOM -> {args.out}")
    print(f"Componentes: {len(componentes)} librerías + modelo + aplicación")
    print(f"Python: {platform.python_version()} · {platform.platform()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
