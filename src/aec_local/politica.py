"""Política local como configuración y decisión de ejecución de skills.

`bloqueado` se sella en `config/policy.lock`; si cambia sin re-sellar, el
agente se niega a arrancar. `ajustable` se puede modificar dentro de límites
(por entorno) sin tocar el sello. El sello no es una firma criptográfica de
identidad: es una verificación de integridad local y sirve para que el cambio
de un límite o de la lista blanca sea deliberado.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

RAIZ = Path(__file__).resolve().parents[2]
RUTA_POLITICA = RAIZ / "config" / "policy.yaml"
RUTA_LOCK = RAIZ / "config" / "policy.lock"


def _canonico(datos: Any) -> str:
    return json.dumps(datos, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def huella_bloqueada(bloqueado: dict) -> str:
    return hashlib.sha256(_canonico(bloqueado).encode("utf-8")).hexdigest()


class ErrorPolitica(RuntimeError):
    pass


class Politica:
    def __init__(self, bloqueado: dict, ajustable: dict):
        self.bloqueado = bloqueado
        self.ajustable = ajustable

    @property
    def skills(self) -> list[str]:
        return list(self.bloqueado.get("skills_permitidas", []))

    @property
    def niveles(self) -> dict[str, int]:
        return {k: int(v) for k, v in self.bloqueado.get("niveles", {}).items()}

    @property
    def limites(self) -> dict[str, int]:
        return {k: int(v) for k, v in self.bloqueado.get("limites_por_corrida", {}).items()}

    def ajuste_entero(self, clave: str) -> int:
        """Lee un ajuste modificable del entorno, respetando min/max.

        Variables: AEC_MAX_NEW_TOKENS, AEC_HILOS, AEC_LIMITE_PASOS.
        """
        nombres = {
            "max_new_tokens": "AEC_MAX_NEW_TOKENS",
            "hilos": "AEC_HILOS",
            "limite_pasos": "AEC_LIMITE_PASOS",
        }
        conf = self.ajustable[clave]
        valor = int(conf["valor"])
        env = os.environ.get(nombres.get(clave, ""), "").strip()
        if env:
            try:
                valor = int(env)
            except ValueError as exc:
                raise ErrorPolitica(f"{nombres[clave]} no es un entero") from exc
        minimo, maximo = int(conf["min"]), int(conf["max"])
        if not minimo <= valor <= maximo:
            raise ErrorPolitica(
                f"{clave}={valor} fuera del rango ajustable [{minimo}, {maximo}]"
            )
        return valor

    def decidir(
        self, skill: str, uso: Counter[str] | dict[str, int] | None = None, args: dict | None = None
    ) -> tuple[str, str]:
        """Devuelve ('permitir'|'denegar'|'escalar', motivo)."""
        uso = uso or {}
        if skill not in self.skills:
            return "denegar", f"{skill} no está en la lista permitida"
        limite = self.limites.get(skill)
        if limite is not None and int(uso.get(skill, 0)) >= limite:
            return "denegar", f"se alcanzó el límite de {limite} llamadas a {skill}"
        nivel = self.niveles.get(skill, 3)
        if nivel >= int(self.bloqueado.get("aprobacion_humana_min", 3)):
            return "escalar", f"skill de nivel {nivel}: requiere aprobación humana"
        return "permitir", "dentro de la política local"


def cargar_politica(ruta: str | Path | None = None, lock: str | Path | None = None) -> Politica:
    ruta = Path(ruta or RUTA_POLITICA)
    lock = Path(lock or RUTA_LOCK)
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    if not isinstance(datos, dict) or "bloqueado" not in datos or "ajustable" not in datos:
        raise ErrorPolitica("policy.yaml debe tener 'bloqueado' y 'ajustable'")
    esperado = huella_bloqueada(datos["bloqueado"])
    if not lock.exists():
        raise ErrorPolitica(f"falta el sello {lock}; ejecuta scripts/u5/sellar_politica.py")
    actual = lock.read_text(encoding="utf-8").strip()
    if actual != esperado:
        raise ErrorPolitica(
            "policy.lock no coincide con la sección bloqueada. "
            "Si el cambio es deliberado, re-sella con scripts/u5/sellar_politica.py y revisa el diff."
        )
    return Politica(datos["bloqueado"], datos["ajustable"])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verificar", action="store_true")
    parser.add_argument("--mostrar", action="store_true")
    args = parser.parse_args()
    try:
        p = cargar_politica()
    except Exception as exc:
        print(f"POLÍTICA INVÁLIDA: {exc}")
        return 2
    if args.mostrar:
        print(json.dumps({"bloqueado": p.bloqueado, "ajustable": p.ajustable}, ensure_ascii=False, indent=2))
    print("Política válida. Sello de la sección bloqueada correcto.")
    print(f"Skills: {', '.join(p.skills)}")
    print(f"Nivel 3: {[s for s, n in p.niveles.items() if n >= 3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
