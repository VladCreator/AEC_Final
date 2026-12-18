#!/usr/bin/env python3
"""Descarga reproducible de pesos para AEC Local U5.

No se suben modelos al repositorio. Este script fija la revisión de Hugging Face,
imprime el commit descargado y deja el modelo en una carpeta local.

Uso:
    python scripts/u5/descargar_modelo.py \
        --repo Qwen/Qwen3-4B-Instruct-2507 \
        --revision cdbe... \
        --dest models/qwen3-4b-instruct-2507-fp16
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloque)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--revision", required=True, help="commit SHA para no depender de 'main'")
    parser.add_argument("--dest", required=True)
    parser.add_argument("--cache-dir", default=".cache/hf")
    parser.add_argument(
        "--model-card-manifest",
        default="",
        help="ruta opcional del JSON de procedencia (repo, revisión, fecha, archivos)",
    )
    args = parser.parse_args()

    # En este entorno el home del usuario no es escribible. Fijamos la caché
    # dentro del proyecto y evitamos xet (su log también intenta escribir en ~).
    os.environ.setdefault("HF_HOME", str(Path(args.cache_dir).resolve()))
    os.environ.setdefault("XDG_CACHE_HOME", str(Path(args.cache_dir).resolve().parent))
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

    from huggingface_hub import snapshot_download

    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cache = Path(args.cache_dir).resolve()
    cache.mkdir(parents=True, exist_ok=True)

    print(f"Descargando {args.repo} @ {args.revision}")
    print(f"Destino: {dest}")
    ruta = snapshot_download(
        repo_id=args.repo,
        revision=args.revision,
        local_dir=dest,
        cache_dir=cache,
        local_files_only=False,
    )
    total = _dir_size(dest)
    archivos = sorted(p.name for p in dest.rglob("*") if p.is_file())
    print(f"Listo: {ruta}")
    print(f"Archivos: {len(archivos)}")
    print(f"Tamaño local: {total / 1e9:.2f} GB")
    print(f"Revisión fijada: {args.revision}")
    print(f"Fecha UTC: {datetime.now(timezone.utc).isoformat()}")

    manifest = {
        "repo": args.repo,
        "revision": args.revision,
        "local_dir": str(dest),
        "archivos": len(archivos),
        "bytes": total,
        "fecha_utc": datetime.now(timezone.utc).isoformat(),
        "nota": "Los pesos no forman parte del repositorio; se descargan con este script.",
    }
    if args.model_card_manifest:
        salida = Path(args.model_card_manifest)
        salida.parent.mkdir(parents=True, exist_ok=True)
        salida.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        print(f"Manifiesto: {salida}")

    # Hash del peso principal: evidencia de integridad; puede tardar unos segundos.
    principales = sorted(dest.glob("*.bin"), key=lambda p: p.stat().st_size, reverse=True)
    for p in principales[:1]:
        print(f"SHA-256 {p.name}: {_sha256(p)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
