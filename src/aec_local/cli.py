"""Interfaz local del AEC. No abre puertos ni usa servicios externos por defecto."""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import resource
import sys
import time
import uuid
from pathlib import Path

from .agente import AgenteLocal
from .almacen import Almacen
from .auditoria import Auditoria
from .datos import cargar_payload, leer_rubrica, validar_payload
from .entorno import cargar_env
from .formato import accion_humana, criterio_humano, formatear_aviso, formatear_registro
from .politica import cargar_politica
from .red import instalar_guardia
from .skills import cargar_skills

RAIZ = Path(__file__).resolve().parents[2]
SOLICITUD_PILOTO = "Califica el grupo piloto Bioquimica de 3 alumnos, detecta patrones y prepara el registro de la calificación preliminar para mi aprobación."


def _rss_mb() -> float:
    valor = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    factor = 1 if sys.platform == "darwin" else 1024
    return round(valor / factor / (1024 * 1024), 1)


def _imprimir_resultado(r: dict) -> None:
    print(f"\nIdentificador de corrida: {r['run_id']}")
    print(f"Validación de la lista oficial: {r.get('validacion_lista')}")
    if not r.get("ok"):
        print("No se pudo completar:")
        for e in r.get("errores", []):
            print(f"  - {e}")
        return
    acciones = r.get("acciones") or []
    print("Acciones planificadas: " + ("; ".join(accion_humana(a) for a in acciones) or "solo calificar"))
    calc = r["calculo"]
    print(f"\nCalificación preliminar ({calc['total_evaluaciones']} respuestas):")
    print("  Alumno     Ejercicio   Procedimiento   Resultado   Justificación   Total")
    for e in calc["evaluaciones"]:
        print(
            f"  {e['id_alumno']:<10} {e['ejercicio']:<11} "
            f"{str(e['procedimiento']) + '/4':<15} "
            f"{str(e['resultado']) + '/3':<11} "
            f"{str(e['justificacion']) + '/3':<15} "
            f"{e['puntaje_preliminar']}/10"
        )
        if e.get("retroalimentacion"):
            print(f"      Retroalimentación: {e['retroalimentacion']}")
    print(f"\nPromedio del grupo: {calc['promedio_grupal']}/10")
    if r.get("analitica"):
        a = r["analitica"]
        print("Promedio por criterio:")
        for c in a["por_criterio"]:
            print(f"  {criterio_humano(c['criterio'])}: {c['promedio_pct']}% ({c['n']} respuestas)")
        print("Criterios que conviene reforzar: " + (", ".join(criterio_humano(c) for c in a["top_3_debiles"]) or "ninguno"))
    if r.get("registro") is not None:
        print("\nRegistro local: " + formatear_registro(r["registro"]))
    if r.get("aviso") is not None:
        print("Aviso local: " + formatear_aviso(r["aviso"]))
    print(
        f"\nTiempo de ejecución del agente (sin espera humana): {r.get('latencia_sin_aprobacion_s')} s"
    )
    print(f"Tiempo total de la corrida (incluye espera humana): {r.get('latencia_total_s')} s")
    if r.get("meta_modelo"):
        print(f"Evaluador (modelo): {r['meta_modelo'].get('generacion_s')} s")
    if r.get("meta_plan"):
        print(f"Planificador (modelo): {r['meta_plan'].get('generacion_s')} s")
    if r.get("meta_retro"):
        print(f"Retroalimentación (modelo): {r['meta_retro'].get('generacion_s')} s")
    print(f"Memoria máxima del proceso: {_rss_mb()} MB")


def _correr_demo(args: argparse.Namespace, payload_override: dict | None = None) -> int:
    politica = cargar_politica()
    skills = cargar_skills(politica)
    payload = payload_override or cargar_payload(args.payload)
    validacion = validar_payload(payload)
    run_id = args.run_id or uuid.uuid4().hex
    auditoria = Auditoria(RAIZ / politica.bloqueado["rutas"]["auditoria"], run_id=run_id)

    def avisar(evento: dict) -> None:
        datos = dict(evento)
        tipo = datos.pop("evento", "evento")
        auditoria.evento(tipo, **datos)

    guardia = instalar_guardia(avisar=avisar, permitir_red=False)
    auditoria.evento(
        "validacion",
        ok=validacion["ok"],
        total_alumnos=validacion["payload"]["total_alumnos"],
        total_respuestas=validacion["payload"]["total_respuestas"],
        validacion_lista=validacion["validacion_lista"],
        errores=validacion["errores"],
    )
    auditoria.evento(
        "entorno",
        guardia_red=guardia,
        python=platform.python_version(),
        openvino_telemetry_optout=os.environ.get("OPENVINO_TELEMETRY_OPTOUT"),
        skills_validadas=[s.nombre for s in skills],
        politica_bytes=len(politica.bloqueado),
    )

    por_alumno = args.modo == "alumno" or (
        args.modo == "auto" and validacion["payload"]["total_respuestas"] > 15
    )
    print("AEC Local · agente evaluador de ciencias")
    print(f"  Modelo: {politica.bloqueado['modelo_id']} · {politica.bloqueado['modelo_formato']}")
    print(f"  Dispositivo: {politica.bloqueado['dispositivo']} · red externa bloqueada: {'sí' if guardia else 'no'}")
    print(f"  Modo: {'por alumno' if por_alumno else 'por grupo'} · identificador de corrida: {run_id}")

    if not validacion["ok"]:
        print("\nPayload rechazado antes del modelo:")
        for e in validacion["errores"]:
            print(f"  - {e}")
        return 2

    from .modelo import ModeloLocal

    modelo = ModeloLocal(
        politica=politica,
        ruta=args.modelo_ruta or None,
        precision_hint=args.precision_hint,
        structured=not args.sin_structured,
    )
    print("Cargando modelo local...", flush=True)
    t_carga = time.perf_counter()
    modelo.cargar()
    t_carga = time.perf_counter() - t_carga
    print(f"Modelo cargado en {t_carga:.2f} s", flush=True)
    auditoria.evento(
        "modelo_cargado",
        carga_s=round(t_carga, 2),
        ruta=str(modelo.ruta),
        dispositivo=politica.bloqueado["dispositivo"],
        max_new_tokens=modelo.max_new_tokens,
    )

    if args.decision:
        aprobador = lambda accion, ctx: args.decision == "aprobar"
    else:
        aprobador = None

    meta = {
        "modelo": politica.bloqueado["modelo_id"],
        "dispositivo": politica.bloqueado["dispositivo"],
        "formato": politica.bloqueado["modelo_formato"],
    }
    agente = AgenteLocal(
        politica=politica,
        modelo=modelo,
        auditoria=auditoria,
        almacen=Almacen(RAIZ / politica.bloqueado["rutas"]["sqlite"]),
        aprobador=aprobador,
        modelo_meta=meta,
        por_alumno=por_alumno,
        retroalimentacion=not getattr(args, "sin_retroalimentacion", False),
        progreso=lambda texto: print(texto, flush=True),
    )
    inicio = time.perf_counter()
    resultado = agente.ejecutar(validacion["payload"], args.solicitud)
    resultado["carga_modelo_s"] = round(t_carga, 2)
    resultado["rss_pico_mb"] = _rss_mb()
    resultado["auditoria"] = str(auditoria.ruta)
    resultado["tiempo_total_s"] = round(time.perf_counter() - inicio, 2)

    if args.salida_json:
        Path(args.salida_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.salida_json).write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n")

    _imprimir_resultado(resultado)
    ok_aud, msg_aud = Auditoria.verificar_cadena(auditoria.ruta)
    print(f"Auditoría: {auditoria.ruta}")
    print(f"  Verificación: {'correcta' if ok_aud else 'alterada'} · {msg_aud}")
    print(f"  Tiempo total de la corrida: {resultado['tiempo_total_s']} s")
    return 0 if resultado["ok"] else 3


def _preguntas_por_ejercicio(texto: str) -> dict[int, str]:
    if not texto:
        return {}
    pares = re.findall(
        r"(?:^|\s)(\d+)\.\s*(.*?)(?=\s+\d+\.\s|$)", texto.strip(), flags=re.S
    )
    return {int(n): p.strip() for n, p in pares}


def _menu_principal(args: argparse.Namespace) -> int:
    while True:
        print("\nAEC Local · menú del docente")
        print("  1. Calificar a todos los alumnos (grupo de 20) y aprobar uno por uno")
        print("  2. Revisar clases aceptadas: pregunta, respuesta y retroalimentación por alumno")
        print("  3. Estado, integridad y auditoría")
        print("  0. Salir")
        try:
            opcion = input("Seleccione una opción: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if opcion in ("1",):
            _menu_calificar_todos(args)
        elif opcion in ("2",):
            _menu_revisar()
        elif opcion in ("3",):
            _menu_estado()
        elif opcion in ("0", "q", "salir"):
            print("Hasta luego.")
            return 0
        else:
            print("Opción no válida.")


def _menu_calificar_todos(args: argparse.Namespace) -> None:
    politica = cargar_politica()
    payload = cargar_payload("data/ejemplos/payload_grupo_completo.json")
    validacion = validar_payload(payload)
    print(
        f"\nGrupo completo: {validacion['payload']['total_alumnos']} alumnos, "
        f"{validacion['payload']['total_respuestas']} respuestas."
    )
    if not validacion["ok"]:
        for e in validacion["errores"]:
            print(f"  - {e}")
        return
    almacen = Almacen(RAIZ / politica.bloqueado["rutas"]["sqlite"])
    while True:
        fecha = input(
            f"Fecha del parcial [{payload['fecha_parcial']}] (0 para cancelar): "
        ).strip() or payload["fecha_parcial"]
        if fecha == "0":
            almacen.cerrar()
            return
        payload["fecha_parcial"] = fecha
        if not almacen.ya_registrado(payload["nombre_grupo"], fecha, payload["rubrica_id"]):
            break
        print(
            "Ya hay una clase aceptada para ese grupo, fecha y rúbrica. "
            "El registro no se sobrescribe; elija otra fecha."
        )
    almacen.cerrar()
    respuesta = input(
        "¿Generar retroalimentación para ejercicios con menos de 7? [sí/no] (Enter = sí): "
    ).strip().lower()
    sin_retro = respuesta in ("n", "no")
    print(
        "Se calificarán 20 alumnos en modo por alumno; se pedirá aprobación por cada uno. "
        "El modelo local corre en CPU y puede tardar."
    )
    if input("Enter para continuar, 0 para cancelar: ").strip() == "0":
        return
    ns = argparse.Namespace(
        payload="data/ejemplos/payload_grupo_completo.json",
        solicitud=(
            "Califica a los 20 alumnos del grupo Bioquimica, detecta patrones y "
            "prepara el registro de la calificación preliminar para mi aprobación."
        ),
        modelo_ruta=args.modelo_ruta,
        precision_hint=args.precision_hint,
        sin_structured=args.sin_structured,
        decision=None,
        modo="alumno",
        sin_retroalimentacion=sin_retro,
        run_id="",
        salida_json="",
        directo=True,
    )
    _correr_demo(ns, payload_override=payload)


def _menu_revisar() -> None:
    politica = cargar_politica()
    almacen = Almacen(RAIZ / politica.bloqueado["rutas"]["sqlite"])
    filas = almacen.filas()
    if not filas:
        print("\nNo hay clases aceptadas todavía.")
        almacen.cerrar()
        return
    while True:
        print("\nClases aceptadas:")
        for i, row in enumerate(filas, start=1):
            print(
                f"  {i}. {row['grupo']} · parcial {row['fecha_parcial']} · "
                f"rúbrica {row['rubrica_id']} · {row['total_alumnos']} alumnos · "
                f"aprobada por {row['aprobada_por']}"
            )
        print("  0. Volver")
        opcion = input("Seleccione una clase: ").strip()
        if opcion in ("0", "q", "salir"):
            almacen.cerrar()
            return
        if not opcion.isdigit() or not 1 <= int(opcion) <= len(filas):
            print("Selección no válida.")
            continue
        fila = filas[int(opcion) - 1]
        resultado = _revisar_clase(fila)
        if resultado == "salir":
            almacen.cerrar()
            return
        # recargar por si la decisión sólo escribe auditoría
        filas = almacen.filas()


def _respaldo_respuestas(row: dict) -> tuple[list[dict], str]:
    """Para registros anteriores a que se guardaran respuestas: busca el armazón local."""
    evaluaciones = json.loads(row["evaluaciones"] or "[]")
    for ruta in sorted((RAIZ / "data/ejemplos").glob("*.json")):
        try:
            payload = cargar_payload(str(ruta))
            if (
                payload.get("nombre_grupo") != row["grupo"]
                or payload.get("fecha_parcial") != row["fecha_parcial"]
                or payload.get("rubrica_id") != row["rubrica_id"]
                or len(payload.get("respuestas") or []) != len(evaluaciones)
            ):
                continue
            rubrica = leer_rubrica(str(payload.get("rubrica_id", "")))
            return payload.get("respuestas") or [], str(rubrica.get("preguntas", ""))
        except Exception:
            continue
    return [], ""


def _revisar_clase(row: dict) -> str:
    evaluaciones = json.loads(row["evaluaciones"] or "[]")
    respuestas = json.loads(row.get("respuestas") or "[]")
    preguntas_texto = row.get("preguntas") or ""
    if not respuestas or not preguntas_texto:
        respaldo, preguntas_respaldo = _respaldo_respuestas(row)
        respuestas = respuestas or respaldo
        preguntas_texto = preguntas_texto or preguntas_respaldo
    preguntas = _preguntas_por_ejercicio(preguntas_texto)
    por_alumno: dict[str, list[dict]] = {}
    for e in evaluaciones:
        por_alumno.setdefault(e["id_alumno"], []).append(e)
    if not por_alumno:
        print("La clase no tiene evaluaciones guardadas.")
        return "clases"
    while True:
        print(
            f"\n{row['grupo']} · parcial {row['fecha_parcial']} · rúbrica {row['rubrica_id']}"
        )
        print("Estudiantes:")
        for i, (alumno, evs) in enumerate(por_alumno.items(), start=1):
            promedio = round(sum(e["puntaje_preliminar"] for e in evs) / len(evs), 1)
            print(f"  {i}. {alumno} · {len(evs)} ejercicios · promedio {promedio}/10")
        print("  0. Volver a las clases")
        opcion = input("Seleccione un alumno: ").strip()
        if opcion in ("0", "q", "salir"):
            return "clases"
        if not opcion.isdigit() or not 1 <= int(opcion) <= len(por_alumno):
            print("Selección no válida.")
            continue
        alumno = list(por_alumno)[int(opcion) - 1]
        resultado = _revisar_alumno(row, por_alumno[alumno], respuestas, preguntas, alumno)
        if resultado == "clases":
            return "clases"
        if resultado == "salir":
            return "salir"


def _revisar_alumno(
    row: dict,
    evs: list[dict],
    respuestas: list[dict],
    preguntas: dict[int, str],
    alumno: str,
) -> str:
    resp = {(r["id_alumno"], int(r["ejercicio"])): r.get("respuesta", "") for r in respuestas}
    while True:
        print(f"\nAlumno {alumno} · {row['grupo']} · parcial {row['fecha_parcial']}")
        for e in sorted(evs, key=lambda x: int(x["ejercicio"])):
            print(f"\n  Ejercicio {e['ejercicio']}")
            print(f"    Pregunta: {preguntas.get(int(e['ejercicio']), '(sin pregunta guardada)')}")
            print(f"    Respuesta: {resp.get((alumno, int(e['ejercicio'])), '(sin respuesta guardada)')}")
            print(
                f"    Procedimiento: {e['procedimiento']}/4 · "
                f"Resultado: {e['resultado']}/3 · "
                f"Justificación: {e['justificacion']}/3 · "
                f"Total: {e['puntaje_preliminar']}/10"
            )
            if e.get("retroalimentacion"):
                print(f"    Retroalimentación del agente: {e['retroalimentacion']}")
            else:
                print(
                    "    Retroalimentación del agente: sin texto "
                    "(sólo se genera para total menor a 7)."
                )
        print("\n  1. Ver otro alumno de esta clase")
        print("  2. Volver a las clases")
        print("  3. Registrar decisión del docente sobre este alumno")
        print("  0. Salir")
        opcion = input("Seleccione una opción: ").strip()
        if opcion in ("1", "q", "salir"):
            return "alumno"
        if opcion in ("2", "0"):
            return "clases" if opcion == "2" else "salir"
        if opcion == "3":
            _decision_docente(row, alumno)
            continue
        print("Opción no válida.")


def _decision_docente(row: dict, alumno: str) -> None:
    print("\nDecisión del docente (queda en la auditoría; no modifica la calificación):")
    print("  1. Conforme")
    print("  2. Requiere revisión")
    print("  0. Cancelar")
    opcion = input("Seleccione: ").strip()
    decisiones = {"1": "conforme", "2": "requiere_revision"}
    if opcion not in decisiones:
        print("Sin decisión registrada.")
        return
    nota = input("Comentario breve (opcional): ").strip()
    auditoria = Auditoria(
        RAIZ / cargar_politica().bloqueado["rutas"]["auditoria"],
        run_id=f"revision-{uuid.uuid4().hex[:10]}",
    )
    auditoria.evento(
        "decision_docente",
        clase_run_id=row["run_id"],
        grupo=row["grupo"],
        fecha_parcial=row["fecha_parcial"],
        rubrica_id=row["rubrica_id"],
        alumno=alumno,
        decision=decisiones[opcion],
        comentario=nota,
    )
    print(f"Decisión registrada: {decisiones[opcion]} · auditoría: {auditoria.ruta}")


def _menu_estado() -> None:
    print()
    comando_verificar(argparse.Namespace(rehash=False))
    politica = cargar_politica()
    almacen = Almacen(RAIZ / politica.bloqueado["rutas"]["sqlite"])
    filas = almacen.filas()
    print(f"Clases aceptadas: {len(filas)}")
    almacen.cerrar()
    outbox = RAIZ / "data/runtime/outbox"
    avisos = len(list(outbox.glob("revision_*.json"))) if outbox.exists() else 0
    print(f"Avisos locales preparados: {avisos}")
    print("Guardia de red: se activa en cada corrida de calificación; el menú no abre red.")
    print("Panel local: ejecute `aec-panel` y abra http://127.0.0.1:8765 (solo consulta).")
    input("Enter para volver: ")


def comando_demo(args: argparse.Namespace) -> int:
    """Abre el menú por defecto; los argumentos de corrida usan el flujo directo."""
    directo = bool(getattr(args, "directo", False)) or any(
        [
            args.decision,
            args.run_id,
            args.salida_json,
            args.modelo_ruta,
            args.precision_hint,
            args.sin_structured,
            args.sin_retroalimentacion,
            args.modo != "auto",
            args.payload != "data/ejemplos/payload_piloto.json",
            args.solicitud != SOLICITUD_PILOTO,
        ]
    )
    if directo:
        return _correr_demo(args)
    return _menu_principal(args)


def comando_red(args: argparse.Namespace) -> int:
    """Verifica la guardia de salida: intenta DNS y TCP externos, deben fallar."""
    import socket

    politica = cargar_politica()
    run_id = args.run_id or uuid.uuid4().hex
    auditoria = Auditoria(RAIZ / politica.bloqueado["rutas"]["auditoria"], run_id=run_id)

    def avisar(evento: dict) -> None:
        datos = dict(evento)
        tipo = datos.pop("evento", "evento")
        auditoria.evento(tipo, **datos)

    activa = instalar_guardia(avisar=avisar, permitir_red=False)
    auditoria.evento("inicio", prueba="guardia_de_salida", guardia=activa)
    print(f"AEC Local · prueba de red · identificador de corrida: {run_id}")
    print(f"guardia activa: {activa}")
    for etiqueta, fn in (
        ("DNS example.com", lambda: socket.getaddrinfo("example.com", 443)),
        ("TCP 1.1.1.1:443", lambda: socket.create_connection(("1.1.1.1", 443), timeout=1)),
    ):
        try:
            fn()
            print(f"  {etiqueta}: NO BLOQUEADO")
        except Exception as exc:
            print(f"  {etiqueta}: bloqueado ({type(exc).__name__})")
    ok, msg = Auditoria.verificar_cadena(auditoria.ruta)
    print(f"auditoría: {'OK' if ok else 'ALTERADA'} · {msg}")
    return 0


def comando_verificar(args: argparse.Namespace) -> int:
    politica = cargar_politica()
    skills = cargar_skills(politica)
    print("Política: OK")
    print(f"Skills validadas: {', '.join(s.nombre for s in skills)}")
    print(f"Modelo configurado: {politica.bloqueado['modelo_id']} → {politica.bloqueado['modelo_ruta']}")
    from .modelo import ModeloLocal

    modelo = ModeloLocal(politica)
    ok_modelo, msg_modelo = modelo.verificar_modelo(forzar=bool(getattr(args, "rehash", False)))
    print(f"Modelo local: {'OK' if ok_modelo else 'ERROR'} · {msg_modelo}")
    ok, msg = Auditoria.verificar_cadena(RAIZ / politica.bloqueado["rutas"]["auditoria"])
    print(f"Auditoría: {'OK' if ok else 'ALTERADA'} · {msg}")
    return 0


def comando_modelo(args: argparse.Namespace) -> int:
    """Prueba mínima de inferencia local, útil para F1 y para el video."""
    from .modelo import ModeloLocal

    politica = cargar_politica()
    modelo = ModeloLocal(
        politica=politica,
        ruta=args.modelo_ruta or None,
        precision_hint=args.precision_hint,
        structured=not args.sin_structured,
    )
    modelo.cargar()
    datos, meta = modelo.generar_json(
        "Responde en español, de forma breve y precisa.",
        "¿Cuál es la función principal de una enzima?",
        type(
            "Prueba",
            (object,),
            {
                "model_json_schema": staticmethod(
                    lambda: {
                        "type": "object",
                        "properties": {"respuesta": {"type": "string", "maxLength": 200}},
                        "required": ["respuesta"],
                    }
                )
            },
        ),
        max_new_tokens=80,
    )
    print(json.dumps({"salida": datos, "meta": {k: v for k, v in meta.items() if k != "salida_cruda"}}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    cargar_env()
    parser = argparse.ArgumentParser(prog="aec_local")
    sub = parser.add_subparsers(dest="cmd", required=True)

    demo = sub.add_parser("demo", help="califica un payload local")
    demo.add_argument("--payload", default="data/ejemplos/payload_piloto.json")
    demo.add_argument(
        "--solicitud",
        default=SOLICITUD_PILOTO,
    )
    demo.add_argument("--modelo-ruta", default="")
    demo.add_argument("--precision-hint", default="", choices=["", "f32", "f16", "bf16"])
    demo.add_argument("--sin-structured", action="store_true")
    demo.add_argument("--decision", choices=["aprobar", "rechazar"], help="para pruebas; en el video se usa la pregunta interactiva")
    demo.add_argument("--modo", choices=["auto", "grupo", "alumno"], default="auto", help="auto: por alumno si hay más de 15 respuestas")
    demo.add_argument("--sin-retroalimentacion", action="store_true", help="no generar textos para ejercicios con menos de 7 puntos")
    demo.add_argument("--run-id", default="")
    demo.add_argument("--salida-json", default="")
    demo.add_argument("--directo", action="store_true", help="ejecuta la corrida sin abrir el menú")
    demo.set_defaults(func=comando_demo)

    ver = sub.add_parser("verificar", help="valida política, skills, modelo y auditoría")
    ver.add_argument("--rehash", action="store_true", help="fuerza releer los 2.3 GB del modelo")
    ver.set_defaults(func=comando_verificar)

    red = sub.add_parser("red-test", help="prueba que la guardia de salida bloquea DNS y TCP externos")
    red.add_argument("--run-id", default="")
    red.set_defaults(func=comando_red)

    mod = sub.add_parser("modelo", help="prueba mínima del modelo local")
    mod.add_argument("--modelo-ruta", default="")
    mod.add_argument("--precision-hint", default="", choices=["", "f32", "f16", "bf16"])
    mod.add_argument("--sin-structured", action="store_true")
    mod.set_defaults(func=comando_modelo)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
