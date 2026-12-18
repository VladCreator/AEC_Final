"""Guardia de salida: deniega conexiones y DNS fuera de loopback.

Es una defensa de aplicación, no un firewall del sistema. Se instala al
arrancar el agente antes de cargar el modelo. La prueba de video, además,
apaga el Wi-Fi. El objetivo es que el agente no pueda llevar respuestas a un
servidor externo ni resolver dominios por accidente.

``AEC_PERMITIR_RED=1`` desactiva la guardia solo para tareas de desarrollo
explícitamente marcadas. La entrega usa el valor por defecto (bloqueo).
"""
from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from typing import Any

_INSTALADA = False
_DENUNCIAR: Callable[[dict[str, Any]], None] | None = None
_LOCALHOST = {"localhost", "127.0.0.1", "::1", "0:0:0:0:0:0:0:1"}


def _es_loopback(host: Any) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("utf-8", "ignore")
    host = str(host).strip().strip("[]").lower()
    if host in _LOCALHOST:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _denunciar_evento(evento: dict[str, Any]) -> None:
    if _DENUNCIAR is not None:
        try:
            _DENUNCIAR(evento)
        except Exception:
            pass


def _bloquear(operacion: str, destino: str) -> None:
    _denunciar_evento(
        {
            "evento": "egress_denied",
            "operacion": operacion,
            "destino": destino[:200],
            "motivo": "solo se permite loopback (127.0.0.1/::1)",
        }
    )
    raise PermissionError(
        f"salida de red bloqueada por la política local ({operacion} -> {destino})"
    )


def instalar_guardia(
    avisar: Callable[[dict[str, Any]], None] | None = None,
    permitir_red: bool | None = None,
) -> bool:
    """Instala la guardia. Devuelve True si quedó activa.

    No se puede desinstalar desde la aplicación; en pruebas se llama antes de
    cualquier prueba de red y el proceso de prueba se descarta.
    """
    global _INSTALADA, _DENUNCIAR
    if _INSTALADA:
        return True
    if permitir_red is None:
        permitir_red = os.environ.get("AEC_PERMITIR_RED", "").strip() in ("1", "true", "SI", "si")
    if permitir_red:
        return False

    _DENUNCIAR = avisar
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_sendto = socket.socket.sendto
    original_getaddrinfo = socket.getaddrinfo
    original_create_connection = socket.create_connection

    def connect_seguro(sock: socket.socket, address: Any) -> Any:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            host = address[0] if isinstance(address, tuple) and address else address
            if not _es_loopback(host):
                _bloquear("connect", str(host))
        return original_connect(sock, address)

    def connect_ex_seguro(sock: socket.socket, address: Any) -> int:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            host = address[0] if isinstance(address, tuple) and address else address
            if not _es_loopback(host):
                _bloquear("connect_ex", str(host))
        return original_connect_ex(sock, address)

    def sendto_seguro(sock: socket.socket, data: bytes, *args: Any) -> Any:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and args:
            destino = args[-1]
            host = destino[0] if isinstance(destino, tuple) and destino else destino
            if not _es_loopback(host):
                _bloquear("sendto", str(host))
        return original_sendto(sock, data, *args)

    def getaddrinfo_seguro(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and not _es_loopback(host):
            _bloquear("getaddrinfo", str(host))
        return original_getaddrinfo(host, *args, **kwargs)

    def create_connection_seguro(address: tuple[str, int], *args: Any, **kwargs: Any) -> Any:
        host = address[0] if isinstance(address, tuple) and address else address
        if not _es_loopback(host):
            _bloquear("create_connection", str(host))
        return original_create_connection(address, *args, **kwargs)

    socket.socket.connect = connect_seguro  # type: ignore[assignment]
    socket.socket.connect_ex = connect_ex_seguro  # type: ignore[assignment]
    socket.socket.sendto = sendto_seguro  # type: ignore[assignment]
    socket.getaddrinfo = getaddrinfo_seguro  # type: ignore[assignment]
    socket.create_connection = create_connection_seguro  # type: ignore[assignment]
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("OPENVINO_TELEMETRY_OPTOUT", "1")
    _INSTALADA = True
    return True


def guardia_activa() -> bool:
    return _INSTALADA
