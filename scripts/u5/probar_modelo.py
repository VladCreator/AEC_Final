#!/usr/bin/env python3
"""Prueba mínima de un modelo OpenVINO en este equipo.

Mide carga, generación, RSS pico y dispositivos. No usa red.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import sys
import time

os.environ.setdefault("OPENVINO_TELEMETRY_OPTOUT", "1")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt", default="Explica en una frase qué es una enzima.")
    parser.add_argument("--max-new-tokens", type=int, default=80)
    parser.add_argument("--precision-hint", default="", choices=["", "f32", "f16", "bf16"])
    args = parser.parse_args()

    import openvino_genai as ovg

    t0 = time.perf_counter()
    propiedades = {}
    if args.precision_hint:
        propiedades["INFERENCE_PRECISION_HINT"] = args.precision_hint
    pipe = ovg.LLMPipeline(args.model, "CPU", **propiedades)
    load_s = time.perf_counter() - t0

    historial = ovg.ChatHistory()
    historial.append({"role": "system", "content": "Responde en español, de forma breve y precisa."})
    historial.append({"role": "user", "content": args.prompt})
    cfg = ovg.GenerationConfig()
    cfg.max_new_tokens = args.max_new_tokens
    cfg.do_sample = False

    t0 = time.perf_counter()
    salida = pipe.generate(historial, cfg)
    gen_s = time.perf_counter() - t0
    texto = str(salida)

    print(
        json.dumps(
            {
                "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "modelo": args.model,
                "os": platform.platform(),
                "python": platform.python_version(),
                "carga_s": round(load_s, 3),
                "generacion_s": round(gen_s, 3),
                "max_new_tokens": args.max_new_tokens,
                "precision_hint": args.precision_hint or "default",
                "rss_pico_mb": round(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    / (1 if sys.platform == "darwin" else 1024)
                    / (1024 * 1024),
                    1,
                ),
                "texto": texto[:2000],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
