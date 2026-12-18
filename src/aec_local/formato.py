"""Formato de salida para personas: sin claves técnicas ni abreviaturas."""
from __future__ import annotations

ACCIONES_HUMANAS = {
    "detectar_patrones": "Detectar patrones de error",
    "registrar_calificacion": "Preparar el registro de la calificación",
    "notificar_docente": "Preparar el aviso para la docente",
}
CRITERIOS_HUMANOS = {
    "procedimiento": "Procedimiento",
    "resultado": "Resultado",
    "justificacion": "Justificación",
}


def accion_humana(accion: str) -> str:
    return ACCIONES_HUMANAS.get(accion, accion.replace("_", " ").capitalize())


def criterio_humano(criterio: str) -> str:
    return CRITERIOS_HUMANOS.get(str(criterio), str(criterio).capitalize())


def formatear_contexto_aprobacion(accion: str, contexto: dict) -> str:
    lineas = ["", f"[APROBACIÓN REQUERIDA] {accion_humana(accion)}"]
    if contexto.get("alumno"):
        lineas.append(f"  Estudiante: {contexto['alumno']}")
    if contexto.get("grupo"):
        lineas.append(f"  Grupo: {contexto['grupo']}")
    if contexto.get("fecha_parcial"):
        lineas.append(f"  Fecha del parcial: {contexto['fecha_parcial']}")
    if contexto.get("rubrica_id"):
        lineas.append(f"  Rúbrica: {contexto['rubrica_id']}")
    if contexto.get("respuestas") is not None:
        lineas.append(f"  Respuestas calificadas: {contexto['respuestas']}")
    if contexto.get("total_alumnos") is not None:
        lineas.append(f"  Alumnos: {contexto['total_alumnos']}")
    if contexto.get("promedio") is not None:
        lineas.append(f"  Promedio del estudiante: {contexto['promedio']}/10")
    if contexto.get("promedio_grupal") is not None:
        lineas.append(f"  Promedio del grupo: {contexto['promedio_grupal']}/10")
    detalle = contexto.get("detalle") or []
    if detalle:
        lineas.append("  Detalle por ejercicio:")
        for d in detalle:
            prefijo = f"{d['alumno']} · " if d.get("alumno") else ""
            lineas.append(
                f"    {prefijo}Ejercicio {d.get('ejercicio')}: "
                f"Procedimiento {d.get('procedimiento')}/4, "
                f"Resultado {d.get('resultado')}/3, "
                f"Justificación {d.get('justificacion')}/3, "
                f"Total {d.get('total')}/10"
            )
            if d.get("retroalimentacion"):
                lineas.append(f"        Retroalimentación: {d['retroalimentacion']}")
    if contexto.get("destino"):
        lineas.append(f"  Destino: {contexto['destino']}")
    if contexto.get("run_id"):
        lineas.append(f"  Identificador de corrida: {contexto['run_id']}")
    return "\n".join(lineas)


def formatear_registro(registro: dict) -> str:
    if registro.get("duplicado"):
        return "La calificación ya estaba registrada; no se agregó otra fila."
    if registro.get("registrado"):
        return "Calificación registrada en la base de datos local (solo se añaden filas)."
    return f"No se registró: {registro.get('motivo', 'sin autorización')}"


def formatear_aviso(aviso: dict) -> str:
    if aviso.get("archivo"):
        return f"Aviso local preparado en: {aviso['archivo']}"
    return f"No se preparó el aviso: {aviso.get('motivo', 'sin autorización')}"
