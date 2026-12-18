"""Herramientas deterministas del AEC Local (sin modelo y sin red)."""
from __future__ import annotations

from statistics import mean

CRITERIOS = (
    ("procedimiento", 4),
    ("resultado", 3),
    ("justificacion", 3),
)


def cargar_evaluaciones(payload: dict, salida_modelo: list[dict]) -> tuple[list[dict], list[str]]:
    """Valida que el modelo haya evaluado exactamente cada respuesta del payload."""
    esperados = {
        f"{r['id_alumno']}-E{r['ejercicio']}": (r["id_alumno"], int(r["ejercicio"]))
        for r in payload["respuestas"]
    }
    vistos: dict[str, dict] = {}
    errores: list[str] = []
    for e in salida_modelo:
        try:
            ident = str(e["id"]).strip()
            if ident not in esperados:
                errores.append(f"id no esperado: {ident}")
                continue
            if ident in vistos:
                errores.append(f"id duplicado: {ident}")
                continue
            alumno, ejercicio = esperados[ident]
            fila = {"id": ident, "id_alumno": alumno, "ejercicio": ejercicio}
            errores_fila = []
            for criterio, maximo in CRITERIOS:
                valor = e[criterio]
                if isinstance(valor, bool) or not isinstance(valor, int):
                    errores_fila.append(f"{ident}: {criterio} no es entero")
                    continue
                if not 0 <= valor <= maximo:
                    errores_fila.append(f"{ident}: {criterio}={valor} fuera de 0..{maximo}")
                fila[criterio] = valor
            if errores_fila:
                errores.extend(errores_fila)
            else:
                vistos[ident] = fila
        except Exception as exc:
            errores.append(f"evaluación inválida: {type(exc).__name__}: {exc}")
    faltan = sorted(set(esperados) - set(vistos))
    if faltan:
        errores.append("faltan evaluaciones: " + ", ".join(faltan))
    if errores:
        return [], errores
    return [vistos[k] for k in sorted(vistos)], []


def calcular_puntajes(evaluaciones: list[dict]) -> dict:
    salida = []
    for e in evaluaciones:
        total = int(e["procedimiento"]) + int(e["resultado"]) + int(e["justificacion"])
        if not 0 <= total <= 10:
            raise ValueError(f"total fuera de 0..10 para {e['id']}")
        fila = {
            "id": e["id"],
            "id_alumno": e["id_alumno"],
            "ejercicio": e["ejercicio"],
            "procedimiento": int(e["procedimiento"]),
            "resultado": int(e["resultado"]),
            "justificacion": int(e["justificacion"]),
            "puntaje_preliminar": total,
            "max_total": 10,
        }
        if e.get("retroalimentacion"):
            fila["retroalimentacion"] = str(e["retroalimentacion"])
        salida.append(fila)
    return {
        "evaluaciones": salida,
        "promedio_grupal": round(mean(x["puntaje_preliminar"] for x in salida), 2) if salida else 0,
        "total_evaluaciones": len(salida),
    }


def detectar_patrones(evaluaciones: list[dict]) -> dict:
    por_criterio: dict[str, list[float]] = {}
    for e in evaluaciones:
        for criterio, maximo in CRITERIOS:
            por_criterio.setdefault(criterio, []).append(round(e[criterio] / maximo * 100, 1))
    resumen = [
        {"criterio": k, "promedio_pct": round(mean(v), 1), "n": len(v)}
        for k, v in por_criterio.items()
    ]
    resumen.sort(key=lambda x: x["promedio_pct"])
    debiles = [x["criterio"] for x in resumen if x["promedio_pct"] < 80][:3]
    promedio = round(mean(e["puntaje_preliminar"] for e in evaluaciones), 2) if evaluaciones else 0
    return {
        "promedio_grupal": promedio,
        "top_3_debiles": debiles,
        "por_criterio": resumen,
        "total_evaluaciones": len(evaluaciones),
    }
