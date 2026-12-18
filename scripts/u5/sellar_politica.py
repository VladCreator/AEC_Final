#!/usr/bin/env python3
"""Re-sella la sección bloqueada de config/policy.yaml tras revisar el cambio."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
p = RAIZ / "config" / "policy.yaml"
d = yaml.safe_load(p.read_text(encoding="utf-8"))
bloqueado = d["bloqueado"]
base = json.dumps(bloqueado, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
h = hashlib.sha256(base.encode("utf-8")).hexdigest()
(RAIZ / "config" / "policy.lock").write_text(h + "\n", encoding="utf-8")
print(h)
