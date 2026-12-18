#!/usr/bin/env python3
"""Benchmark del evaluador local con el mismo prompt y esquema del agente.

Mide carga, generación, RSS pico, validez JSON y acuerdo con la referencia
sintética de 15 respuestas. No usa red.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENVINO_TELEMETRY_OPTOUT", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))

from aec_local.agente import SISTEMA_EVALUADOR, prompt_evaluacion  # noqa: E402
from aec_local.datos import leer_rubrica  # noqa: E402
from aec_local.esquemas import SalidaFilasCompacta  # noqa: E402


def cargar_gold(ruta: Path) -> list[dict]:
    return [json.loads(l) for l in ruta.read_text().splitlines() if l.strip()]


def parsear(texto: str) -> tuple[dict | None, str]:
    limpio = texto.strip()
    if limpio.startswith("```"):
        limpio = limpio.strip("`")
        if limpio.startswith("json"):
            limpio = limpio[4:]
        limpio = limpio.strip()
    try:
        return json.loads(limpio), ""
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def metricas(datos: list[dict], salida: dict) -> dict:
    esperadas = {r["id"]: r for r in datos}
    evaluaciones = salida.get("evaluaciones") or []
    por_id = {e.get("id"): e for e in evaluaciones if isinstance(e, dict)}
    faltan = sorted(set(esperadas) - set(por_id))
    sobran = sorted(set(por_id) - set(esperadas))
    filas = []
    for ident, ref in esperadas.items():
        e = por_id.get(ident)
        if not e:
            continue
        total = int(e["procedimiento"]) + int(e["resultado"]) + int(e["justificacion"])
        esperado = int(ref["esperado"]["total"])
        variante = ref["variante"]
        predicha = "correcta" if total >= 9 else ("parcial" if total >= 5 else "incorrecta")
        filas.append(
            {
                "id": ident,
                "variante": variante,
                "esperado": esperado,
                "obtenido": total,
                "error_abs": abs(total - esperado),
                "categoria_ok": predicha == variante,
                "within_1": abs(total - esperado) <= 1,
            }
        )
    n = len(filas)
    if n == 0:
        return {"n": 0, "faltan": faltan, "sobran": sobran}
    promedios = {}
    for v in ("correcta", "parcial", "incorrecta"):
        valores = [f["obtenido"] for f in filas if f["variante"] == v]
        promedios[v] = round(sum(valores) / len(valores), 2) if valores else None
    orden = (
        promedios.get("correcta") is not None
        and promedios.get("parcial") is not None
        and promedios.get("incorrecta") is not None
        and promedios["correcta"] > promedios["parcial"] > promedios["incorrecta"]
    )
    return {
        "n": n,
        "faltan": faltan,
        "sobran": sobran,
        "exactos": sum(f["error_abs"] == 0 for f in filas),
        "within_1": sum(f["within_1"] for f in filas),
        "categoria_ok": sum(f["categoria_ok"] for f in filas),
        "mae": round(sum(f["error_abs"] for f in filas) / n, 2),
        "promedios_por_variante": promedios,
        "orden_correcta_parcial_incorrecta": orden,
        "filas": filas,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--gold", default=str(RAIZ / "data/gold_u5/respuestas.jsonl"))
    parser.add_argument("--out", default="")
    parser.add_argument("--precision-hint", default="", choices=["", "f32", "f16", "bf16"])
    parser.add_argument("--max-new-tokens", type=int, default=600)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    datos = cargar_gold(Path(args.gold))
    if args.limit:
        datos = datos[: args.limit]

    rubrica = leer_rubrica("Bioquimica")
    if "error" in rubrica:
        print(rubrica["error"])
        return 2
    payload = {"respuestas": [{"respuesta": r["respuesta"]} for r in datos]}
    texto = prompt_evaluacion(rubrica, payload)

    import openvino_genai as ovg

    propiedades = {}
    if args.precision_hint:
        propiedades["INFERENCE_PRECISION_HINT"] = args.precision_hint
    inicio = time.perf_counter()
    pipe = ovg.LLMPipeline(args.model, "CPU", **propiedades)
    carga_s = time.perf_counter() - inicio

    esquema = SalidaFilasCompacta.model_json_schema()
    esquema["properties"]["filas"]["minItems"] = len(datos)
    esquema["properties"]["filas"]["maxItems"] = len(datos)
    cfg = ovg.GenerationConfig()
    cfg.max_new_tokens = args.max_new_tokens
    cfg.do_sample = False
    cfg.structured_output_config = ovg.StructuredOutputConfig(json_schema=json.dumps(esquema))
    historial = ovg.ChatHistory()
    historial.append({"role": "system", "content": SISTEMA_EVALUADOR})
    historial.append({"role": "user", "content": texto})
    inicio = time.perf_counter()
    salida = pipe.generate(historial, cfg)
    generacion_s = time.perf_counter() - inicio
    crudo = str(salida)
    parsed, error_parse = parsear(crudo)

    perf = {}
    try:
        pm = salida.perf_metrics
        perf = {
            "num_input_tokens": pm.get_num_input_tokens(),
            "num_generated_tokens": pm.get_num_generated_tokens(),
            "ttft_ms": round(pm.get_ttft().mean, 2),
            "tpot_ms": round(pm.get_tpot().mean, 2),
            "throughput_tokens_s": round(pm.get_throughput().mean, 2),
            "generate_duration_ms": round(pm.get_generate_duration().mean, 2),
            "inference_duration_ms": round(pm.get_inference_duration().mean, 2),
        }
    except Exception as exc:
        perf = {"error": f"{type(exc).__name__}: {exc}"}

    convertidas = []
    if parsed and isinstance(parsed.get("filas"), list):
        for fila in parsed["filas"]:
            if isinstance(fila, list) and len(fila) == 4:
                n = int(fila[0]) - 1
                if 0 <= n < len(datos):
                    convertidas.append(
                        {
                            "id": datos[n]["id"],
                            "procedimiento": fila[1],
                            "resultado": fila[2],
                            "justificacion": fila[3],
                        }
                    )
    salida_json = {"evaluaciones": convertidas}
    met = metricas(datos, salida_json)
    rss_mb = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (1 if sys.platform == "darwin" else 1024)
        / (1024 * 1024),
        1,
    )
    resultado = {
        "modelo": args.model,
        "precision_hint": args.precision_hint or "default",
        "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "os": platform.platform(),
        "python": platform.python_version(),
        "casos": len(datos),
        "carga_s": round(carga_s, 2),
        "generacion_s": round(generacion_s, 2),
        "rss_pico_mb": rss_mb,
        "parse_error": error_parse,
        "structured_output": True,
        "schema": "filas [indice, procedimiento, resultado, justificacion]",
        "perf": perf,
        "salida_valida": parsed is not None,
        "metricas": met,
        "salida_cruda": crudo[:20000],
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n")
        print(f"Resultado -> {args.out}")
    resumen = {k: v for k, v in resultado.items() if k not in {"salida_cruda", "metricas"}}
    resumen["metricas"] = {k: v for k, v in met.items() if k != "filas"}
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
