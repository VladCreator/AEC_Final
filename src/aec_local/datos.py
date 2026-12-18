"""Lectura y validación de datos locales del AEC U5."""
from __future__ import annotations

import copy
import csv
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
BANCO = RAIZ / "data/seed/Banco_Preguntas.csv"
LISTA = RAIZ / "data/seed/Lista_Oficial.csv"
EJERCICIOS = tuple(range(1, 6))


def normalizar_id(valor) -> str:
    texto = str(valor or "").strip().upper()
    m = re.fullmatch(r"ALU[-_]?0*(\d{1,3})", texto)
    return f"ALU-{int(m.group(1)):03d}" if m else ""


def cargar_banco(ruta: str | Path = BANCO) -> list[dict]:
    with Path(ruta).open(newline="", encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    return [
        {
            "rubrica_id": (x.get("rubrica_id") or "").strip(),
            "preguntas": (x.get("preguntas") or "").strip(),
            "rubrica_maestra": (x.get("rubrica_evaluacion") or "").strip(),
        }
        for x in filas
    ]


def leer_rubrica(rubrica_id: str, ruta: str | Path = BANCO) -> dict:
    rid = str(rubrica_id or "").strip()
    if not rid or len(rid) > 80 or not re.fullmatch(r"[A-Za-z0-9._-]+", rid):
        return {"error": "rubrica_id inválido"}
    for fila in cargar_banco(ruta):
        if fila["rubrica_id"] == rid:
            return {
                "rubrica_id": rid,
                "preguntas": fila["preguntas"],
                "rubrica_maestra": fila["rubrica_maestra"],
                "fuente": "csv_local",
            }
    return {"error": f"no existe la rúbrica {rid} en el banco local"}


def cargar_lista(ruta: str | Path = LISTA) -> list[str]:
    with Path(ruta).open(newline="", encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    ids = []
    for x in filas:
        if (x.get("estado") or "").strip().upper() == "ACTIVO":
            i = normalizar_id(x.get("alumno_id"))
            if i:
                ids.append(i)
    return sorted(set(ids))


def _parsear_respuestas(crudas):
    if isinstance(crudas, str):
        limpio = crudas.replace("\r\n", "").replace("\n", "").replace("\t", "").strip()
        try:
            parseado = json.loads(limpio)
            return parseado if isinstance(parseado, list) else [parseado]
        except json.JSONDecodeError:
            return []
    if isinstance(crudas, list):
        return crudas
    return []


def validar_payload(datos: dict, lista_oficial: list[str] | None = None, banco: str | Path = BANCO) -> dict:
    """Valida el payload local sin modelo ni red.

    Devuelve ``{ok, payload, errores, validacion_lista}``. Si ``ok`` es falso,
    el agente no debe llamar al modelo.
    """
    datos = dict(datos or {})
    lista = set(lista_oficial if lista_oficial is not None else cargar_lista())
    errores: list[str] = []
    grupo = str(datos.get("nombre_grupo", "") or "").strip() or "Bioquimica"
    fecha = str(datos.get("fecha_parcial", "") or "").strip()
    rubrica_id = str(datos.get("rubrica_id", "") or "").strip()
    if not fecha:
        errores.append("fecha_parcial vacía")
    if not rubrica_id:
        errores.append("rubrica_id vacío")
    elif "error" in leer_rubrica(rubrica_id, banco):
        errores.append(f"rubrica_id {rubrica_id!r} no existe en el banco local")

    crudas = _parsear_respuestas(datos.get("respuestas", []))
    respuestas, vistos, desconocidos = [], set(), set()
    for item in crudas:
        if not isinstance(item, dict):
            errores.append("respuesta no es un objeto")
            continue
        alumno = normalizar_id(item.get("id_alumno") or item.get("id"))
        if not alumno:
            errores.append("respuesta sin id_alumno válido")
            continue
        if alumno not in lista:
            desconocidos.add(alumno)
            continue
        try:
            ejercicio = int(item.get("ejercicio", 1))
        except (TypeError, ValueError):
            errores.append(f"ejercicio inválido para {alumno}")
            continue
        if ejercicio not in EJERCICIOS:
            errores.append(f"ejercicio {ejercicio} fuera de 1..5 para {alumno}")
            continue
        texto = str(item.get("respuesta") or item.get("texto") or "").strip()
        if not texto:
            errores.append(f"respuesta vacía para {alumno}/ejercicio {ejercicio}")
            continue
        clave = (alumno, ejercicio)
        if clave in vistos:
            continue
        vistos.add(clave)
        respuestas.append({"id_alumno": alumno, "respuesta": texto, "ejercicio": ejercicio})
    if desconocidos:
        errores.append("alumnos no registrados en Lista_Oficial: " + ", ".join(sorted(desconocidos)))
    if not respuestas:
        errores.append("no hay respuestas válidas")
    alumnos_unicos = {r["id_alumno"] for r in respuestas}
    validacion = f"OK {len(alumnos_unicos)}/{len(lista)}"
    if desconocidos:
        validacion = "NO REGISTRADOS: " + ", ".join(sorted(desconocidos))
    payload = {
        "nombre_grupo": grupo,
        "fecha_parcial": fecha,
        "rubrica_id": rubrica_id,
        "respuestas": respuestas,
        "total_alumnos": len(alumnos_unicos),
        "total_respuestas": len(respuestas),
        "validacion_lista": validacion,
    }
    return {
        "ok": not errores,
        "payload": payload,
        "errores": errores,
        "validacion_lista": validacion,
    }


def cargar_payload(ruta: str | Path) -> dict:
    return json.loads(Path(ruta).read_text(encoding="utf-8"))
