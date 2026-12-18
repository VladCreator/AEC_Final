"""Pruebas del agente con un modelo falso (sin inferencia)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from aec_local.agente import AgenteLocal  # noqa: E402
from aec_local.almacen import Almacen  # noqa: E402
from aec_local.auditoria import Auditoria  # noqa: E402
from aec_local.datos import cargar_payload, validar_payload  # noqa: E402


class FakeModelo:
    def __init__(self, salidas):
        self.salidas = list(salidas)
        self.n = 0

    def generar_json(self, sistema, usuario, esquema, **kwargs):
        self.n += 1
        datos = self.salidas[min(self.n - 1, len(self.salidas) - 1)]
        return datos, {
            "modelo": "fake-local",
            "dispositivo": "CPU",
            "formato": "fake",
            "structured_output": True,
            "carga_s": 0.0,
            "generacion_s": 0.0,
        }


def _matriz(payload):
    return [[n, 4, 3, 3] for n in range(1, len(payload["respuestas"]) + 1)]


class TestAgente(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.payload = validar_payload(cargar_payload("data/ejemplos/payload_piloto.json"))["payload"]

    def tearDown(self):
        self.td.cleanup()

    def _agente(self, salidas, aprobador=None, aprobar=True):
        a = Auditoria(self.base / "audit.jsonl", run_id="run-test")
        almacen = Almacen(self.base / "aec.sqlite")
        self.addCleanup(almacen.cerrar)
        if aprobador is None:
            aprobador = lambda accion, ctx: aprobar
        return AgenteLocal(
            politica=__import__("aec_local.politica", fromlist=["cargar_politica"]).cargar_politica(),
            modelo=FakeModelo(salidas),
            auditoria=a,
            almacen=almacen,
            aprobador=aprobador,
            modelo_meta={"modelo": "fake", "dispositivo": "CPU", "formato": "fake"},
        )

    def test_aprueba_y_registra(self):
        contextos = []
        ag = self._agente(
            [
                {"filas": _matriz(self.payload)},
                {"acciones": ["detectar_patrones", "registrar_calificacion"]},
            ],
            aprobador=lambda accion, ctx: contextos.append(ctx) or True,
        )
        r = ag.ejecutar(self.payload, "Califica, detecta patrones y prepara el registro")
        self.assertTrue(r["ok"], r.get("errores"))
        self.assertTrue(r["registro"]["registrado"])
        self.assertEqual(len(ag.almacen.filas()), 1)
        aprobacion = next(c for c in contextos if c.get("detalle"))
        self.assertEqual(len(aprobacion["detalle"]), 15)
        self.assertEqual(aprobacion["detalle"][0]["alumno"], "ALU-001")
        ok, msg = Auditoria.verificar_cadena(self.base / "audit.jsonl")
        self.assertTrue(ok, msg)

    def test_rechaza_no_registra(self):
        ag = self._agente(
            [
                {"filas": _matriz(self.payload)},
                {"acciones": ["registrar_calificacion"]},
            ],
            aprobar=False,
        )
        r = ag.ejecutar(self.payload, "Registra la calificación")
        self.assertTrue(r["ok"], r.get("errores"))
        self.assertFalse(r["registro"]["registrado"])
        self.assertEqual(ag.almacen.filas(), [])

    def test_retroalimenta_solo_ejercicios_bajo_7(self):
        filas = []
        for n in range(1, len(self.payload["respuestas"]) + 1):
            if n == 1:
                filas.append([n, 2, 2, 2])   # total 6: recibe texto
            elif n == 2:
                filas.append([n, 2, 2, 3])   # total 7: no recibe texto
            else:
                filas.append([n, 4, 3, 3])   # total 10: no recibe texto
        salidas = [
            {"filas": filas},
            {"acciones": ["registrar_calificacion"]},
            {"comentarios": ["Explicación solo para el ejercicio con 6."]},
        ]
        ag = self._agente(salidas)
        r = ag.ejecutar(self.payload, "Registra la calificación")
        self.assertTrue(r["ok"], r.get("errores"))
        con_texto = [e for e in r["calculo"]["evaluaciones"] if e.get("retroalimentacion")]
        self.assertEqual([e["id"] for e in con_texto], ["ALU-001-E1"])
        self.assertIsNotNone(r["meta_retro"])
        self.assertTrue(r["registro"]["registrado"])

    def test_por_alumno_aprueba_y_muestra_avance(self):
        planes = [{"acciones": ["detectar_patrones", "registrar_calificacion"]}]
        filas5 = [[n, 4, 3, 3] for n in range(1, 6)]
        evals = [{"filas": filas5}, {"filas": filas5}, {"filas": filas5}]
        avisos = []
        aprobaciones = []
        ag = self._agente([*planes, *evals], aprobador=lambda accion, ctx: aprobaciones.append(ctx) or True)
        ag.por_alumno = True
        ag.progreso = avisos.append
        r = ag.ejecutar(self.payload, "Califica y prepara el registro")
        self.assertTrue(r["ok"], r.get("errores"))
        self.assertEqual(r["meta_modelo"]["llamadas_evaluador"], 3)
        self.assertEqual(len(r["aprobaciones_alumno"]), 3)
        self.assertEqual(len(aprobaciones), 3)
        self.assertTrue(r["registro"]["registrado"])
        self.assertEqual(r["calculo"]["total_evaluaciones"], 15)
        self.assertTrue(any("Calificando ALU-001" in a for a in avisos), avisos)
        self.assertTrue(any("Ejercicio 1: Procedimiento" in a for a in avisos), avisos)
        self.assertFalse(any("P4/4" in a or " E1 " in a for a in avisos), avisos)
        self.assertEqual(len(ag.almacen.filas()), 1)

    def test_reintenta_si_falta_una_evaluacion(self):
        completo = _matriz(self.payload)
        ag = self._agente(
            [
                {"filas": completo[:1]},
                {"filas": completo},
                {"acciones": []},
            ]
        )
        r = ag.ejecutar(self.payload, "Califica el grupo")
        self.assertTrue(r["ok"], r.get("errores"))
        self.assertEqual(r["meta_modelo"]["intento"], 2)


if __name__ == "__main__":
    unittest.main()
