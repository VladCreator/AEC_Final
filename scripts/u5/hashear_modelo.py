#!/usr/bin/env python3
"""Genera SHA-256 de todos los archivos de un modelo local.

No sube ni copia pesos. Sirve para verificar el modelo descargado/convertido
y para el manifiesto de cadena de suministro.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloque)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    d = Path(args.dir)
    if not d.exists():
        print(f"No existe {d}")
        return 2
    archivos = sorted(
        p for p in d.rglob("*") if p.is_file() and ".cache" not in p.parts and p.name != "SHA256SUMS"
    )
    lineas = []
    for p in archivos:
        rel = p.relative_to(d)
        lineas.append(f"{sha256(p)}  {rel}")
    texto = "\n".join(lineas) + "\n"
    print(texto, end="")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(texto)
    print(f"\n{len(archivos)} archivos · {sum(p.stat().st_size for p in archivos)/1e9:.3f} GB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
