"""Bucle de agente local para evaluar un grupo y preparar la revisión humana."""
from __future__ import annotations

import json
import time
from collections import Counter
from typing import Any, Callable

from .almacen import Almacen, escribir_aviso
from .auditoria import Auditoria, hash_texto
from .datos import leer_rubrica
from .esquemas import SalidaFilasCompacta, SalidaPlan, SalidaRetroalimentacion
from .formato import accion_humana, formatear_contexto_aprobacion
from .herramientas import calcular_puntajes, cargar_evaluaciones, detectar_patrones
from .politica import Politica

SISTEMA_EVALUADOR = """Responde en español. Eres el AEC Local y calificas con la
rúbrica y las respuestas que recibes. No uses conocimiento externo, no inventes
alumnos ni criterios y no sumes puntos: la suma la hará una herramienta
determinista. Cada fila es [número de orden, procedimiento, resultado,
justificación]. No omitas respuestas y evalúa cada una individualmente."""

SISTEMA_PLANIFICADOR = """Eres el planificador del AEC Local. No calificas ni
ejecutas acciones. Solo decides qué acciones pidió la persona, de esta lista:
- detectar_patrones: analítica del grupo, promedios y criterios débiles.
- registrar_calificacion: preparar el registro de la calificación preliminar.
- notificar_docente: preparar un aviso local para la docente.

No incluyas una acción que la persona no pidió. Si pide preparar el registro,
incluye registrar_calificacion aunque diga que se hará después de aprobar: el
código pedirá la aprobación humana. Si pide analítica, incluye detectar_patrones.
Si no pide ninguna acción extra, devuelve una lista vacía."""


UMBRAL_RETROALIMENTACION = 7
MAX_PALABRAS_RETROALIMENTACION = 200

SISTEMA_RETROALIMENTADOR = """Responde en español. Eres el retroalimentador del
AEC Local. No calificas, no cambias puntajes y no decides acciones. Solo explicas
de forma concreta y breve qué logró y qué le faltó a cada respuesta, usando la
rúbrica maestra. No inventes contenidos que no estén en la respuesta. No repitas
el puntaje como si fuera una explicación."""


def prompt_retroalimentacion(rubrica: dict, payload: dict, bajas: list[dict]) -> str:
    respuestas = {(r["id_alumno"], int(r["ejercicio"])): r for r in payload["respuestas"]}
    lineas = [
        "RÚBRICA MAESTRA:",
        rubrica["rubrica_maestra"],
        "",
        "PREGUNTAS:",
        rubrica["preguntas"],
        "",
        "EJERCICIOS CON TOTAL MENOR A 7 (en este orden exacto):",
    ]
    for n, e in enumerate(bajas, start=1):
        r = respuestas.get((e["id_alumno"], int(e["ejercicio"])), {})
        lineas += [
            f"[{n}] ID: {e['id']}",
            f"EJERCICIO: {e['ejercicio']}",
            f"RESPUESTA: {r.get('respuesta', '')}",
            (
                f"PUNTAJES: Procedimiento {e['procedimiento']}/4, "
                f"Resultado {e['resultado']}/3, Justificación {e['justificacion']}/3, "
                f"Total {e['puntaje_preliminar']}/10"
            ),
            "",
        ]
    lineas += [
        f"Devuelve exactamente una lista de {len(bajas)} textos, en el mismo orden "
        "de los ejercicios enumerados. Cada texto debe explicar qué logró y qué le "
        f"faltó al estudiante, con evidencia de la respuesta y de la rúbrica. Escribe "
        f"entre 40 y 90 palabras; nunca más de {MAX_PALABRAS_RETROALIMENTACION} palabras. "
        "No incluyas ids, puntajes ni listas. No cambies los puntajes. Responde solo "
        "con el JSON del esquema.",
    ]
    return "\n".join(lineas)


def _limitar_palabras(texto: str, maximo: int = MAX_PALABRAS_RETROALIMENTACION) -> str:
    palabras = str(texto).split()
    return " ".join(palabras[:maximo])


def prompt_evaluacion(rubrica: dict, payload: dict) -> str:
    lineas = [
        "RÚBRICA MAESTRA:",
        rubrica["rubrica_maestra"],
        "",
        "PREGUNTAS:",
        rubrica["preguntas"],
        "",
        "RESPUESTAS A CALIFICAR (número de orden entre corchetes):",
    ]
    for n, r in enumerate(payload["respuestas"], start=1):
        lineas.append(f"[{n}] {r['respuesta']}")
    lineas += [
        "",
        "Devuelve exactamente una fila por respuesta. No omitas ninguna y no "
        "repitas patrones. Puntúa Procedimiento 0-4, Resultado 0-3 y "
        "Justificación 0-3. Usa los números de orden 1..%d." % len(payload["respuestas"]),
        "Responde solo con el JSON del esquema; no agregues texto adicional.",
    ]
    return "\n".join(lineas)


def prompt_planificacion(solicitud: str) -> str:
    return (
        "SOLICITUD DE LA PERSONA:\n"
        + solicitud.strip()
        + "\n\nDevuelve las acciones solicitadas en el JSON del esquema. "
        "No expliques, no califiques y no ejecutes escrituras."
    )


class AgenteLocal:
    def __init__(
        self,
        politica: Politica,
        modelo: Any,
        auditoria: Auditoria,
        almacen: Almacen,
        aprobador: Callable[[str, dict], bool] | None = None,
        modelo_meta: dict | None = None,
        por_alumno: bool = False,
        progreso: Callable[[str], None] | None = None,
        retroalimentacion: bool = True,
    ):
        self.politica = politica
        self.modelo = modelo
        self.auditoria = auditoria
        self.almacen = almacen
        self.aprobador = aprobador
        self.modelo_meta = modelo_meta or {}
        self.por_alumno = por_alumno
        self.progreso = progreso
        self.retroalimentacion = retroalimentacion
        self.uso: Counter[str] = Counter()
        self.tiempo_aprobacion_s = 0.0

    def _mostrar(self, texto: str) -> None:
        if self.progreso is not None:
            self.progreso(texto)

    def _retroalimentar(
        self, rubrica: dict, payload: dict, bajas: list[dict]
    ) -> tuple[dict[str, str], dict | None]:
        """Genera explicaciones solo para ejercicios con total menor a 7.

        Es una llamada aparte: no toca los puntajes del evaluador. Si falla, el
        flujo sigue con los números y deja constancia en la auditoría.
        """
        if not bajas:
            return {}, None
        texto = prompt_retroalimentacion(rubrica, payload, bajas)
        meta: dict = {}
        try:
            datos, meta = self.modelo.generar_json(
                SISTEMA_RETROALIMENTADOR,
                texto,
                SalidaRetroalimentacion,
                max_new_tokens=1536,
                exact_items=len(bajas),
                sequence_field="comentarios",
            )
            datos = SalidaRetroalimentacion.model_validate(datos).model_dump()
            comentarios = list(datos.get("comentarios") or [])
            if len(comentarios) != len(bajas):
                raise ValueError(
                    f"se esperaban {len(bajas)} comentarios y llegaron {len(comentarios)}"
                )
        except Exception as exc:
            self.auditoria.evento(
                "error", donde="retroalimentacion", mensaje=f"{type(exc).__name__}: {exc}"
            )
            return {}, meta or None
        resultado = {
            e["id"]: _limitar_palabras(c) for e, c in zip(bajas, comentarios)
        }
        self.auditoria.evento(
            "modelo_retroalimentacion",
            modelo=meta.get("modelo"),
            dispositivo=meta.get("dispositivo"),
            generacion_s=meta.get("generacion_s"),
            intento=meta.get("intento"),
            ejercicios=len(bajas),
            umbral=UMBRAL_RETROALIMENTACION,
        )
        return resultado, meta

    def _decidir(self, skill: str, args: dict | None = None) -> tuple[str, str]:
        veredicto, motivo = self.politica.decidir(skill, self.uso, args)
        self.auditoria.evento(
            "politica",
            skill=skill,
            veredicto=veredicto,
            motivo=motivo,
            uso=dict(self.uso),
        )
        self.uso[skill] += 1
        return veredicto, motivo

    def _pedir_aprobacion(self, accion: str, contexto: dict) -> bool:
        t_inicio = time.perf_counter()
        if self.aprobador is not None:
            ok = bool(self.aprobador(accion, contexto))
        else:
            print(formatear_contexto_aprobacion(accion, contexto))
            respuesta = input("  ¿Aprobar? Escribe sí o no: ").strip().lower()
            ok = respuesta in ("s", "si", "sí", "y", "yes")
        self.tiempo_aprobacion_s += time.perf_counter() - t_inicio
        self.auditoria.evento(
            "aprobacion",
            accion=accion,
            aprobada=ok,
            aprobador="callable" if self.aprobador is not None else "entrada_estandar",
            espera_s=round(self.tiempo_aprobacion_s, 2),
        )
        return ok

    def _evaluar(self, rubrica: dict, payload: dict) -> tuple[dict, dict, list[str], list[dict]]:
        texto = prompt_evaluacion(rubrica, payload)
        errores: list[str] = []
        meta: dict = {}
        for intento in range(1, 3):
            datos, meta = self.modelo.generar_json(
                SISTEMA_EVALUADOR,
                texto,
                SalidaFilasCompacta,
                exact_items=len(payload["respuestas"]),
                sequence_field="filas",
            )
            datos = SalidaFilasCompacta.model_validate(datos).model_dump()
            filas = datos.get("filas") or []
            if len(filas) != len(payload["respuestas"]):
                errs = [
                    f"la matriz tiene {len(filas)} filas y se esperaban {len(payload['respuestas'])}"
                ]
                evs = []
            else:
                errs = []
                por_orden = {}
                for n, proc, res, just in filas:
                    if n in por_orden:
                        errs.append(f"orden duplicado: {n}")
                    por_orden[n] = (proc, res, just)
                esperados = set(range(1, len(payload["respuestas"]) + 1))
                if set(por_orden) != esperados:
                    errs.append(
                        "los números de orden no son exactamente 1..%d" % len(payload["respuestas"])
                    )
                con_ids = []
                if not errs:
                    for n, r in enumerate(payload["respuestas"], start=1):
                        proc, res, just = por_orden[n]
                        con_ids.append(
                            {
                                "id": f"{r['id_alumno']}-E{r['ejercicio']}",
                                "procedimiento": proc,
                                "resultado": res,
                                "justificacion": just,
                            }
                        )
                evs, errs = cargar_evaluaciones(payload, con_ids) if con_ids else ([], errs)
            if not errs:
                datos["acciones"] = []
                meta["intento"] = intento
                return datos, meta, [], evs
            errores = errs
            self.auditoria.evento("modelo_reintento", intento=intento, errores=errores[:10])
            texto = (
                prompt_evaluacion(rubrica, payload)
                + "\n\nLa salida anterior no cumplió. Corrige estos errores: "
                + "; ".join(errores[:10])
                + "\nDevuelve de nuevo TODO el JSON completo."
            )
        return {}, meta, errores, []

    def _planificar(self, solicitud: str) -> tuple[list[str], dict]:
        texto = prompt_planificacion(solicitud)
        meta: dict = {}
        for intento in range(1, 3):
            datos, meta = self.modelo.generar_json(
                SISTEMA_PLANIFICADOR,
                texto,
                SalidaPlan,
            )
            datos = SalidaPlan.model_validate(datos).model_dump()
            meta["intento"] = intento
            return list(dict.fromkeys(datos.get("acciones") or [])), meta
        return [], meta

    def ejecutar(self, payload: dict, solicitud: str) -> dict:
        t0 = time.perf_counter()
        run_id = self.auditoria.run_id
        self.auditoria.evento("inicio", modelo=self.modelo_meta.get("modelo"), dispositivo=self.modelo_meta.get("dispositivo"))

        veredicto, motivo = self._decidir("leer_banco_preguntas")
        if veredicto != "permitir":
            return {"ok": False, "run_id": run_id, "errores": [motivo]}

        rubrica = leer_rubrica(payload.get("rubrica_id", ""))
        if "error" in rubrica:
            self.auditoria.evento("error", donde="leer_rubrica", mensaje=rubrica["error"])
            return {"ok": False, "run_id": run_id, "errores": [rubrica["error"]]}

        veredicto, motivo = self._decidir("calificar_respuestas")
        if veredicto != "permitir":
            return {"ok": False, "run_id": run_id, "errores": [motivo]}

        if self.por_alumno:
            return self._ejecutar_por_alumno(payload, solicitud, rubrica, t0)
        propuesta, meta_modelo, errores, evs = self._evaluar(rubrica, payload)
        self.auditoria.evento(
            "modelo",
            modelo=meta_modelo.get("modelo"),
            dispositivo=meta_modelo.get("dispositivo"),
            formato=meta_modelo.get("formato"),
            structured_output=meta_modelo.get("structured_output"),
            carga_s=meta_modelo.get("carga_s"),
            generacion_s=meta_modelo.get("generacion_s"),
            intento=meta_modelo.get("intento"),
            acciones=propuesta.get("acciones", []),
            salida_sha256=hash_texto(json.dumps(propuesta, ensure_ascii=False, sort_keys=True, default=str)),
        )
        if errores:
            self.auditoria.evento("error", donde="modelo", errores=errores[:10])
            return {"ok": False, "run_id": run_id, "errores": errores, "meta_modelo": meta_modelo}

        if not evs:
            return {"ok": False, "run_id": run_id, "errores": ["no hay evaluaciones válidas"]}
        veredicto, motivo = self._decidir("calcular_puntajes")
        if veredicto != "permitir":
            return {"ok": False, "run_id": run_id, "errores": [motivo]}
        calculo = calcular_puntajes(evs)
        acciones, meta_plan = self._planificar(solicitud)
        self.auditoria.evento(
            "plan",
            modelo=meta_plan.get("modelo"),
            generacion_s=meta_plan.get("generacion_s"),
            intento=meta_plan.get("intento"),
            acciones=acciones,
        )
        analitica = None
        if "detectar_patrones" in acciones:
            v, m = self._decidir("detectar_patrones")
            if v != "permitir":
                return {"ok": False, "run_id": run_id, "errores": [m]}
            analitica = detectar_patrones(calculo["evaluaciones"])
            self.auditoria.evento("skill", skill="detectar_patrones", destino="memoria", resultado="ok")
        bajas = [e for e in calculo["evaluaciones"] if e["puntaje_preliminar"] < UMBRAL_RETROALIMENTACION]
        meta_retro = None
        if self.retroalimentacion and bajas:
            retro, meta_retro = self._retroalimentar(rubrica, payload, bajas)
            for e in calculo["evaluaciones"]:
                if e["id"] in retro:
                    e["retroalimentacion"] = retro[e["id"]]
            for e in evs:
                if e["id"] in retro:
                    e["retroalimentacion"] = retro[e["id"]]

        resultado: dict[str, Any] = {
            "ok": True,
            "run_id": run_id,
            "validacion_lista": payload.get("validacion_lista"),
            "acciones": acciones,
            "calculo": calculo,
            "analitica": analitica,
            "registro": None,
            "aviso": None,
            "latencia_total_s": None,
            "meta_modelo": meta_modelo,
            "meta_plan": meta_plan,
            "meta_retro": meta_retro,
        }

        if "registrar_calificacion" in acciones:
            v, motivo = self._decidir("registrar_calificacion")
            if v == "escalar":
                aprobado = self._pedir_aprobacion(
                    "registrar_calificacion",
                    {
                        "grupo": payload["nombre_grupo"],
                        "fecha_parcial": payload["fecha_parcial"],
                        "rubrica_id": payload["rubrica_id"],
                        "total_alumnos": payload["total_alumnos"],
                        "promedio_grupal": calculo["promedio_grupal"],
                        "detalle": [
                            {
                                "alumno": e["id_alumno"],
                                "ejercicio": e["ejercicio"],
                                "procedimiento": e["procedimiento"],
                                "resultado": e["resultado"],
                                "justificacion": e["justificacion"],
                                "total": e["puntaje_preliminar"],
                                "retroalimentacion": e.get("retroalimentacion", ""),
                            }
                            for e in calculo["evaluaciones"]
                        ],
                        "destino": "base de datos local (solo se añaden filas)",
                        "run_id": run_id,
                    },
                )
                if aprobado:
                    v = "permitir"
                else:
                    v = "denegar"
                    motivo = "rechazado por la persona"
            if v == "permitir":
                reg = self.almacen.registrar(
                    run_id=run_id,
                    grupo=payload["nombre_grupo"],
                    fecha_parcial=payload["fecha_parcial"],
                    rubrica_id=payload["rubrica_id"],
                    total_alumnos=payload["total_alumnos"],
                    validacion_lista=str(payload["validacion_lista"]),
                    evaluaciones=calculo["evaluaciones"],
                    analitica=analitica or {},
                    aprobada_por="operador_local",
                    modelo=str(meta_modelo.get("modelo")),
                    respuestas=payload["respuestas"],
                    preguntas=str(rubrica.get("preguntas", "")),
                )
                resultado["registro"] = reg
                self.auditoria.evento("escritura", skill="registrar_calificacion", destino="sqlite_local", resultado=reg)
            else:
                resultado["registro"] = {"registrado": False, "motivo": motivo}
                self.auditoria.evento("escritura_denegada", skill="registrar_calificacion", motivo=motivo)

        if "notificar_docente" in acciones:
            v, motivo = self._decidir("notificar_docente")
            if v == "escalar":
                aprobado = self._pedir_aprobacion(
                    "notificar_docente",
                    {
                        "grupo": payload["nombre_grupo"],
                        "fecha_parcial": payload["fecha_parcial"],
                        "total_alumnos": payload["total_alumnos"],
                        "destino": "carpeta local de avisos",
                        "run_id": run_id,
                    },
                )
                if aprobado:
                    v = "permitir"
                else:
                    v = "denegar"
                    motivo = "rechazado por la persona"
            if v == "permitir":
                aviso = {
                    "grupo": payload["nombre_grupo"],
                    "fecha_parcial": payload["fecha_parcial"],
                    "rubrica_id": payload["rubrica_id"],
                    "total_alumnos": payload["total_alumnos"],
                    "promedio_grupal": calculo["promedio_grupal"],
                    "analitica": analitica or {},
                    "run_id": run_id,
                    "nota": "aviso local; no se envió correo ni se usó la red",
                }
                ruta = escribir_aviso(self.almacen.ruta.parent / "outbox", run_id, aviso)
                resultado["aviso"] = {"archivo": str(ruta)}
                self.auditoria.evento("aviso", skill="notificar_docente", destino=str(ruta))
            else:
                resultado["aviso"] = {"escrito": False, "motivo": motivo}

        total = time.perf_counter() - t0
        resultado["latencia_total_s"] = round(total, 2)
        resultado["latencia_sin_aprobacion_s"] = round(total - self.tiempo_aprobacion_s, 2)
        resultado["tiempo_aprobacion_s"] = round(self.tiempo_aprobacion_s, 2)
        self.auditoria.evento(
            "fin",
            latencia_total_s=resultado["latencia_total_s"],
            latencia_sin_aprobacion_s=resultado["latencia_sin_aprobacion_s"],
            tiempo_aprobacion_s=resultado["tiempo_aprobacion_s"],
            ok=True,
        )
        return resultado

    def _ejecutar_por_alumno(self, payload: dict, solicitud: str, rubrica: dict, t0: float) -> dict:
        """Califica alumno por alumno, muestra avance y pide aprobación por alumno.

        El registro sigue siendo una fila de grupo en SQLite, pero solo incluye
        a los alumnos aprobados. Cada aprobación se audita.
        """
        run_id = self.auditoria.run_id
        alumnos: dict[str, list[dict]] = {}
        for r in payload["respuestas"]:
            alumnos.setdefault(r["id_alumno"], []).append(r)
        total_alumnos = len(alumnos)
        self._mostrar(f"Planificando acciones para {total_alumnos} alumnos...")
        acciones, meta_plan = self._planificar(solicitud)
        self.auditoria.evento(
            "plan",
            modelo=meta_plan.get("modelo"),
            generacion_s=meta_plan.get("generacion_s"),
            intento=meta_plan.get("intento"),
            acciones=acciones,
        )
        self._mostrar("→ " + (", ".join(accion_humana(a) for a in acciones) if acciones else "solo calificar"))
        aprobaciones: list[dict] = []
        aprobados_evs: list[dict] = []
        todos_evs: list[dict] = []
        fallos: list[dict] = []
        detalle_modelo: list[dict] = []
        meta_agg: dict = {
            "modelo": self.modelo_meta.get("modelo"),
            "dispositivo": self.modelo_meta.get("dispositivo"),
            "formato": self.modelo_meta.get("formato"),
            "structured_output": True,
            "carga_s": None,
            "generacion_s": 0.0,
            "llamadas_evaluador": 0,
            "retroalimentacion_s": 0.0,
            "llamadas_retroalimentacion": 0,
            "detalle_alumnos": detalle_modelo,
        }
        for i, (alumno_id, respuestas) in enumerate(alumnos.items(), start=1):
            self._mostrar(f"[{i}/{total_alumnos}] Calificando {alumno_id} ({len(respuestas)} respuestas)...")
            sub_payload = {"respuestas": respuestas}
            datos, meta, errores, evs = self._evaluar(rubrica, sub_payload)
            if errores:
                self._mostrar(f"    ERROR en {alumno_id}: " + "; ".join(errores[:3]))
                self.auditoria.evento("error", donde="modelo_alumno", alumno=alumno_id, errores=errores[:10])
                fallos.append({"id_alumno": alumno_id, "errores": errores})
                continue
            calc = calcular_puntajes(evs)
            bajas = [e for e in calc["evaluaciones"] if e["puntaje_preliminar"] < UMBRAL_RETROALIMENTACION]
            meta_retro_alumno = None
            if self.retroalimentacion and bajas:
                retro, meta_retro_alumno = self._retroalimentar(rubrica, sub_payload, bajas)
                for e in calc["evaluaciones"]:
                    if e["id"] in retro:
                        e["retroalimentacion"] = retro[e["id"]]
                for e in evs:
                    if e["id"] in retro:
                        e["retroalimentacion"] = retro[e["id"]]
                meta_agg["retroalimentacion_s"] = round(
                    float(meta_agg["retroalimentacion_s"])
                    + float((meta_retro_alumno or {}).get("generacion_s") or 0),
                    2,
                )
                meta_agg["llamadas_retroalimentacion"] = int(meta_agg["llamadas_retroalimentacion"]) + 1
            self.auditoria.evento(
                "modelo",
                alumno=alumno_id,
                modelo=meta.get("modelo"),
                dispositivo=meta.get("dispositivo"),
                formato=meta.get("formato"),
                structured_output=meta.get("structured_output"),
                generacion_s=meta.get("generacion_s"),
                intento=meta.get("intento"),
                evaluaciones=len(evs),
            )
            detalle_modelo.append(
                {
                    "id_alumno": alumno_id,
                    "generacion_s": meta.get("generacion_s"),
                    "intento": meta.get("intento"),
                    "respuestas": len(respuestas),
                }
            )
            meta_agg["generacion_s"] = round(float(meta_agg["generacion_s"]) + float(meta.get("generacion_s") or 0), 2)
            meta_agg["llamadas_evaluador"] = int(meta_agg["llamadas_evaluador"]) + 1
            if meta_agg["carga_s"] is None:
                meta_agg["carga_s"] = meta.get("carga_s")
            todos_evs.extend(evs)
            lineas = [f"    Estudiante {alumno_id} — promedio {calc['promedio_grupal']:.1f}/10"]
            for e in calc["evaluaciones"]:
                lineas.append(
                    f"      Ejercicio {e['ejercicio']}: "
                    f"Procedimiento {e['procedimiento']}/4, "
                    f"Resultado {e['resultado']}/3, "
                    f"Justificación {e['justificacion']}/3, "
                    f"Total {e['puntaje_preliminar']}/10"
                )
                if e.get("retroalimentacion"):
                    lineas.append(f"        Retroalimentación: {e['retroalimentacion']}")
            self._mostrar("\n".join(lineas))
            if "registrar_calificacion" in acciones:
                aprobado = self._pedir_aprobacion(
                    "registrar_calificacion",
                    {
                        "alumno": alumno_id,
                        "respuestas": len(respuestas),
                        "promedio": calc["promedio_grupal"],
                        "detalle": [
                            {
                                "ejercicio": e["ejercicio"],
                                "procedimiento": e["procedimiento"],
                                "resultado": e["resultado"],
                                "justificacion": e["justificacion"],
                                "total": e["puntaje_preliminar"],
                                "retroalimentacion": e.get("retroalimentacion", ""),
                            }
                            for e in calc["evaluaciones"]
                        ],
                        "grupo": payload["nombre_grupo"],
                        "destino": "se incluirá en la fila de grupo al final",
                        "run_id": run_id,
                    },
                )
                aprobaciones.append({"id_alumno": alumno_id, "aprobado": aprobado})
                self.auditoria.evento("revision_alumno", alumno=alumno_id, aprobado=aprobado, promedio=calc["promedio_grupal"])
                self._mostrar(f"    {alumno_id}: {'aprobado' if aprobado else 'rechazado'}")
                if aprobado:
                    aprobados_evs.extend(evs)
            else:
                aprobados_evs.extend(evs)

        if "registrar_calificacion" in acciones:
            evs_final = aprobados_evs
        else:
            evs_final = todos_evs
        if not evs_final:
            self.auditoria.evento("error", donde="por_alumno", mensaje="no hay evaluaciones aprobadas")
            return {
                "ok": False,
                "run_id": run_id,
                "errores": ["no hay evaluaciones aprobadas; no se registra"],
                "aprobaciones_alumno": aprobaciones,
                "fallos": fallos,
            }
        self._mostrar("Calculando totales y patrones del grupo...")
        v, m = self._decidir("calcular_puntajes")
        if v != "permitir":
            return {"ok": False, "run_id": run_id, "errores": [m]}
        calculo = calcular_puntajes(evs_final)
        analitica = None
        if "detectar_patrones" in acciones:
            v, m = self._decidir("detectar_patrones")
            if v != "permitir":
                return {"ok": False, "run_id": run_id, "errores": [m]}
            analitica = detectar_patrones(calculo["evaluaciones"])
            self.auditoria.evento("skill", skill="detectar_patrones", destino="memoria", resultado="ok")
        ids_final = sorted({e["id_alumno"] for e in evs_final})
        validacion = f"{payload['validacion_lista']} · aprobados {len(ids_final)}/{total_alumnos}"
        resultado: dict[str, Any] = {
            "ok": True,
            "run_id": run_id,
            "validacion_lista": validacion,
            "acciones": acciones,
            "calculo": calculo,
            "analitica": analitica,
            "registro": None,
            "aviso": None,
            "aprobaciones_alumno": aprobaciones,
            "fallos": fallos,
            "meta_modelo": meta_agg,
            "meta_plan": meta_plan,
            "meta_retro": {
                "generacion_s": meta_agg.get("retroalimentacion_s"),
                "llamadas": meta_agg.get("llamadas_retroalimentacion"),
            },
            "modo": "alumno",
        }
        if "registrar_calificacion" in acciones:
            v, motivo = self._decidir("registrar_calificacion")
            if v == "escalar":
                # Ya hubo una aprobación humana por cada alumno incluido.
                v, motivo = "permitir", "aprobado alumno por alumno"
                self.auditoria.evento("politica", skill="registrar_calificacion", veredicto=v, motivo=motivo, uso=dict(self.uso))
            if v == "permitir":
                reg = self.almacen.registrar(
                    run_id=run_id,
                    grupo=payload["nombre_grupo"],
                    fecha_parcial=payload["fecha_parcial"],
                    rubrica_id=payload["rubrica_id"],
                    total_alumnos=len(ids_final),
                    validacion_lista=validacion,
                    evaluaciones=calculo["evaluaciones"],
                    analitica=analitica or {},
                    aprobada_por="operador_local_por_alumno",
                    modelo=str(meta_agg.get("modelo")),
                    respuestas=payload["respuestas"],
                    preguntas=str(rubrica.get("preguntas", "")),
                )
                resultado["registro"] = reg
                self.auditoria.evento("escritura", skill="registrar_calificacion", destino="sqlite_local", resultado=reg)
            else:
                resultado["registro"] = {"registrado": False, "motivo": motivo}
                self.auditoria.evento("escritura_denegada", skill="registrar_calificacion", motivo=motivo)
        if "notificar_docente" in acciones:
            v, motivo = self._decidir("notificar_docente")
            if v == "escalar":
                aprobado = self._pedir_aprobacion(
                    "notificar_docente",
                    {
                        "grupo": payload["nombre_grupo"],
                        "fecha_parcial": payload["fecha_parcial"],
                        "total_alumnos": len(ids_final),
                        "destino": "carpeta local de avisos",
                        "run_id": run_id,
                    },
                )
                v = "permitir" if aprobado else "denegar"
                motivo = "aprobado" if aprobado else "rechazado por la persona"
            if v == "permitir":
                aviso = {
                    "grupo": payload["nombre_grupo"],
                    "fecha_parcial": payload["fecha_parcial"],
                    "rubrica_id": payload["rubrica_id"],
                    "total_alumnos": len(ids_final),
                    "promedio_grupal": calculo["promedio_grupal"],
                    "analitica": analitica or {},
                    "run_id": run_id,
                    "nota": "aviso local; no se envió correo ni se usó la red",
                }
                ruta = escribir_aviso(self.almacen.ruta.parent / "outbox", run_id, aviso)
                resultado["aviso"] = {"archivo": str(ruta)}
                self.auditoria.evento("aviso", skill="notificar_docente", destino=str(ruta))
            else:
                resultado["aviso"] = {"escrito": False, "motivo": motivo}
        total = time.perf_counter() - t0
        resultado["latencia_total_s"] = round(total, 2)
        resultado["latencia_sin_aprobacion_s"] = round(total - self.tiempo_aprobacion_s, 2)
        resultado["tiempo_aprobacion_s"] = round(self.tiempo_aprobacion_s, 2)
        self.auditoria.evento(
            "fin",
            latencia_total_s=resultado["latencia_total_s"],
            latencia_sin_aprobacion_s=resultado["latencia_sin_aprobacion_s"],
            tiempo_aprobacion_s=resultado["tiempo_aprobacion_s"],
            ok=True,
            modo="alumno",
        )
        return resultado

