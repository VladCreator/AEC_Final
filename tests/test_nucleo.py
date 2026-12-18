"""Pruebas del núcleo local: auditoría y guardia de salida."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from aec_local.auditoria import Auditoria  # noqa: E402
from aec_local.cli import _preguntas_por_ejercicio  # noqa: E402
from aec_local.almacen import Almacen  # noqa: E402
from aec_local.datos import cargar_lista, cargar_payload, leer_rubrica, validar_payload  # noqa: E402
from aec_local.herramientas import calcular_puntajes, cargar_evaluaciones, detectar_patrones  # noqa: E402
from aec_local.skills import cargar_skills, sha_archivo  # noqa: E402
from aec_local.politica import (  # noqa: E402
    ErrorPolitica,
    Politica,
    cargar_politica,
    huella_bloqueada,
)


class TestAuditoria(unittest.TestCase):
    def test_cadena_y_alteracion(self):
        with tempfile.TemporaryDirectory() as td:
            ruta = Path(td) / "auditoria.jsonl"
            a = Auditoria(ruta, run_id="run-1")
            a.evento("inicio", modelo="qwen3-4b")
            a.evento("politica", herramienta="registrar", veredicto="escalar")
            ok, msg = Auditoria.verificar_cadena(ruta)
            self.assertTrue(ok, msg)
            self.assertTrue(msg.startswith("2 "))
            lineas = ruta.read_text().splitlines()
            reg = json.loads(lineas[1])
            reg["veredicto"] = "permitir"
            lineas[1] = json.dumps(reg, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            ruta.write_text("\n".join(lineas) + "\n")
            ok, msg = Auditoria.verificar_cadena(ruta)
            self.assertFalse(ok)

    def test_append_continua_cadena(self):
        with tempfile.TemporaryDirectory() as td:
            ruta = Path(td) / "auditoria.jsonl"
            Auditoria(ruta, run_id="a").evento("inicio")
            Auditoria(ruta, run_id="b").evento("inicio")
            ok, msg = Auditoria.verificar_cadena(ruta)
            self.assertTrue(ok, msg)


class TestMenu(unittest.TestCase):
    def test_separa_preguntas_por_ejercicio(self):
        preguntas = (
            "1. Diferencia entre enlaces covalentes y no covalentes. "
            "2. Función del sitio activo de una enzima. "
            "3. Papel del ATP y del NAD+ en el metabolismo."
        )
        salida = _preguntas_por_ejercicio(preguntas)
        self.assertEqual(sorted(salida), [1, 2, 3])
        self.assertIn("sitio activo", salida[2])


class TestGuardiaRed(unittest.TestCase):
    def test_bloquea_dns_y_loopback_permitido(self):
        codigo = r"""
import os, socket, sys
sys.path.insert(0, "src")
from aec_local.red import instalar_guardia
eventos = []
instalar_guardia(avisar=lambda e: eventos.append(e), permitir_red=False)
assert eventos == []
try:
    socket.getaddrinfo("example.com", 443)
    raise SystemExit("DNS externo no fue bloqueado")
except PermissionError:
    pass
# loopback: no debe lanzar
socket.getaddrinfo("127.0.0.1", 8765)
assert any(e.get("evento") == "egress_denied" for e in eventos), eventos
print("ok")
"""
        env = dict(os.environ)
        env["AEC_PERMITIR_RED"] = "0"
        r = subprocess.run(
            [sys.executable, "-c", codigo],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ok", r.stdout)


class TestPolitica(unittest.TestCase):
    def test_politica_real_y_niveles(self):
        p = cargar_politica()
        self.assertTrue(p.skills)
        self.assertEqual(p.decidir("registrar_calificacion"), ("escalar", "skill de nivel 3: requiere aprobación humana"))
        self.assertEqual(p.decidir("no_existe")[0], "denegar")
        self.assertEqual(p.decidir("leer_banco_preguntas")[0], "permitir")

    def test_limite_y_ajuste(self):
        p = Politica(
            {"skills_permitidas": ["leer_banco_preguntas"], "niveles": {"leer_banco_preguntas": 1},
             "limites_por_corrida": {"leer_banco_preguntas": 2},
             "aprobacion_humana_min": 3},
            {"hilos": {"valor": 0, "min": 0, "max": 10}},
        )
        self.assertEqual(p.decidir("leer_banco_preguntas", {"leer_banco_preguntas": 1})[0], "permitir")
        self.assertEqual(p.decidir("leer_banco_preguntas", {"leer_banco_preguntas": 2})[0], "denegar")
        os.environ["AEC_HILOS"] = "11"
        try:
            with self.assertRaises(ErrorPolitica):
                p.ajuste_entero("hilos")
        finally:
            os.environ.pop("AEC_HILOS", None)
        os.environ["AEC_HILOS"] = "4"
        try:
            self.assertEqual(p.ajuste_entero("hilos"), 4)
        finally:
            os.environ.pop("AEC_HILOS", None)

    def test_sello_detecta_cambio_bloqueado(self):
        with tempfile.TemporaryDirectory() as td:
            ruta = Path(td) / "policy.yaml"
            lock = Path(td) / "policy.lock"
            ruta.write_text("bloqueado: {permitir_red_externa: false}\najustable: {}\n")
            import yaml
            bloqueado = yaml.safe_load(ruta.read_text())["bloqueado"]
            lock.write_text(huella_bloqueada(bloqueado))
            self.assertTrue(cargar_politica(ruta, lock))
            ruta.write_text("bloqueado: {permitir_red_externa: true}\najustable: {}\n")
            with self.assertRaises(ErrorPolitica):
                cargar_politica(ruta, lock)


class TestSkills(unittest.TestCase):
    def test_skills_reales_validadas(self):
        skills = cargar_skills()
        self.assertEqual(len(skills), 6)
        self.assertTrue(all(s.nombre for s in skills))
        self.assertEqual({s.nombre for s in skills if s.aprobacion_humana}, {"registrar_calificacion", "notificar_docente"})

    def test_skill_alterada_no_valida(self):
        with tempfile.TemporaryDirectory() as td:
            # Simula una skill con un hash que no coincide editando una copia.
            ruta = Path(td) / "SKILL.md"
            ruta.write_text("contenido")
            h = sha_archivo(ruta)
            ruta.write_text("contenido alterado")
            self.assertNotEqual(h, sha_archivo(ruta))


class TestAlmacen(unittest.TestCase):
    def test_registro_idempotente(self):
        with tempfile.TemporaryDirectory() as td:
            a = Almacen(Path(td) / "aec.sqlite")
            kwargs = dict(
                run_id="r1", grupo="Bioquimica", fecha_parcial="2026-12-11",
                rubrica_id="Bioquimica", total_alumnos=3, validacion_lista="OK 3/20",
                evaluaciones=[{"id_alumno": "ALU-001"}], analitica={"promedio": 8},
                aprobada_por="revision_cli", modelo="qwen3-4b-int4",
            )
            r1 = a.registrar(**kwargs)
            r2 = a.registrar(**kwargs)
            self.assertTrue(r1["registrado"])
            self.assertTrue(r2["duplicado"])
            self.assertEqual(len(a.filas()), 1)
            a.cerrar()

    def test_append_only_no_update_delete(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as td:
            a = Almacen(Path(td) / "aec.sqlite")
            a.registrar(
                run_id="r1", grupo="Bioquimica", fecha_parcial="2026-12-11",
                rubrica_id="Bioquimica", total_alumnos=3, validacion_lista="OK 3/20",
                evaluaciones=[], analitica={}, aprobada_por="revision_cli", modelo="qwen3-4b-int4",
            )
            with self.assertRaises(sqlite3.IntegrityError):
                a.con.execute("UPDATE calificaciones SET estado='FINAL' WHERE id=1")
            with self.assertRaises(sqlite3.IntegrityError):
                a.con.execute("DELETE FROM calificaciones WHERE id=1")
            a.cerrar()


class TestDatos(unittest.TestCase):
    def test_banco_y_lista_locales(self):
        b = leer_rubrica("Bioquimica")
        self.assertIn("Procedimiento", b["rubrica_maestra"])
        self.assertEqual(len(cargar_lista()), 20)

    def test_payload_piloto(self):
        p = cargar_payload("data/ejemplos/payload_piloto.json")
        r = validar_payload(p)
        self.assertTrue(r["ok"], r["errores"])
        self.assertEqual(r["payload"]["total_alumnos"], 3)
        self.assertEqual(r["payload"]["total_respuestas"], 15)

    def test_rechaza_desconocido_y_vacio(self):
        p = cargar_payload("data/ejemplos/payload_piloto.json")
        p["respuestas"].append({"id_alumno": "ALU-999", "respuesta": "x", "ejercicio": 1})
        r = validar_payload(p)
        self.assertFalse(r["ok"])
        self.assertIn("ALU-999", " ".join(r["errores"]))
        p["respuestas"] = []
        self.assertFalse(validar_payload(p)["ok"])

    def test_json_sucio(self):
        import json
        p = cargar_payload("data/ejemplos/payload_piloto.json")
        p["respuestas"] = json.dumps(p["respuestas"]).replace(",", ",\r\n")
        self.assertTrue(validar_payload(p)["ok"])


class TestHerramientas(unittest.TestCase):
    def test_calcular_y_patrones(self):
        ev = [
            {"id": "ALU-001-E1", "id_alumno": "ALU-001", "ejercicio": 1,
             "procedimiento": 4, "resultado": 3, "justificacion": 3},
            {"id": "ALU-001-E2", "id_alumno": "ALU-001", "ejercicio": 2,
             "procedimiento": 2, "resultado": 1, "justificacion": 2},
        ]
        r = calcular_puntajes(ev)
        self.assertEqual(r["promedio_grupal"], 7.5)
        p = detectar_patrones(r["evaluaciones"])
        self.assertEqual(p["total_evaluaciones"], 2)
        self.assertIn("resultado", [x["criterio"] for x in p["por_criterio"]])

    def test_validar_ids(self):
        payload = {"respuestas": [
            {"id_alumno": "ALU-001", "ejercicio": 1, "respuesta": "x"},
            {"id_alumno": "ALU-001", "ejercicio": 2, "respuesta": "y"},
        ]}
        buenas = [
            {"id": "ALU-001-E1", "procedimiento": 4, "resultado": 3, "justificacion": 3},
            {"id": "ALU-001-E2", "procedimiento": 2, "resultado": 1, "justificacion": 2},
        ]
        _, err = cargar_evaluaciones(payload, buenas)
        self.assertEqual(err, [])
        _, err = cargar_evaluaciones(payload, buenas[:1])
        self.assertTrue(any("faltan" in e for e in err))


if __name__ == "__main__":
    unittest.main()
