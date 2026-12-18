"""Carga y validación de skills locales.

Una skill no se debe usar solo porque su carpeta existe: se valida el nombre,
la versión, el nivel contra la política, el hash de sus instrucciones y el
hash del manifiesto contra `skills/skills.lock`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

from .politica import Politica, cargar_politica

RAIZ = Path(__file__).resolve().parents[2]
DIR_SKILLS = RAIZ / "skills"
LOCK_SKILLS = DIR_SKILLS / "skills.lock"


def sha_archivo(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Skill:
    nombre: str
    version: int
    nivel: int
    aprobacion_humana: bool
    descripcion: str
    instrucciones: str
    ruta: Path


class ErrorSkills(RuntimeError):
    pass


def cargar_skills(politica: Politica | None = None, lock: str | Path | None = None) -> list[Skill]:
    politica = politica or cargar_politica()
    lock_path = Path(lock or LOCK_SKILLS)
    if not lock_path.exists():
        raise ErrorSkills(f"falta {lock_path}")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    esperadas = lock.get("skills", {})
    permitidas = set(politica.skills)
    encontradas = {p.name for p in DIR_SKILLS.iterdir() if p.is_dir() and not p.name.startswith(".")}
    if encontradas != permitidas:
        raise ErrorSkills(
            f"skills locales {sorted(encontradas)} no coinciden con la política {sorted(permitidas)}"
        )
    salida: list[Skill] = []
    for nombre in sorted(permitidas):
        d = DIR_SKILLS / nombre
        man_path = d / "manifest.yaml"
        if not man_path.exists():
            raise ErrorSkills(f"{nombre}: falta manifest.yaml")
        man = yaml.safe_load(man_path.read_text(encoding="utf-8")) or {}
        if man.get("nombre") != nombre:
            raise ErrorSkills(f"{nombre}: el nombre del manifiesto no coincide")
        if int(man.get("version", 0)) < 1:
            raise ErrorSkills(f"{nombre}: versión inválida")
        nivel = int(politica.niveles.get(nombre, 3))
        if int(man.get("nivel", -1)) != nivel:
            raise ErrorSkills(f"{nombre}: nivel del manifiesto no coincide con la política")
        aprobacion = bool(man.get("aprobacion_humana", False))
        if aprobacion != (nivel >= int(politica.bloqueado.get("aprobacion_humana_min", 3))):
            raise ErrorSkills(f"{nombre}: bandera de aprobación humana incorrecta")
        instr = d / str(man.get("instrucciones", "SKILL.md"))
        if not instr.exists():
            raise ErrorSkills(f"{nombre}: faltan las instrucciones")
        huella = esperadas.get(nombre)
        if not huella:
            raise ErrorSkills(f"{nombre}: no está en skills.lock")
        if sha_archivo(instr) != huella.get("instrucciones_sha256"):
            raise ErrorSkills(f"{nombre}: hash de instrucciones no coincide")
        if sha_archivo(man_path) != huella.get("manifest_sha256"):
            raise ErrorSkills(f"{nombre}: hash del manifiesto no coincide")
        salida.append(
            Skill(
                nombre=nombre,
                version=int(man["version"]),
                nivel=nivel,
                aprobacion_humana=aprobacion,
                descripcion=str(man.get("descripcion", "")).strip(),
                instrucciones=str(instr),
                ruta=d,
            )
        )
    return salida


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verificar", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        skills = cargar_skills()
    except Exception as exc:
        print(f"SKILLS INVÁLIDAS: {exc}")
        return 2
    if args.json:
        print(json.dumps([s.__dict__ | {"ruta": str(s.ruta), "instrucciones": s.instrucciones} for s in skills], ensure_ascii=False, indent=2, default=str))
    else:
        print(f"{len(skills)} skills validadas contra política y skills.lock:")
        for s in skills:
            print(f"  - {s.nombre} v{s.version} · nivel {s.nivel} · aprobación={s.aprobacion_humana}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
