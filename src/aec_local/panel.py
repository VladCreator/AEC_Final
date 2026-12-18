"""Panel local de solo lectura para auditoría. Escucha solo en 127.0.0.1."""
from __future__ import annotations

import argparse
import html
import json
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .auditoria import Auditoria
from .entorno import cargar_env
from .politica import cargar_politica

RAIZ = Path(__file__).resolve().parents[2]


def _eventos(ruta: Path, limite: int = 80) -> list[dict]:
    if not ruta.exists():
        return []
    filas = [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines() if l.strip()]
    return filas[-limite:]


class Handler(BaseHTTPRequestHandler):
    server_version = "AECLocalPanel/1.0"

    def _json(self, datos: dict, codigo: int = 200) -> None:
        cuerpo = json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _html(self, texto: str) -> None:
        cuerpo = texto.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self) -> None:  # noqa: N802
        politica = cargar_politica()
        ruta = RAIZ / politica.bloqueado["rutas"]["auditoria"]
        if self.path == "/health":
            self._json({"ok": True, "host": "127.0.0.1", "red": "solo loopback"})
            return
        if self.path == "/api/auditoria":
            ok, msg = Auditoria.verificar_cadena(ruta)
            self._json({"cadena_ok": ok, "mensaje": msg, "eventos": _eventos(ruta)})
            return
        if self.path == "/api/estado":
            self._json(
                {
                    "modelo": politica.bloqueado["modelo_id"],
                    "formato": politica.bloqueado["modelo_formato"],
                    "dispositivo": politica.bloqueado["dispositivo"],
                    "skills": politica.skills,
                    "telemetria": politica.bloqueado["telemetria"],
                    "red_externa": politica.bloqueado["permitir_red_externa"],
                    "panel": f"{politica.bloqueado['panel_host']}:{politica.bloqueado['panel_puerto']}",
                }
            )
            return
        if self.path not in ("/", ""):
            self._json({"error": "ruta no encontrada"}, 404)
            return
        eventos = _eventos(ruta)
        ok, msg = Auditoria.verificar_cadena(ruta)
        filas = "\n".join(
            "<tr>"
            f"<td>{html.escape(str(e.get('seq')))}</td>"
            f"<td>{html.escape(str(e.get('timestamp', ''))[11:19])}</td>"
            f"<td>{html.escape(str(e.get('run_id', ''))[:8])}</td>"
            f"<td>{html.escape(str(e.get('evento', '')))}</td>"
            f"<td><code>{html.escape(json.dumps({k: v for k, v in e.items() if k not in ('seq','timestamp','run_id','evento','prev_hash','hash')}, ensure_ascii=False)[:300])}</code></td>"
            "</tr>"
            for e in reversed(eventos)
        )
        self._html(
            """<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>AEC Local · panel de auditoría</title>
<style>
body{font-family:system-ui,sans-serif;margin:2rem;max-width:1200px;background:#f7f7f5;color:#111}
h1{margin-bottom:.2rem} .sub{color:#555;margin-top:0}
.badge{display:inline-block;padding:.2rem .5rem;border-radius:6px;background:#e6f4ea;color:#14532d}
table{border-collapse:collapse;width:100%;background:white} th,td{border:1px solid #ddd;padding:.4rem;font-size:.86rem;text-align:left;vertical-align:top}
th{background:#eee} code{white-space:pre-wrap;word-break:break-word}
</style></head><body>
<h1>AEC Local · auditoría</h1>
<p class="sub">Solo lectura · escucha en <b>127.0.0.1</b> · sin red externa</p>
<p><span class="badge">cadena: %s</span> %s</p>
<p>Modelo: <b>%s</b> · Dispositivo: <b>%s</b> · Formato: <b>%s</b></p>
<table><thead><tr><th>#</th><th>hora</th><th>run</th><th>evento</th><th>datos</th></tr></thead>
<tbody>%s</tbody></table>
</body></html>"""
            % (
                "OK" if ok else "ALTERADA",
                html.escape(msg),
                html.escape(str(politica.bloqueado["modelo_id"])),
                html.escape(str(politica.bloqueado["dispositivo"])),
                html.escape(str(politica.bloqueado["modelo_formato"])),
                filas,
            )
        )

    def log_message(self, formato: str, *args) -> None:
        return


class Panel(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self) -> None:
        # No consultamos DNS inverso al abrir: el panel es loopback puro.
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]


def main() -> int:
    cargar_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--puerto", type=int, default=0)
    args = parser.parse_args()
    politica = cargar_politica()
    puerto = args.puerto or int(politica.bloqueado["panel_puerto"])
    host = str(politica.bloqueado["panel_host"])
    if host != "127.0.0.1":
        print("El panel solo puede escuchar en 127.0.0.1")
        return 2
    servidor = Panel((host, puerto), Handler)
    print(f"Panel local: http://{host}:{puerto} (solo loopback; Ctrl+C para salir)")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nPanel detenido")
    finally:
        servidor.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
