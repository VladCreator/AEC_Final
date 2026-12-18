"""Esquemas JSON que el modelo local debe cumplir."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, conint

Accion = Literal["detectar_patrones", "registrar_calificacion", "notificar_docente"]


class Evaluacion(BaseModel):
    id: str = Field(description="id compuesto ALU-XXX-En, por ejemplo ALU-001-E1")
    procedimiento: int = Field(ge=0, le=4)
    resultado: int = Field(ge=0, le=3)
    justificacion: int = Field(ge=0, le=3)


class SalidaCalificacion(BaseModel):
    evaluaciones: list[Evaluacion] = Field(description="una evaluación por cada respuesta, sin omitir ninguna")


PuntajeProc = conint(ge=0, le=4)
PuntajeRes = conint(ge=0, le=3)
PuntajeJust = conint(ge=0, le=3)


class SalidaPuntajesCompacta(BaseModel):
    puntajes: list[tuple[PuntajeProc, PuntajeRes, PuntajeJust]] = Field(
        description=(
            "tripletas [procedimiento, resultado, justificacion] en el mismo orden "
            "en que aparecen las respuestas; no incluyas ids"
        )
    )


PuntajeIndice = conint(ge=1, le=100)


class SalidaFilasCompacta(BaseModel):
    filas: list[tuple[PuntajeIndice, PuntajeProc, PuntajeRes, PuntajeJust]] = Field(
        description=(
            "filas [numero_de_orden, procedimiento, resultado, justificacion], "
            "una por cada respuesta, con su número de orden"
        )
    )


Comentario = Annotated[str, StringConstraints(max_length=1600)]


class SalidaRetroalimentacion(BaseModel):
    comentarios: list[Comentario] = Field(
        description=(
            "un comentario breve por cada ejercicio solicitado, en el mismo orden; "
            "máximo 200 palabras; qué logró y qué le faltó"
        )
    )


class SalidaPlan(BaseModel):
    acciones: list[Accion] = Field(
        description="acciones que la persona pidió además de calificar; vacío si no pidió ninguna"
    )


class SalidaAECFilas(SalidaFilasCompacta):
    acciones: list[Accion] = Field(
        description="acciones solicitadas por la persona, además de calificar; no inventes acciones"
    )
    mensaje: str = Field(
        default="",
        max_length=240,
        description="nota breve para la persona; no sustituye la calificación",
    )


class SalidaAECCompacta(SalidaPuntajesCompacta):
    acciones: list[Accion] = Field(
        description="acciones solicitadas por la persona, además de calificar; no inventes acciones"
    )
    mensaje: str = Field(
        default="",
        max_length=240,
        description="nota breve para la persona; no sustituye la calificación",
    )


# Esquema con ids, conservado para depuración/benchmark alternativo.
class SalidaAEC(BaseModel):
    acciones: list[Accion] = Field(
        description="acciones solicitadas por la persona, además de calificar; no inventes acciones"
    )
    evaluaciones: list[Evaluacion] = Field(
        description="las 15 respuestas del piloto, sin omitir ninguna"
    )
    mensaje: str = Field(
        default="",
        max_length=240,
        description="nota breve para la persona; no sustituye la calificación",
    )
