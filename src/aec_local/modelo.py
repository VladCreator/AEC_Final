"""Envoltura del modelo local OpenVINO GenAI (sin servidor de modelos)."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("OPENVINO_TELEMETRY_OPTOUT", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from .politica import Politica, cargar_politica  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]


class ErrorModelo(RuntimeError):
    pass


def _json_de(texto: str) -> dict:
    limpio = texto.strip()
    if limpio.startswith("```"):
        limpio = limpio.strip("`")
        if limpio.startswith("json"):
            limpio = limpio[4:]
        limpio = limpio.strip()
    try:
        datos = json.loads(limpio)
    except Exception as exc:
        raise ErrorModelo(f"salida del modelo no es JSON válido: {type(exc).__name__}: {exc}") from exc
    if not isinstance(datos, dict):
        raise ErrorModelo("la salida del modelo debe ser un objeto JSON")
    return datos


class ModeloLocal:
    def __init__(
        self,
        politica: Politica | None = None,
        ruta: str | None = None,
        precision_hint: str = "",
        structured: bool = True,
    ):
        self.politica = politica or cargar_politica()
        self.ruta = Path(
            ruta
            or os.environ.get("AEC_MODELO_RUTA", "").strip()
            or (RAIZ / str(self.politica.bloqueado["modelo_ruta"]))
        )
        self.precision_hint = precision_hint
        self.structured = structured
        self.max_new_tokens = self.politica.ajuste_entero("max_new_tokens")
        self.hilos = self.politica.ajuste_entero("hilos")
        self._pipe = None
        self.carga_s = 0.0
        self.hash = ""

    def _hash_modelo(self) -> str:
        bin_path = self.ruta / "openvino_model.bin"
        if not bin_path.exists():
            return ""
        h = hashlib.sha256()
        with bin_path.open("rb") as f:
            for bloque in iter(lambda: f.read(1024 * 1024), b""):
                h.update(bloque)
        return h.hexdigest()

    def _marca(self, sha: str, esperado: str) -> None:
        """Guarda una caché local de verificación; no sustituye a --rehash."""
        import json

        bin_path = self.ruta / "openvino_model.bin"
        try:
            st = bin_path.stat()
            (self.ruta / ".verified.json").write_text(
                json.dumps(
                    {
                        "sha256": sha,
                        "policy_sha256": esperado,
                        "size": st.st_size,
                        "mtime_ns": st.st_mtime_ns,
                        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    def verificar_modelo(self, forzar: bool = False) -> tuple[bool, str]:
        """Comprueba el SHA-256 contra la política, con caché local.

        El primer uso completo recorre el peso; si el tamaño y mtime no cambian,
        los arranques siguientes usan la caché. ``forzar=True`` (o
        `aec-local verificar --rehash`) vuelve a leer los 2.3 GB.
        """
        if not self.ruta.exists():
            return False, f"no existe {self.ruta}"
        esperado = str(self.politica.bloqueado.get("modelo_sha256", "")).strip()
        if not esperado:
            return True, "modelo presente; la política aún no fija SHA-256"
        bin_path = self.ruta / "openvino_model.bin"
        if not bin_path.exists():
            return False, "falta openvino_model.bin"
        marca = self.ruta / ".verified.json"
        if not forzar and marca.exists():
            try:
                import json

                m = json.loads(marca.read_text(encoding="utf-8"))
                st = bin_path.stat()
                if (
                    m.get("sha256") == esperado
                    and m.get("policy_sha256") == esperado
                    and int(m.get("size", -1)) == st.st_size
                    and int(m.get("mtime_ns", -1)) == st.st_mtime_ns
                ):
                    self.hash = esperado
                    return True, f"SHA-256 en caché local: {esperado[:16]}… (forzar con --rehash)"
            except Exception:
                pass
        self.hash = self._hash_modelo()
        if not self.hash:
            return False, "no se pudo leer openvino_model.bin"
        if self.hash != esperado:
            return False, f"SHA-256 no coincide: {self.hash[:12]}… ≠ {esperado[:12]}…"
        self._marca(self.hash, esperado)
        return True, f"SHA-256 verificado: {self.hash[:16]}…"

    def cargar(self, forzar: bool = False) -> None:
        if self._pipe is not None and not forzar:
            return
        if not self.ruta.exists():
            raise ErrorModelo(
                f"no existe el modelo local en {self.ruta}. Ejecuta scripts/u5/descargar_modelo.py o convierte con scripts/u5/convertir_modelo.sh"
            )
        ok_modelo, msg_modelo = self.verificar_modelo()
        if not ok_modelo:
            raise ErrorModelo(
                "No se carga el modelo: "
                + msg_modelo
                + ". Si el cambio fue deliberado, revisa y re-sella la política."
            )
        import openvino_genai as ovg

        props: dict[str, Any] = {"PERFORMANCE_HINT": "LATENCY"}
        if self.precision_hint:
            props["INFERENCE_PRECISION_HINT"] = self.precision_hint
        if self.hilos > 0:
            props["INFERENCE_NUM_THREADS"] = self.hilos
        t0 = time.perf_counter()
        self._pipe = ovg.LLMPipeline(str(self.ruta), str(self.politica.bloqueado.get("dispositivo", "CPU")), **props)
        self.carga_s = time.perf_counter() - t0

    def generar_json(
        self,
        sistema: str,
        usuario: str,
        esquema: type,
        *,
        max_new_tokens: int | None = None,
        structured: bool | None = None,
        exact_items: int | None = None,
        sequence_field: str = "puntajes",
    ) -> tuple[dict, dict]:
        """Genera un objeto JSON y devuelve (objeto, metadatos de la corrida)."""
        self.cargar()
        import openvino_genai as ovg

        if self._pipe is None:
            raise ErrorModelo("modelo no cargado")
        structured = self.structured if structured is None else structured
        cfg = ovg.GenerationConfig()
        cfg.max_new_tokens = int(max_new_tokens or self.max_new_tokens)
        cfg.do_sample = False
        if structured:
            schema = esquema.model_json_schema()
            if exact_items is not None:
                campo = schema.get("properties", {}).get(sequence_field)
                if not isinstance(campo, dict):
                    raise ErrorModelo(
                        f"el esquema no tiene el campo de secuencia {sequence_field!r} para fijar {exact_items} elementos"
                    )
                campo["minItems"] = int(exact_items)
                campo["maxItems"] = int(exact_items)
            cfg.structured_output_config = ovg.StructuredOutputConfig(json_schema=json.dumps(schema))
        historial = ovg.ChatHistory()
        historial.append({"role": "system", "content": sistema})
        historial.append({"role": "user", "content": usuario})
        t0 = time.perf_counter()
        salida = self._pipe.generate(historial, cfg)
        generacion_s = time.perf_counter() - t0
        crudo = str(salida)
        datos = _json_de(crudo)
        meta = {
            "modelo": str(self.politica.bloqueado.get("modelo_id")),
            "ruta": str(self.ruta),
            "dispositivo": str(self.politica.bloqueado.get("dispositivo")),
            "formato": str(self.politica.bloqueado.get("modelo_formato")),
            "modelo_sha256": self.hash or str(self.politica.bloqueado.get("modelo_sha256", "")),
            "structured_output": bool(structured),
            "precision_hint": self.precision_hint or "default",
            "carga_s": round(self.carga_s, 2),
            "generacion_s": round(generacion_s, 2),
            "salida_cruda": crudo,
        }
        return datos, meta
