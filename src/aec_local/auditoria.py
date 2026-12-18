"""Bitácora local estructurada, append-only y encadenada por hashes."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _canonico(datos: dict[str, Any]) -> str:
    return json.dumps(datos, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Auditoria:
    """Escribe eventos JSONL en un archivo local.

    Cada línea incluye ``seq``, ``prev_hash`` y ``hash``. El hash encadena el
    contenido canónico del evento con el hash anterior. El archivo solo se
    añade; si se altera una línea, ``verificar_cadena`` lo detecta.
    """

    def __init__(self, ruta: str | Path, run_id: str | None = None):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex
        self.seq, self.prev_hash = self._ultimo_estado()

    def _ultimo_estado(self) -> tuple[int, str]:
        if not self.ruta.exists():
            return 0, "0" * 64
        ultimo = None
        with self.ruta.open("r", encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if linea:
                    ultimo = json.loads(linea)
        if not ultimo:
            return 0, "0" * 64
        return int(ultimo.get("seq", 0)), str(ultimo.get("hash", "0" * 64))

    def evento(self, tipo: str, **datos: Any) -> dict:
        self.seq += 1
        registro: dict[str, Any] = {
            "seq": self.seq,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "evento": tipo,
            "prev_hash": self.prev_hash,
            **datos,
        }
        base = _canonico(registro)
        huella = hashlib.sha256(f"{self.prev_hash}|{base}".encode("utf-8")).hexdigest()
        registro["hash"] = huella
        with self.ruta.open("a", encoding="utf-8") as f:
            f.write(_canonico(registro) + "\n")
        self.prev_hash = huella
        return registro

    @staticmethod
    def verificar_cadena(ruta: str | Path) -> tuple[bool, str]:
        ruta = Path(ruta)
        previo = "0" * 64
        esperado_seq = 0
        if not ruta.exists():
            return True, "archivo inexistente"
        with ruta.open("r", encoding="utf-8") as f:
            for numero, linea in enumerate(f, start=1):
                if not linea.strip():
                    continue
                try:
                    reg = json.loads(linea)
                except json.JSONDecodeError as exc:
                    return False, f"línea {numero}: JSON inválido: {exc}"
                esperado_seq += 1
                if reg.get("seq") != esperado_seq:
                    return False, f"línea {numero}: seq {reg.get('seq')} != {esperado_seq}"
                if reg.get("prev_hash") != previo:
                    return False, f"línea {numero}: prev_hash no coincide"
                copia = dict(reg)
                huella = copia.pop("hash", "")
                base = _canonico(copia)
                calculado = hashlib.sha256(f"{previo}|{base}".encode("utf-8")).hexdigest()
                if huella != calculado:
                    return False, f"línea {numero}: hash no coincide"
                previo = huella
        return True, f"{esperado_seq} eventos verificados"


def hash_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def entorno_auditable() -> dict:
    """Datos de entorno sin secretos ni identificadores del equipo."""
    return {
        "pid": os.getpid(),
        "python": sys.version.split()[0],
        "plataforma": sys.platform,
        "openvino_telemetry_optout": os.environ.get("OPENVINO_TELEMETRY_OPTOUT", ""),
        "aec_permitir_red": os.environ.get("AEC_PERMITIR_RED", ""),
    }
