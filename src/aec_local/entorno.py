"""Carga mínima de .env sin dependencias externas y sin pisar el entorno."""

from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def cargar_env(ruta: str | Path | None = None) -> None:
    p = Path(ruta or (RAIZ / ".env"))
    if not p.exists():
        return
    for linea in p.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        clave, valor = limpia.split("=", 1)
        clave = clave.strip()
        valor = valor.strip().strip('"').strip("'")
        if clave:
            os.environ.setdefault(clave, valor)
