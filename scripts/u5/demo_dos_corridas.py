#!/usr/bin/env python3
"""Demo de dos corridas en un solo proceso (modelo cargado una vez).

Sirve para grabar las secciones 3 y 4 en una toma continua:
1) corrida normal;
2) pausa para desactivar el Wi-Fi;
3) misma tarea con la red restringida.

La red no se activa desde el script. La guardia de salida está instalada en
ambas corridas; la segunda se hace además con el Wi-Fi apagado por la persona.
"""
from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path

from aec_local.agente import AgenteLocal
from aec_local.almacen import Almacen
from aec_local.auditoria import Auditoria
from aec_local.cli import _imprimir_resultado
from aec_local.datos import cargar_payload, validar_payload
from aec_local.entorno import cargar_env
from aec_local.politica import cargar_politica
from aec_local.red import instalar_guardia
from aec_local.skills import cargar_skills

RAIZ = Path(__file__).resolve().parents[2]


def main() -> int:
    cargar_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", default="data/ejemplos/payload_piloto.json")
    parser.add_argument(
        "--solicitud",
        default="Califica el grupo piloto Bioquimica de 3 alumnos, detecta patrones y prepara el registro de la calificación preliminar para mi aprobación.",
    )
    parser.add_argument("--modelo-ruta", default="")
    parser.add_argument("--precision-hint", default="")
    parser.add_argument("--decision", choices=["aprobar", "rechazar", "preguntar"], default="preguntar")
    parser.add_argument("--pausa-red", type=int, default=1)
    parser.add_argument("--modo", choices=["auto", "grupo", "alumno"], default="auto")
    parser.add_argument("--sin-retroalimentacion", action="store_true")
    args = parser.parse_args()

    politica = cargar_politica()
    skills = cargar_skills(politica)
    payload = validar_payload(cargar_payload(args.payload))
    if not payload["ok"]:
        print("Payload inválido:", payload["errores"])
        return 2
    por_alumno = args.modo == "alumno" or (
        args.modo == "auto" and payload["payload"]["total_respuestas"] > 15
    )
    auditoria_ref: list[Auditoria] = []

    def avisar(evento: dict) -> None:
        datos = dict(evento)
        tipo = datos.pop("evento", "evento")
        if auditoria_ref:
            auditoria_ref[-1].evento(tipo, **datos)

    guardia = instalar_guardia(avisar=avisar, permitir_red=False)

    from aec_local.modelo import ModeloLocal

    modelo = ModeloLocal(
        politica=politica,
        ruta=args.modelo_ruta or None,
        precision_hint=args.precision_hint,
    )
    print("AEC Local · demo de dos corridas")
    print(f"Modelo: {politica.bloqueado['modelo_id']} · {politica.bloqueado['modelo_formato']} · {politica.bloqueado['dispositivo']}")
    print(f"Habilidades validadas: {', '.join(s.nombre for s in skills)}")
    print(f"Red externa bloqueada: {'sí' if guardia else 'no'}")
    print(f"Modo: {'por alumno' if por_alumno else 'por grupo'}")

    t0 = time.perf_counter()
    modelo.cargar()
    print(f"modelo cargado en {time.perf_counter() - t0:.2f} s")

    decisiones = []
    for i in (1, 2):
        if i == 2 and args.pausa_red:
            input(
                "\n=== AHORA DESACTIVA EL Wi-Fi / LA RED Y PULSA ENTER ===\n"
                "La segunda corrida usará el mismo proceso, el mismo payload y la misma solicitud.\n"
            )
        run_id = uuid.uuid4().hex
        auditoria = Auditoria(RAIZ / politica.bloqueado["rutas"]["auditoria"], run_id=run_id)
        auditoria_ref.append(auditoria)
        auditoria.evento("validacion", ok=True, total_respuestas=payload["payload"]["total_respuestas"], validacion_lista=payload["payload"]["validacion_lista"])
        auditoria.evento("entorno", guardia_red=guardia, skills_validadas=[s.nombre for s in skills], demo="dos_corridas")
        print(f"\n================ CORRIDA {i}/2 ================")
        aprobador = None
        if args.decision != "preguntar":
            aprobador = lambda accion, ctx, d=args.decision: d == "aprobar"
        agente = AgenteLocal(
            politica=politica,
            modelo=modelo,
            auditoria=auditoria,
            almacen=Almacen(RAIZ / politica.bloqueado["rutas"]["sqlite"]),
            aprobador=aprobador,
            modelo_meta={
                "modelo": politica.bloqueado["modelo_id"],
                "dispositivo": politica.bloqueado["dispositivo"],
                "formato": politica.bloqueado["modelo_formato"],
            },
            por_alumno=por_alumno,
            retroalimentacion=not args.sin_retroalimentacion,
            progreso=lambda texto: print(texto, flush=True),
        )
        r = agente.ejecutar(payload["payload"], args.solicitud)
        r["auditoria"] = str(auditoria.ruta)
        decisiones.append(r)
        _imprimir_resultado(r)
        ok, msg = Auditoria.verificar_cadena(auditoria.ruta)
        print(f"Verificación de auditoría: {'correcta' if ok else 'alterada'} · {msg}")

    print("\n=== RESUMEN ===")
    for i, r in enumerate(decisiones, start=1):
        print(
            f"Corrida {i}: completada={r.get('ok')} · identificador={r.get('run_id')} · "
            f"tiempo total={r.get('latencia_total_s')} s · "
            f"evaluador={r.get('meta_modelo', {}).get('generacion_s')} s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
