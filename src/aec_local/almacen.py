"""Almacenamiento local: SQLite append-only y outbox de avisos."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS calificaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado_en TEXT NOT NULL,
    run_id TEXT NOT NULL,
    grupo TEXT NOT NULL,
    fecha_parcial TEXT NOT NULL,
    rubrica_id TEXT NOT NULL,
    total_alumnos INTEGER NOT NULL,
    validacion_lista TEXT NOT NULL,
    evaluaciones TEXT NOT NULL,
    analitica TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'PRELIMINAR',
    aprobada_por TEXT NOT NULL,
    modelo TEXT NOT NULL,
    respuestas TEXT NOT NULL DEFAULT '[]',
    preguntas TEXT NOT NULL DEFAULT '',
    UNIQUE (grupo, fecha_parcial, rubrica_id)
);
CREATE TRIGGER IF NOT EXISTS calificaciones_sin_update
BEFORE UPDATE ON calificaciones
BEGIN
    SELECT RAISE(ABORT, 'calificaciones es append-only: no se permite UPDATE');
END;
CREATE TRIGGER IF NOT EXISTS calificaciones_sin_delete
BEFORE DELETE ON calificaciones
BEGIN
    SELECT RAISE(ABORT, 'calificaciones es append-only: no se permite DELETE');
END;
"""


class Almacen:
    def __init__(self, ruta: str | Path):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.ruta)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self._migrar()
        self.con.commit()

    def _migrar(self) -> None:
        """Añade las columnas nuevas a bases creadas antes de esta versión."""
        columnas = {r[1] for r in self.con.execute("PRAGMA table_info(calificaciones)")}
        if "respuestas" not in columnas:
            self.con.execute(
                "ALTER TABLE calificaciones ADD COLUMN respuestas TEXT NOT NULL DEFAULT '[]'"
            )
        if "preguntas" not in columnas:
            self.con.execute(
                "ALTER TABLE calificaciones ADD COLUMN preguntas TEXT NOT NULL DEFAULT ''"
            )

    def cerrar(self) -> None:
        self.con.close()

    def ya_registrado(self, grupo: str, fecha_parcial: str, rubrica_id: str) -> bool:
        fila = self.con.execute(
            "SELECT 1 FROM calificaciones WHERE grupo=? AND fecha_parcial=? AND rubrica_id=?",
            (grupo, fecha_parcial, rubrica_id),
        ).fetchone()
        return fila is not None

    def registrar(
        self,
        *,
        run_id: str,
        grupo: str,
        fecha_parcial: str,
        rubrica_id: str,
        total_alumnos: int,
        validacion_lista: str,
        evaluaciones: list[dict],
        analitica: dict,
        aprobada_por: str,
        modelo: str,
        respuestas: list[dict] | None = None,
        preguntas: str = "",
    ) -> dict:
        if self.ya_registrado(grupo, fecha_parcial, rubrica_id):
            return {"registrado": False, "duplicado": True, "destino": "sin_cambios"}
        ahora = datetime.now(timezone.utc).isoformat()
        self.con.execute(
            """INSERT INTO calificaciones
               (creado_en, run_id, grupo, fecha_parcial, rubrica_id, total_alumnos,
                validacion_lista, evaluaciones, analitica, estado, aprobada_por, modelo,
                respuestas, preguntas)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PRELIMINAR', ?, ?, ?, ?)""",
            (
                ahora,
                run_id,
                grupo,
                fecha_parcial,
                rubrica_id,
                int(total_alumnos),
                validacion_lista,
                json.dumps(evaluaciones, ensure_ascii=False),
                json.dumps(analitica, ensure_ascii=False),
                aprobada_por,
                modelo,
                json.dumps(respuestas or [], ensure_ascii=False),
                preguntas,
            ),
        )
        self.con.commit()
        return {"registrado": True, "duplicado": False, "destino": "sqlite_local"}

    def filas(self) -> list[dict]:
        return [dict(r) for r in self.con.execute("SELECT * FROM calificaciones ORDER BY id")]


def escribir_aviso(outbox: str | Path, run_id: str, aviso: dict) -> Path:
    """Escribe un aviso local. No hay MCP, SMTP ni envío de red."""
    d = Path(outbox)
    d.mkdir(parents=True, exist_ok=True)
    ruta = d / f"revision_{run_id}.json"
    ruta.write_text(json.dumps(aviso, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ruta
