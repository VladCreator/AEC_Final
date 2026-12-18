#!/usr/bin/env python3
"""Genera skills/skills.lock después de revisar los cambios de skills."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
DIR = RAIZ / "skills"
salida = {"version": 1, "skills": {}}
for d in sorted(p for p in DIR.iterdir() if p.is_dir()):
    man = d / "manifest.yaml"
    if not man.exists():
        continue
    datos = yaml.safe_load(man.read_text(encoding="utf-8")) or {}
    instr = d / str(datos.get("instrucciones", "SKILL.md"))
    salida["skills"][d.name] = {
        "version": int(datos.get("version", 0)),
        "instrucciones_sha256": hashlib.sha256(instr.read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(man.read_bytes()).hexdigest(),
    }
(DIR / "skills.lock").write_text(json.dumps(salida, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
print(json.dumps(salida, ensure_ascii=False, indent=2, sort_keys=True))
